"""Command-line interface.

  mizanbench models                       list the pricing catalog
  mizanbench simulate examples/workload.yaml   run scenarios from a workload file
  mizanbench --version                    print the installed version

Bad input ends the run with one line on stderr, starting
"mizanbench: error:", and exit status 1. A reader that closes the pipe
early (`mizanbench models | head`) ends it with exit status 1 and no
message.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import yaml

from . import __version__
from ._numbers import finite_float
from .pricing import PricingCatalog
from .simulator import SimResult, Workload, simulate_cascade, simulate_mix, simulate_single

WORKLOAD_FIELDS = ("requests_per_day", "avg_input_tokens", "avg_output_tokens")


def _fmt_usd(x: float) -> str:
    return f"${x:,.2f}" if x >= 0.01 else f"${x:.6f}"


def cmd_models(catalog: PricingCatalog) -> None:
    print(f"MizanBench pricing catalog (as of {catalog.as_of}, USD per 1M tokens)\n")
    rows = sorted(catalog.models.values(), key=lambda m: (m.provider, m.input_per_1m))
    width = max([24] + [len(m.name) + 1 for m in rows])
    print(f"{'model':<{width}} {'provider':<10} {'tier':<9} {'input':>8} {'output':>8}  {'verified':<10}")
    print("-" * (width + 52))
    for m in rows:
        print(f"{m.name:<{width}} {m.provider:<10} {m.tier:<9} {m.input_per_1m:>8.3f} "
              f"{m.output_per_1m:>8.2f}  {m.verified or '-':<10}")


def _workload_number(w: dict, key: str, default: float | None = None) -> float:
    if key not in w:
        if default is None:
            raise ValueError(f"'workload' is missing '{key}'")
        return default
    return finite_float(key, w[key])


def load_workload_file(path: Path) -> tuple[Workload, list[dict]]:
    """Read a workload YAML file. Raises ValueError if it is malformed."""
    doc = yaml.safe_load(path.read_text())
    if not isinstance(doc, dict):
        raise ValueError("expected a mapping with 'workload' and 'scenarios' keys")
    w = doc.get("workload")
    if not isinstance(w, dict):
        raise ValueError("missing 'workload:' mapping")
    workload = Workload(
        requests_per_day=_workload_number(w, "requests_per_day"),
        avg_input_tokens=_workload_number(w, "avg_input_tokens"),
        avg_output_tokens=_workload_number(w, "avg_output_tokens"),
        days=_workload_number(w, "days", 30.0),
    )
    scenarios = doc.get("scenarios")
    validate_scenarios(scenarios)
    return workload, scenarios


def validate_scenarios(scenarios: object) -> None:
    """Raise ValueError unless `scenarios` is a non-empty list of mappings,
    each with a 'type', and at most one of them sets 'baseline: true'.

    Both load_workload_file() and run_scenarios() call this, so the rules are
    the same whichever way a caller comes in.
    """
    if not isinstance(scenarios, list) or not scenarios:
        raise ValueError("'scenarios' must be a non-empty list")
    for i, scen in enumerate(scenarios, 1):
        if not isinstance(scen, dict) or "type" not in scen:
            raise ValueError(f"scenario {i} must be a mapping with a 'type' key")
    baselines = [s.get("name", f"scenario {i}") for i, s in enumerate(scenarios, 1) if s.get("baseline")]
    if len(baselines) > 1:
        raise ValueError(f"only one scenario may set 'baseline: true' (found {len(baselines)}: "
                         + ", ".join(map(str, baselines)) + ")")


def _require(scen: dict, key: str, kind: str) -> object:
    if key not in scen:
        label = f" {scen['name']!r}" if "name" in scen else ""
        raise ValueError(f"{kind} scenario{label} is missing '{key}'")
    return scen[key]


def run_scenarios(
    catalog: PricingCatalog, workload: Workload, scenarios: list[dict],
) -> tuple[list[tuple[str, SimResult, bool]], SimResult]:
    """Run every scenario. Returns ([(name, result, is_baseline)], baseline).

    Raises ValueError for an invalid scenario list (see validate_scenarios).
    """
    validate_scenarios(scenarios)
    results = []
    baseline = None
    for scen in scenarios:
        kind = scen["type"]
        if kind == "single":
            model = _require(scen, "model", kind)
            name = scen.get("name", f"single: {model}")
            res = simulate_single(catalog, workload, model, label=str(name))
        elif kind == "mix":
            name = scen.get("name", "mix")
            res = simulate_mix(catalog, workload, _require(scen, "mix", kind), label=str(name))
        elif kind == "cascade":
            tiers = _require(scen, "tiers", kind)
            if not isinstance(tiers, list):
                raise ValueError(f"cascade 'tiers' must be a list, got {tiers!r}")
            name = scen.get("name", "cascade")
            res = simulate_cascade(catalog, workload, tiers, label=str(name))
        else:
            raise ValueError(f"Unknown scenario type: {kind}")
        results.append((str(name), res, bool(scen.get("baseline", False))))
        if scen.get("baseline"):
            baseline = res

    if baseline is None:
        baseline = results[0][1]
    return results, baseline


def cmd_simulate(catalog: PricingCatalog, workload_path: Path) -> None:
    workload, scenarios = load_workload_file(workload_path)
    results, baseline = run_scenarios(catalog, workload, scenarios)

    print(f"MizanBench cost simulation  (pricing as of {catalog.as_of})")
    print(f"workload: {workload.requests_per_day:,.0f} req/day x {workload.days:.0f} days, "
          f"{workload.avg_input_tokens:,.0f} in / {workload.avg_output_tokens:,.0f} out tokens avg\n")

    width = max(len(n) for n, _, _ in results) + 2
    print(f"{'scenario':<{width}} {'monthly':>12} {'per-request':>12} {'vs baseline':>14}")
    print("-" * (width + 42))
    for name, res, is_base in results:
        saved, frac = res.savings_vs(baseline)
        if res is baseline:
            tag = "baseline"
        elif saved > 0:
            tag = f"-{frac:.1%}"
        elif saved < 0:
            tag = f"+{-frac:.1%}"
        else:
            tag = "0.0%"  # exactly the baseline's cost: neither a saving nor an extra cost
        print(f"{name:<{width}} {_fmt_usd(res.monthly_cost):>12} {_fmt_usd(res.per_request_cost):>12} {tag:>14}")

    print("\nDetail (cascade/mix tiers):")
    for name, res, _ in results:
        if len(res.tiers) > 1:
            print(f"  {name}:")
            for t in res.tiers:
                print(f"    {t.model:<24} reached {t.requests:>12,.0f}  resolved {t.resolved:>12,.0f}  cost {_fmt_usd(t.cost)}")


def _error_text(exc: BaseException) -> str:
    # KeyError's str() wraps its message in quotes; YAML errors span lines.
    if isinstance(exc, yaml.MarkedYAMLError) and exc.problem_mark is not None:
        mark = exc.problem_mark
        return f"invalid YAML (line {mark.line + 1}, column {mark.column + 1}): {exc.problem}"
    text = exc.args[0] if isinstance(exc, KeyError) and exc.args else str(exc)
    return " ".join(str(text).split())


def _discard_stdout() -> None:
    """Point stdout at the null device after its reader has gone.

    Python flushes the standard streams again at exit; without this that
    flush fails a second time and prints "Exception ignored ...
    BrokenPipeError". This is the handling the Python documentation
    recommends (library/signal, "Note on SIGPIPE").
    """
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
    except (AttributeError, OSError, ValueError):
        pass  # stdout is not a real file (a caller's StringIO, say)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="mizanbench", description="MizanBench: open LLM cost simulator")
    p.add_argument("--version", action="version", version=f"mizanbench {__version__}")
    p.add_argument("-p", "--pricing", type=Path, default=None, help="custom pricing YAML (default: bundled catalog)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("models", help="list the pricing catalog")
    sp = sub.add_parser("simulate", help="run cost scenarios from a workload YAML")
    sp.add_argument("workload", type=Path, help="workload + scenarios YAML file")
    args = p.parse_args(argv)

    where = str(args.pricing) if args.pricing else "bundled pricing catalog"
    try:
        catalog = PricingCatalog.load(args.pricing)
        if args.cmd == "models":
            cmd_models(catalog)
        elif args.cmd == "simulate":
            where = str(args.workload)
            cmd_simulate(catalog, args.workload)
        # Flush here, so a reader that has gone is found inside this block
        # and not at interpreter shutdown.
        sys.stdout.flush()
    except BrokenPipeError:
        # The reader closed the pipe early (`mizanbench models | head`).
        # That is not an input error: stop quietly.
        _discard_stdout()
        return 1
    except OSError as exc:
        print(f"mizanbench: error: cannot read {exc.filename or where}: {exc.strerror or exc}", file=sys.stderr)
        return 1
    except (ValueError, KeyError, yaml.YAMLError) as exc:
        print(f"mizanbench: error: {where}: {_error_text(exc)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
