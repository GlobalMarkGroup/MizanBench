"""Write the parity cases for site/src/engine.js, as JSON on stdout.

    python site/tests/make_cases.py > cases.json
    node site/tests/parity.mjs cases.json

Every expected value comes from running the mizanbench package: each case is
written as a workload file and put through the real CLI (`main`), and the
numbers are read from the library's own results. Nothing here re-implements
the arithmetic. The random cases use a fixed seed, so the file is the same
on every run.
"""
from __future__ import annotations

import contextlib
import io
import json
import math
import random
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
try:
    import mizanbench
except ModuleNotFoundError:  # not installed: use this checkout
    sys.path.insert(0, str(ROOT / "src"))
    import mizanbench

import yaml

from mizanbench import PricingCatalog, cli
from mizanbench._numbers import finite_float

SEED = 20261202
RANDOM_CASES = 600
CATALOG = PricingCatalog.load()
MODELS = list(CATALOG.models)
EXAMPLE = yaml.safe_load((ROOT / "examples" / "workload.yaml").read_text())
NAN, INF = float("nan"), float("inf")


def encode(value):
    """JSON cannot hold nan or inf; write them as {"$float": "nan"} etc."""
    if isinstance(value, float) and not math.isfinite(value):
        return {"$float": "nan" if math.isnan(value) else ("inf" if value > 0 else "-inf")}
    if isinstance(value, dict):
        return {str(k): encode(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [encode(v) for v in value]
    return value


def catalog_data() -> dict:
    return {
        "as_of": CATALOG.as_of,
        "models": [
            {"name": m.name, "provider": m.provider, "input": m.input_per_1m, "output": m.output_per_1m,
             "tier": m.tier, "source": m.source, "verified": m.verified}
            for m in CATALOG.models.values()
        ],
    }


def run(doc, tmp: Path) -> tuple[object, dict]:
    """Put `doc` through the package. Returns (the document as the package
    read it, what the package made of it)."""
    path = tmp / "workload.yaml"
    path.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
    seen = yaml.safe_load(path.read_text(encoding="utf-8"))
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(["simulate", str(path)])
    if code != 0:
        return seen, {"ok": False, "error": err.getvalue().strip().replace(str(path), "workload.yaml")}

    workload, scenarios = cli.load_workload_file(path)
    results, baseline = cli.run_scenarios(CATALOG, workload, scenarios)
    # The "vs baseline" text is cut from the CLI's own output: the last word of
    # each scenario's row, which starts after the rule of dashes.
    printed = out.getvalue().split("\n")
    first_row = next(i for i, line in enumerate(printed) if line and set(line) == {"-"}) + 1
    rows = []
    for at, (name, res, is_base) in enumerate(results):
        saved, frac = res.savings_vs(baseline)
        tag = printed[first_row + at].split()[-1]
        rows.append({
            "name": name,
            "is_baseline": is_base,
            "monthly_cost": res.monthly_cost,
            "per_request_cost": res.per_request_cost,
            "saved": saved,
            "frac": frac,
            "monthly_text": cli._fmt_usd(res.monthly_cost),
            "per_request_text": cli._fmt_usd(res.per_request_cost),
            "tag": tag,
            "tiers": [
                {"model": t.model, "requests": t.requests, "resolved": t.resolved, "cost": t.cost,
                 "requests_text": f"{t.requests:,.0f}", "resolved_text": f"{t.resolved:,.0f}",
                 "cost_text": cli._fmt_usd(t.cost)}
                for t in res.tiers
            ],
        })
    return seen, {
        "ok": True,
        "workload": {
            "requests_per_day": workload.requests_per_day,
            "avg_input_tokens": workload.avg_input_tokens,
            "avg_output_tokens": workload.avg_output_tokens,
            "days": workload.days,
            "monthly_requests": workload.monthly_requests,
            "requests_per_day_text": f"{workload.requests_per_day:,.0f}",
            "days_text": f"{workload.days:.0f}",
            "avg_input_tokens_text": f"{workload.avg_input_tokens:,.0f}",
            "avg_output_tokens_text": f"{workload.avg_output_tokens:,.0f}",
        },
        "baseline": next(i for i, (_, res, _) in enumerate(results) if res is baseline),
        "results": rows,
        "cli_text": out.getvalue(),
    }


# ------------------------------------------------------------- fixed cases --

W = {"requests_per_day": 20000, "avg_input_tokens": 1200, "avg_output_tokens": 350, "days": 30}
ONE = [{"type": "single", "model": "gpt-5.6-sol"}]


def doc(workload=None, scenarios=None, **changes) -> dict:
    w = dict(W if workload is None else workload)
    w.update(changes)
    return {"workload": w, "scenarios": ONE if scenarios is None else scenarios}


def without(key: str) -> dict:
    return {k: v for k, v in W.items() if k != key}


def single(model, **more):
    return {"type": "single", "model": model, **more}


def mix(shares, **more):
    return {"type": "mix", "mix": shares, **more}


def cascade(tiers, **more):
    return {"type": "cascade", "tiers": tiers, **more}


NO_RATE = object()


def tier(model, rate=NO_RATE):
    return {"model": model} if rate is NO_RATE else {"model": model, "resolve_rate": rate}


def fixed_cases():
    yield "example", "examples/workload.yaml", EXAMPLE

    for name in MODELS:
        yield "model", f"single {name}", doc(scenarios=[single(name)])
    for name in MODELS:
        yield "model", f"single {name}, odd workload", doc(
            {"requests_per_day": 1234.5, "avg_input_tokens": 987.25, "avg_output_tokens": 0.1, "days": 31},
            [single(name, name=f"all {name}")])

    a, b, c, d = "gemini-2.5-flash", "claude-sonnet-5", "gpt-5.4-nano", "claude-opus-4.8"
    mixes = {
        "70/30": {a: 0.70, b: 0.30},
        "three ways": {a: 0.5, b: 0.25, c: 0.25},
        "thirds": {a: 1 / 3, b: 1 / 3, c: 1 / 3},
        "one model": {a: 1.0},
        "one model, integer share": {a: 1},
        "a zero share": {a: 0.0, b: 1.0},
        "integer shares": {a: 0, b: 1},
        "tenths": {m: 0.1 for m in MODELS[:10]},
        "sum just over, inside the tolerance": {a: 0.5, b: 0.5000005},
        "sum just under, inside the tolerance": {a: 0.5, b: 0.4999995},
        "small and large shares": {a: 1e-9, b: 0.999999999},
    }
    # Exactly on the edge of the 1e-6 tolerance, where the way of adding
    # decides. Added plainly, left to right, these are inside it; Python 3.12's
    # compensated sum() would put the first two outside. (The ones plain
    # addition puts outside are among the invalid cases.)
    mixes["on the edge of the tolerance, inside (over)"] = {a: 0.182, b: 0.395, c: 0.423001}
    mixes["on the edge of the tolerance, inside (under)"] = {a: 0.388, b: 0.45, c: 0.16199899999999998}
    mixes["on the edge of the tolerance, inside in this order"] = {a: 0.249, b: 0.608001, c: 0.143}
    for label, shares in mixes.items():
        yield "mix", f"mix: {label}", doc(scenarios=[single(d, baseline=True), mix(shares, name=label)])

    cascades = {
        "example": [tier(c, 0.65), tier(a, 0.80), tier(d)],
        "final tier at 1.5": [tier(c, 0.65), tier(a, 0.80), tier(d, 1.5)],
        "final tier at -3": [tier(c, 0.65), tier(d, -3)],
        "final tier at 0": [tier(c, 0.65), tier(d, 0)],
        "final tier rate as text": [tier(c, 0.65), tier(d, "0.25")],
        "rate as text": [tier(c, "0.65"), tier(d)],
        "rate as text with an exponent": [tier(c, "6.5e-1"), tier(d)],
        "one tier": [tier(d)],
        "one tier with a rate": [tier(d, 0.4)],
        "nothing resolves early": [tier(c, 0), tier(a, 0.0), tier(d)],
        "everything resolves first": [tier(c, 1), tier(a, 0.5), tier(d)],
        "four tiers": [tier(c, 0.5), tier(a, 0.5), tier(b, 0.5), tier(d)],
        "thirds": [tier(c, 1 / 3), tier(a, 1 / 3), tier(d)],
        "same model twice": [tier(c, 0.9), tier(c, 0.9), tier(d)],
    }
    for label, tiers in cascades.items():
        yield "cascade", f"cascade: {label}", doc(scenarios=[single(d, baseline=True), cascade(tiers, name=label)])

    three = [single("gpt-5.6-sol", name="frontier"), single(b, name="mid"), single(c, name="nano")]
    yield "baseline", "no baseline set: the first is the baseline", doc(scenarios=three)
    yield "baseline", "baseline is the cheapest", doc(
        scenarios=[three[0], three[1], dict(three[2], baseline=True)])
    yield "baseline", "baseline in the middle", doc(
        scenarios=[three[0], dict(three[1], baseline=True), three[2]])
    yield "baseline", "same cost as the baseline", doc(
        scenarios=[single("claude-fable-5.2", baseline=True), single("gpt-6.2-astra-le272k"),
                   single("claude-mythos-5.2")])
    yield "baseline", "same cost through a mix of one model and a one-tier cascade", doc(
        scenarios=[single(b, baseline=True), mix({b: 1.0}, name="mix of one"), cascade([tier(b)], name="one tier"),
                   single("claude-sonnet-5.5", name="same price")])
    yield "baseline", "same cost as a baseline that is not first", doc(
        scenarios=[single("gemini-4-carbon"), single(c), single("gemini-4-argon", baseline=True)])
    yield "baseline", "an extra cost too small to show", doc(
        scenarios=[single(b, baseline=True), mix({b: 0.99999, "gpt-5.6-sol": 0.00001}, name="a little dearer"),
                   mix({b: 0.9996, "gpt-5.6-sol": 0.0004}, name="rounds to 0.0"),
                   mix({b: 0.9994, "gpt-5.6-sol": 0.0006}, name="rounds to 0.1")])
    yield "baseline", "a saving too small to show", doc(
        scenarios=[single(b, baseline=True), mix({b: 0.99999, c: 0.00001}, name="a little cheaper"),
                   mix({b: 0.9995, c: 0.0005}, name="rounds to 0.0"),
                   mix({b: 0.999, c: 0.001}, name="rounds to 0.1")])
    yield "baseline", "baseline: false and baseline: 0 are not baselines", doc(
        scenarios=[dict(three[0], baseline=False), dict(three[1], baseline=0), dict(three[2], baseline=True)])
    yield "baseline", "baseline given as text", doc(scenarios=[three[0], dict(three[1], baseline="yes please")])

    yield "names", "no names", doc(scenarios=[
        single(d), mix({a: 0.5, b: 0.5}), cascade([tier(c, 0.5), tier(d)])])
    yield "names", "an empty name", doc(scenarios=[single(d, name=""), single(c, name="x")])
    yield "names", "names outside ASCII", doc(scenarios=[
        single(d, name="كل الطلبات إلى أوبس"), mix({a: 0.5, b: 0.5}, name="混合 50/50"),
        cascade([tier(c, 0.5), tier(d)], name="cascade — nano → frontier")])
    yield "names", "a long name", doc(scenarios=[single(d, name="n" * 90), single(c)])

    workloads = {
        "days left out": without("days"),
        "fractional values": {"requests_per_day": 0.5, "avg_input_tokens": 1200.75, "avg_output_tokens": 350.125, "days": 30.5},
        "no input tokens": dict(W, avg_input_tokens=0),
        "no output tokens": dict(W, avg_output_tokens=0),
        "negative zero tokens": dict(W, avg_input_tokens=-0.0),
        "numbers as text": {"requests_per_day": "20000", "avg_input_tokens": "1200.0", "avg_output_tokens": "+350", "days": "3e1"},
        "numbers as text, exponent forms": {"requests_per_day": "2E+4", "avg_input_tokens": "1.2e3", "avg_output_tokens": ".35e3", "days": "30."},
        "tiny": {"requests_per_day": 1e-3, "avg_input_tokens": 1e-3, "avg_output_tokens": 1e-3, "days": 1e-3},
        "large": {"requests_per_day": 1e12, "avg_input_tokens": 1e9, "avg_output_tokens": 1e9, "days": 365},
        "very large, still finite": {"requests_per_day": 1e150, "avg_input_tokens": 1e100, "avg_output_tokens": 1, "days": 1e40},
        "days round to even": dict(W, days=2.5),
        "half a request": dict(W, requests_per_day=0.5, days=1),
        "one request": {"requests_per_day": 1, "avg_input_tokens": 1, "avg_output_tokens": 1, "days": 1},
    }
    for label, w in workloads.items():
        yield "workload", f"workload: {label}", {"workload": w, "scenarios": EXAMPLE["scenarios"]}


# ----------------------------------------------------------- invalid cases --

# Text that Python's float() takes for a number (on some or all versions) and
# the package refuses: only ASCII digits, a sign, a point and an exponent count.
NOT_ASCII_NUMBERS = {
    "Arabic-Indic digits": "\u0661\u0662",
    "Extended Arabic-Indic digits": "\u06f1\u06f2",
    "Devanagari digits": "\u0967\u0968",
    "full-width digits": "\uff11\uff12",
    "Kawi digits": "\U00011f51\U00011f52",
    "Ol Onal digits": "\U0001e5f1\U0001e5f2",
    "ASCII and Arabic-Indic digits mixed": "1\u0662",
    "an underscore between digits": "1_2",
    "spaces around the number": " 12 ",
}

def invalid_cases():
    """(rule, label, document, text the calculator's message must contain)."""
    for key in W:
        yield "non-finite", f"{key} is nan", doc(**{key: NAN}), key
        yield "non-finite", f"{key} is inf", doc(**{key: INF}), key
        yield "non-finite", f"{key} is -inf", doc(**{key: -INF}), key
        yield "non-finite", f"{key} is the text 'inf'", doc(**{key: "inf"}), key
        yield "negative", f"{key} is negative", doc(**{key: -1}), key
        yield "negative", f"{key} is slightly negative", doc(**{key: -1e-300}), key
        yield "not a number", f"{key} is text", doc(**{key: "many"}), key
        yield "not a number", f"{key} is true", doc(**{key: True}), key
        yield "not a number", f"{key} is null", doc(**{key: None}), key
        yield "not a number", f"{key} is a list", doc(**{key: [1]}), key
    for key in W:
        for what, text in NOT_ASCII_NUMBERS.items():
            yield "number text", f"{key} as text: {what}", doc(**{key: text}), key
    for key in ("requests_per_day", "avg_input_tokens", "avg_output_tokens"):
        yield "missing", f"{key} is missing", doc(without(key)), key
    yield "out of range", "requests_per_day is 0", doc(requests_per_day=0), "requests_per_day"
    yield "out of range", "days is 0", doc(days=0), "days"
    yield "out of range", "days is -0.0", doc(days=-0.0), "days"
    yield "out of range", "both token averages are 0", doc(avg_input_tokens=0, avg_output_tokens=0), "avg_output_tokens"
    yield "out of range", "requests_per_day x days overflows", doc(requests_per_day=1e300, days=1e10), "requests_per_day"
    yield "missing", "no workload", {"scenarios": ONE}, "workload"
    yield "missing", "workload is a list", {"workload": [1, 2], "scenarios": ONE}, "workload"

    a, b, c, d = "gemini-2.5-flash", "claude-sonnet-5", "gpt-5.4-nano", "claude-opus-4.8"
    bad_mixes = {
        # On the edge of the tolerance and, added plainly, outside it. Python
        # 3.12's compensated sum() would let the first two through.
        "on the edge of the tolerance, outside (over)": ({a: 0.249, b: 0.143, c: 0.608001}, "sum"),
        "on the edge of the tolerance, outside (under)": ({a: 0.731, b: 0.089, c: 0.17999900000000005}, "sum"),
        "on the edge of the tolerance, outside in this order": ({a: 0.182, b: 0.423001, c: 0.395}, "sum"),
        "a share above 1": ({a: 1.5, b: -0.5}, "share"),
        "a share below 0": ({a: -0.1, b: 1.1}, "share"),
        "a share is nan": ({a: NAN, b: 0.5}, "share"),
        "a share is inf": ({a: INF, b: 0.5}, "share"),
        "a share is text": ({a: "0.5", b: 0.5}, "share"),
        "a share is null": ({a: None, b: 1.0}, "share"),
        "a share is true": ({a: True}, "share"),
        "shares sum to 0.9": ({a: 0.6, b: 0.3}, "sum"),
        "shares sum to 1.1": ({a: 0.6, b: 0.5}, "sum"),
        "shares sum just outside the tolerance": ({a: 0.5, b: 0.500002}, "sum"),
        "shares sum to 0": ({a: 0.0, b: 0.0}, "sum"),
        "an empty mix": ({}, "mix"),
        "a mix that is a list": ([a, b], "mix"),
        "an unknown model": ({"no-such-model": 1.0}, "no-such-model"),
    }
    for label, (shares, needle) in bad_mixes.items():
        yield "mix", f"mix: {label}", doc(scenarios=[mix(shares)]), needle
    yield "mix", "mix: no 'mix' key", doc(scenarios=[{"type": "mix"}]), "mix"

    bad_cascades = {
        "a middle tier with no rate": ([tier(a), tier(d)], "resolve_rate"),
        "a rate above 1": ([tier(a, 1.1), tier(d)], "resolve_rate"),
        "a rate below 0": ([tier(a, -0.1), tier(d)], "resolve_rate"),
        "a rate that is nan": ([tier(a, NAN), tier(d)], "resolve_rate"),
        "a rate that is inf": ([tier(a, INF), tier(d)], "resolve_rate"),
        "a rate that is text": ([tier(a, "most"), tier(d)], "resolve_rate"),
        "a rate that is null": ([tier(a, None), tier(d)], "resolve_rate"),
        "a rate that is true": ([tier(a, True), tier(d)], "resolve_rate"),
        "a final rate that is nan": ([tier(a, 0.5), tier(d, NAN)], "resolve_rate"),
        "a final rate that is null": ([tier(a, 0.5), tier(d, None)], "resolve_rate"),
        "a final rate that is true": ([tier(a, 0.5), tier(d, True)], "resolve_rate"),
        "a final rate that is text": ([tier(a, 0.5), tier(d, "rest")], "resolve_rate"),
        **{f"a rate as text: {what}": ([tier(a, text), tier(d)], "resolve_rate")
           for what, text in NOT_ASCII_NUMBERS.items()},
        "a final rate in Arabic-Indic digits": ([tier(a, 0.5), tier(d, "\u0660.\u0665")], "resolve_rate"),
        "a final rate with an underscore": ([tier(a, 0.5), tier(d, "0.2_5")], "resolve_rate"),
        "no tiers": ([], "tier"),
        "a tier with no model": ([{"resolve_rate": 0.5}, tier(d)], "model"),
        "a tier that is text": ([a, d], "model"),
        "an unknown model": ([tier("no-such-model", 0.5), tier(d)], "no-such-model"),
    }
    for label, (tiers, needle) in bad_cascades.items():
        yield "cascade", f"cascade: {label}", doc(scenarios=[cascade(tiers)]), needle
    yield "cascade", "cascade: no 'tiers' key", doc(scenarios=[{"type": "cascade"}]), "tiers"
    yield "cascade", "cascade: tiers is a mapping", doc(scenarios=[cascade({"model": a})]), "tiers"

    yield "scenarios", "no scenarios", {"workload": W, "scenarios": []}, "scenario"
    yield "scenarios", "scenarios left out", {"workload": W}, "scenario"
    yield "scenarios", "scenarios is null", {"workload": W, "scenarios": None}, "scenario"
    yield "scenarios", "scenarios is a mapping", {"workload": W, "scenarios": {"type": "single", "model": d}}, "scenario"
    yield "scenarios", "a scenario with no type", doc(scenarios=[{"model": d}]), "type"
    yield "scenarios", "a scenario that is text", doc(scenarios=["single"]), "type"
    yield "scenarios", "an unknown type", doc(scenarios=[{"type": "ensemble", "model": d}]), "ensemble"
    yield "scenarios", "single with no model", doc(scenarios=[{"type": "single"}]), "model"
    yield "scenarios", "single with an unknown model", doc(scenarios=[single("no-such-model")]), "no-such-model"
    yield "scenarios", "single with a model that is a number", doc(scenarios=[single(5)]), "model"
    yield "baseline", "two baselines", doc(scenarios=[single(d, baseline=True), single(a, baseline=True)]), "baseline"
    yield "baseline", "three baselines, one as text", doc(
        scenarios=[single(d, baseline=True), single(a, baseline=1), single(b, baseline="no")]), "baseline"

    huge = {"requests_per_day": 1e200, "avg_input_tokens": 1e200, "avg_output_tokens": 1, "days": 1}
    yield "non-finite total", "a monthly cost that overflows", doc(huge, [single(d, name="too big")]), "too big"
    yield "non-finite total", "a per-request cost that overflows", doc(
        dict(W, avg_input_tokens=1e308), [single(d, name="too big")]), "too big"
    yield "non-finite total", "a mix whose cost overflows", doc(
        huge, [mix({a: 0.5, b: 0.5}, name="too big")]), "too big"
    yield "non-finite total", "a cascade whose cost overflows", doc(
        huge, [cascade([tier(a, 0.5), tier(d)], name="too big")]), "too big"


# ------------------------------------------------------------ random cases --

def random_cases(rng: random.Random):
    def magnitude(lo: float, hi: float) -> float:
        return math.exp(rng.uniform(math.log(lo), math.log(hi)))

    def number(lo: float, hi: float):
        x = magnitude(lo, hi)
        style = rng.random()
        if style < 0.55:
            return max(1, round(x))
        if style < 0.80:
            return round(x, rng.randint(1, 4)) or x
        return x

    def rate():
        style = rng.random()
        if style < 0.08:
            return rng.choice([0, 1, 0.0, 1.0])
        if style < 0.75:
            return round(rng.random(), rng.randint(1, 4))
        return rng.random()

    for i in range(RANDOM_CASES):
        w = {"requests_per_day": number(0.01, 5e7),
             "avg_input_tokens": number(1, 4e5),
             "avg_output_tokens": number(1, 6e4)}
        zero = rng.random()
        if zero < 0.04:
            w["avg_input_tokens"] = 0
        elif zero < 0.08:
            w["avg_output_tokens"] = 0
        if rng.random() < 0.85:
            w["days"] = rng.choice([30, 30, 30, 31, 28, 7, 1, 365, 30.5, 0.25, number(0.1, 400)])
        scenarios = []
        for n in range(rng.randint(1, 6)):
            kind = rng.choice(["single", "mix", "cascade"])
            if kind == "single":
                scen = single(rng.choice(MODELS))
            elif kind == "mix":
                models = rng.sample(MODELS, rng.randint(1, 5))
                if rng.random() < 0.5:
                    weights = [rng.random() + 0.01 for _ in models]
                    total = sum(weights)
                    shares = [x / total for x in weights]
                else:
                    cuts = sorted(rng.randint(0, 100) for _ in range(len(models) - 1))
                    shares = [(hi - lo) / 100 for lo, hi in zip([0] + cuts, cuts + [100])]
                scen = mix(dict(zip(models, shares)))
            else:
                models = [rng.choice(MODELS) for _ in range(rng.randint(1, 5))]
                tiers = [tier(m, rate()) for m in models[:-1]]
                last = models[-1]
                tiers.append(tier(last) if rng.random() < 0.8 else tier(last, rng.choice([0.5, 1.5, -2, 0, 1e9])))
                scen = cascade(tiers)
            if rng.random() < 0.7:
                scen["name"] = f"{kind} {n + 1} of case {i}"
            scenarios.append(scen)
        if rng.random() < 0.7:
            rng.choice(scenarios)["baseline"] = True
        yield "random", f"random {i}", {"workload": w, "scenarios": scenarios}


# ---------------------------------------------------------- format cases --

def format_cases(rng: random.Random) -> list[dict]:
    """Numbers and how Python prints them, for each format the CLI uses."""
    formats = {
        "usd": cli._fmt_usd,
        "count": lambda x: f"{x:,.0f}",
        "days": lambda x: f"{x:.0f}",
        "percent": lambda x: f"{x:.1%}",
        "price3": lambda x: f"{x:.3f}",
        "price2": lambda x: f"{x:.2f}",
    }
    ties = [
        # exact ties: Python rounds these to the even neighbour, toFixed rounds them up
        0.125, 0.375, 0.625, 0.875, 2.5, 0.5, 1.5, 3.5, 4.5, 1234567.125, 0.0078125, 0.0234375,
        0.00125, 0.00375, 0.0025, 0.0075, 0.0625, 0.1875, 1000000.5, 2 ** 52 + 0.5, 2 ** 53,
        -0.125, -0.375, -2.5, -0.5, -1.5, -0.0078125,
        # near ties, which are not ties in binary
        0.005, 0.015, 0.045, 1.005, 2.675, 1.115, 8.345, 0.285, 1e-7, 5e-7, 4.9999995e-6,
        # the $0.01 boundary of _fmt_usd
        0.01, 0.009999999999999998, 0.0099999994, 0.0099999996, 0.00999, 0.010000000000000002,
        # zeros, signs, extremes
        0.0, -0.0, -0.001, -0.004, 5e-324, 1e-320, 2.2250738585072014e-308, 1e21, 1e22, 123456789012345680000.0,
        1.7976931348623157e308, 999.995, 999999.995, 0.999999, 99.95, 0.9995, 0.99949, 9900.0, 1285.35,
    ]
    values = list(ties)
    for _ in range(2500):
        values.append(math.exp(rng.uniform(math.log(1e-9), math.log(1e13))) * rng.choice([1, 1, 1, -1]))
    for _ in range(500):
        values.append(rng.randint(-2000000, 2000000) / rng.choice([8, 16, 64, 1024, 2000, 3]))
    return [{"x": x, **{name: fn(x) for name, fn in formats.items()}} for x in values]


# ------------------------------------------------------------ text cases --

def text_cases() -> list[dict]:
    """What the package's own check makes of a number typed as text."""
    texts = [
        "20000", "1200.5", " 350 ", "\t30\n", "+5", "-5", "5.", ".5", "1e5", "1E+5", "3e-2", "1_000", "1_0.5_0",
        "1e1_0", "0", "-0", "00012", "1.7976931348623157e308", "4.9e-324", "0.1", "0.30000000000000004",
        "١٢٣", "１２.５", "1٢", "۴۲", " 12", " 12　", "\x0b12\x0c",
        "\u0967\u0968", "\U00011f51\U00011f52", "\U0001e5f1\U0001e5f2", "\uff11.5", "\uff0b5", "\u22125", "1\u066b5",
        "1\uff455", "12 ", " 12", "1.2.3", "2.5E-1", ".35e3", "30.", "-.5", "+.5e+2", "1e+", "1.e1", "007",
        "", "   ", "abc", "1,000", "1 000", "1__0", "_1", "1_", "1_.5", "1._5", "1e_5", ".", "e5", "12e", "12e+",
        "0x10", "0b1", "1d5", "--1", "+-1", "$5", "5%", "five", "\x1c12", "12\x1f", "​12", "﻿12", "٫5",
        "inf", "-inf", "Infinity", "-Infinity", "nan", "NaN", "+nan", "infinit", "1e999", "-1e999", "1e-999",
    ]
    cases = []
    for text in texts:
        try:
            cases.append({"text": text, "ok": True, "value": finite_float("x", text)})
        except ValueError:
            cases.append({"text": text, "ok": False})
    return cases


def main() -> int:
    rng = random.Random(SEED)
    cases, counts = [], {}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        sources = [(kind, label, document, None) for kind, label, document in fixed_cases()]
        sources += [(f"invalid: {rule}", label, document, needle) for rule, label, document, needle in invalid_cases()]
        sources += [(kind, label, document, None) for kind, label, document in random_cases(rng)]
        for n, (kind, label, document, needle) in enumerate(sources):
            seen, expect = run(document, tmp)
            if kind.startswith("invalid") and expect["ok"]:
                raise SystemExit(f"make_cases: the package accepted an input meant to be invalid: {label}")
            if not kind.startswith("invalid") and kind != "random" and not expect["ok"]:
                raise SystemExit(f"make_cases: the package rejected an input meant to be valid: {label}: {expect['error']}")
            if kind == "random" and not expect["ok"]:
                kind = "random, rejected by the package"
            case = {"id": n, "kind": kind, "label": label, "doc": encode(seen), "expect": expect}
            if needle is not None:
                case["names"] = needle
            cases.append(case)
            counts[kind] = counts.get(kind, 0) + 1
    if counts.get("random", 0) < 500:
        raise SystemExit(f"make_cases: only {counts.get('random', 0)} valid random cases; 500 are required")

    formats = format_cases(rng)
    texts = text_cases()
    json.dump({
        "meta": {
            "mizanbench": mizanbench.__version__,
            "python": sys.version.split()[0],
            "seed": SEED,
            "counts": counts,
        },
        "catalog": catalog_data(),
        "cases": cases,
        "formats": formats,
        "texts": texts,
    }, sys.stdout, ensure_ascii=True, allow_nan=False)
    sys.stdout.write("\n")
    summary = ", ".join(f"{kind}: {n}" for kind, n in counts.items())
    print(f"make_cases: mizanbench {mizanbench.__version__} from {Path(mizanbench.__file__).resolve().parent} "
          f"on Python {sys.version.split()[0]}; "
          f"{len(cases)} workload cases ({summary}); {len(formats)} format values; {len(texts)} text values",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
