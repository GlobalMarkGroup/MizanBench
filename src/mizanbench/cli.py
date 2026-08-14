"""Command-line interface.

  mizanbench models                       list the pricing catalog
  mizanbench simulate examples/workload.yaml   run scenarios from a workload file
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from .pricing import PricingCatalog
from .simulator import Workload, simulate_cascade, simulate_mix, simulate_single

def _fmt_usd(x: float) -> str:
    return f"${x:,.2f}" if x >= 0.01 else f"${x:.6f}"


def cmd_models(catalog: PricingCatalog) -> None:
    print(f"MizanBench pricing catalog (as of {catalog.as_of}, USD per 1M tokens)\n")
    rows = sorted(catalog.models.values(), key=lambda m: (m.provider, m.input_per_1m))
    print(f"{'model':<24} {'provider':<10} {'tier':<9} {'input':>8} {'output':>8}")
    print("-" * 64)
    for m in rows:
        print(f"{m.name:<24} {m.provider:<10} {m.tier:<9} {m.input_per_1m:>8.3f} {m.output_per_1m:>8.2f}")


def cmd_simulate(catalog: PricingCatalog, workload_path: Path) -> None:
    doc = yaml.safe_load(workload_path.read_text())
    w = doc["workload"]
    workload = Workload(
        requests_per_day=float(w["requests_per_day"]),
        avg_input_tokens=float(w["avg_input_tokens"]),
        avg_output_tokens=float(w["avg_output_tokens"]),
        days=float(w.get("days", 30)),
    )
    print(f"MizanBench cost simulation  (pricing as of {catalog.as_of})")
    print(f"workload: {workload.requests_per_day:,.0f} req/day x {workload.days:.0f} days, "
          f"{workload.avg_input_tokens:,.0f} in / {workload.avg_output_tokens:,.0f} out tokens avg\n")

    results = []
    baseline = None
    for scen in doc["scenarios"]:
        kind = scen["type"]
        if kind == "single":
            res = simulate_single(catalog, workload, scen["model"])
            name = scen.get("name", f"single: {scen['model']}")
        elif kind == "mix":
            res = simulate_mix(catalog, workload, scen["mix"])
            name = scen.get("name", "mix")
        elif kind == "cascade":
            res = simulate_cascade(catalog, workload, scen["tiers"])
            name = scen.get("name", "cascade")
        else:
            raise ValueError(f"Unknown scenario type: {kind}")
        results.append((name, res, scen.get("baseline", False)))
        if scen.get("baseline"):
            baseline = res

    if baseline is None:
        baseline = results[0][1]

    width = max(len(n) for n, _, _ in results) + 2
    print(f"{'scenario':<{width}} {'monthly':>12} {'per-request':>12} {'vs baseline':>14}")
    print("-" * (width + 42))
    for name, res, is_base in results:
        saved, frac = res.savings_vs(baseline)
        tag = "baseline" if res is baseline else f"-{frac:.1%}" if saved > 0 else f"+{-frac:.1%}"
        print(f"{name:<{width}} {_fmt_usd(res.monthly_cost):>12} {_fmt_usd(res.per_request_cost):>12} {tag:>14}")

    print("\nDetail (cascade/mix tiers):")
    for name, res, _ in results:
        if len(res.tiers) > 1:
            print(f"  {name}:")
            for t in res.tiers:
                print(f"    {t.model:<24} reached {t.requests:>12,.0f}  resolved {t.resolved:>12,.0f}  cost {_fmt_usd(t.cost)}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="mizanbench", description="MizanBench: open LLM cost simulator")
    p.add_argument("-p", "--pricing", type=Path, default=None, help="custom pricing YAML (default: bundled catalog)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("models", help="list the pricing catalog")
    sp = sub.add_parser("simulate", help="run cost scenarios from a workload YAML")
    sp.add_argument("workload", type=Path, help="workload + scenarios YAML file")
    args = p.parse_args(argv)

    catalog = PricingCatalog.load(args.pricing)
    if args.cmd == "models":
        cmd_models(catalog)
    elif args.cmd == "simulate":
        cmd_simulate(catalog, args.workload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
