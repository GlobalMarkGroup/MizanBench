"""Build the MizanBench site: one self-contained file, site/dist/index.html.

    python site/build.py            write site/dist/index.html
    python site/build.py --check    rebuild, and fail if the committed file differs

Everything that can drift is taken from the package at build time: the
pricing catalogue (through the package's own loader), the version
(`mizanbench.__version__`), and the two terminal samples, which are the real
output of `mizanbench models` and `mizanbench simulate examples/workload.yaml`.

The build is deterministic: no timestamps, no random IDs. The same inputs
give the same bytes, which is what lets `--check` (and CI) prove that the
committed page matches the package.

Standard library, plus the package and its one dependency (PyYAML).
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import html
import io
import json
import re
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent
SRC = SITE / "src"
OUT = SITE / "dist" / "index.html"
EXAMPLE = ROOT / "examples" / "workload.yaml"
FONT = SRC / "fonts" / "saira-vf-w100-125-400-700.woff2"

try:
    import mizanbench
except ModuleNotFoundError:  # not installed: use this checkout
    sys.path.insert(0, str(ROOT / "src"))
    import mizanbench

import yaml

from mizanbench import PricingCatalog, cli

MAX_BYTES = 400_000
MODEL_ROWS_SHOWN = 5
# A price whose `verified` date is more than this many days before the
# catalogue's `as_of` was carried forward, not re-checked, and the page says so.
CARRIED_FORWARD_DAYS = 30
CARRIED_FORWARD = "Carried forward: last checked {verified}, not re-checked since. Treat as indicative."
# The entry known to be carried forward when this check was written, and the
# date it then had. While the catalogue still records that date for it, the
# built page must show the label on its row and hand it to the calculator.
KNOWN_CARRIED_FORWARD = ("llama-3.1-8b-groq", "2026-07-27")

# Text that must never appear on the page: each was wrong on the old page, or
# is a claim this page does not make.
FORBIDDEN = [
    r"(?<![\d.])0\.1\.1(?![\d.])", r"--workload", r"0 runtime", r"launch announcement", r"1,400 in",
    r"trusted by", r"production-ready",
    r"bundled example",   # examples/workload.yaml is in the repository, not in the wheel or the sdist
]
# Characters the embedded Saira subset can draw, beyond ASCII. Anything else
# (an emoji, an arrow) would fall back to another font, so none is allowed.
SUBSET = {0xA0, 0xA9, 0xB7, 0x2013, 0x2014, 0x2018, 0x2019, 0x201C, 0x201D, 0x2026}
# Ways a page can load something from elsewhere.
EXTERNAL = [
    r"<script[^>]*\ssrc=", r"<link[^>]*rel=[\"']?(?:stylesheet|preconnect|preload|dns-prefetch)", r"<img\b",
    r"<iframe\b", r"<object\b", r"<embed\b", r"@import", r"url\((?![\"']?data:)", r"\bfetch\(", r"XMLHttpRequest",
    r"sendBeacon", r"WebSocket", r"EventSource", r"localStorage", r"sessionStorage", r"indexedDB", r"document\.cookie",
]


class BuildError(Exception):
    pass


def check_package() -> None:
    """The page must be built from this checkout's package, not another copy."""
    package = Path(mizanbench.__file__).resolve().parent
    for ours in sorted((ROOT / "src" / "mizanbench").rglob("*")):
        if ours.suffix not in (".py", ".yaml"):
            continue
        theirs = package / ours.relative_to(ROOT / "src" / "mizanbench")
        if not theirs.is_file() or theirs.read_bytes() != ours.read_bytes():
            raise BuildError(
                f"the imported mizanbench ({package}) is not this checkout: {ours.relative_to(ROOT)} differs. "
                "Run `pip install -e .` here, or uninstall the other copy.")


def run_cli(*argv: str) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli.main(list(argv))
    if code != 0:
        raise BuildError(f"`mizanbench {' '.join(argv)}` exited with status {code}")
    return out.getvalue()


def catalog_data(catalog: PricingCatalog) -> dict:
    return {
        "as_of": catalog.as_of,
        "models": [
            {"name": m.name, "provider": m.provider, "input": m.input_per_1m, "output": m.output_per_1m,
             "tier": m.tier, "source": m.source, "verified": m.verified}
            for m in catalog.models.values()
        ],
    }


def is_carried_forward(verified: str | None, as_of: str) -> bool:
    """True if `verified` is more than CARRIED_FORWARD_DAYS days before `as_of`.
    An entry with no date is not labelled either way: it has nothing to show."""
    if not verified:
        return False
    return (date.fromisoformat(as_of) - date.fromisoformat(verified)).days > CARRIED_FORWARD_DAYS


def carried_forward(catalog: PricingCatalog) -> dict[str, str]:
    """{model name: what the page shows in place of "Verified <date>"}, worked
    out from each entry's own date. No model is named here."""
    return {
        m.name: CARRIED_FORWARD.format(verified=m.verified)
        for m in catalog.models.values() if is_carried_forward(m.verified, catalog.as_of)
    }


def as_json(value) -> str:
    """JSON that is safe inside a <script> element."""
    text = json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    return text.replace("</", "<\\/")


def terminal(models_out: str, simulate_out: str) -> str:
    """The hero's terminal: the head of `mizanbench models`, then all of
    `mizanbench simulate`. Every output line is the CLI's own; the one line
    that is not output says how many rows were left out."""
    lines = models_out.rstrip("\n").split("\n")
    head = 4 + MODEL_ROWS_SHOWN            # title, blank, column names, rule, then rows
    if len(lines) <= head:
        raise BuildError("`mizanbench models` printed fewer rows than the page shows")
    prompt = '<span class="p">$</span> <span class="c">{}</span>\n'
    return (
        prompt.format("mizanbench models")
        + html.escape("\n".join(lines[:head]), quote=False) + "\n"
        + f'<span class="more">… {len(lines) - head} more rows</span>\n\n'
        + prompt.format("mizanbench simulate workload.yaml")
        + html.escape(simulate_out.rstrip("\n"), quote=False)
    )


def static_results(catalog: PricingCatalog, simulate_out: str) -> str:
    """The example's results as a table, for readers without JavaScript. The
    figures are cut from the CLI's own output, not computed again here."""
    workload, scenarios = cli.load_workload_file(EXAMPLE)
    results, _ = cli.run_scenarios(catalog, workload, scenarios)
    lines = simulate_out.split("\n")
    caption = lines[1]
    if not caption.startswith("workload: "):
        raise BuildError("unexpected `mizanbench simulate` output: no workload line")
    rule = next(i for i, line in enumerate(lines) if line and set(line) == {"-"})
    rows = []
    for (name, _, _), line in zip(results, lines[rule + 1:]):
        if not line.startswith(name):
            raise BuildError(f"unexpected `mizanbench simulate` output for scenario {name!r}")
        monthly, per_request, tag = line[len(name):].split()
        rows.append(
            f'          <tr><th scope="row">{html.escape(name)}</th><td class="r">{html.escape(monthly)}</td>'
            f'<td class="r">{html.escape(per_request)}</td><td class="r">{html.escape(tag)}</td></tr>')
    return "\n".join([
        '      <div class="scroll" tabindex="0" role="region" aria-label="Example results">',
        '        <table class="res">',
        f'          <caption>Example {html.escape(caption)}</caption>',
        '          <thead><tr><th scope="col">Scenario</th><th scope="col" class="r">Monthly</th>'
        '<th scope="col" class="r">Per request</th><th scope="col" class="r">vs baseline</th></tr></thead>',
        '          <tbody>',
        *rows,
        '          </tbody>',
        '        </table>',
        '      </div>',
    ])


def catalog_table(catalog: PricingCatalog) -> str:
    """Every model, in the order `mizanbench models` lists them."""
    rows = []
    carried = carried_forward(catalog)
    for m in sorted(catalog.models.values(), key=lambda m: (m.provider, m.input_per_1m)):
        if m.name in carried:
            verified = f'<td class="carried">{html.escape(carried[m.name])}</td>'
        else:
            verified = f'<td>{html.escape(m.verified or "-")}</td>'
        source = "-"
        if m.source:
            source = f'<a href="{html.escape(m.source)}" rel="noopener">{html.escape(urlsplit(m.source).netloc)}</a>'
        rows.append(
            f'          <tr><th scope="row">{html.escape(m.name)}</th><td>{html.escape(m.provider)}</td>'
            f'<td>{html.escape(m.tier)}</td><td class="r">{m.input_per_1m:.3f}</td><td class="r">{m.output_per_1m:.2f}</td>'
            f'{verified}<td>{source}</td></tr>')
    return "\n".join([
        '        <table>',
        f'          <caption>USD per 1M tokens, as of {html.escape(catalog.as_of)}.</caption>',
        '          <thead><tr><th scope="col">Model</th><th scope="col">Provider</th><th scope="col">Tier</th>'
        '<th scope="col" class="r">Input</th><th scope="col" class="r">Output</th><th scope="col">Verified</th>'
        '<th scope="col">Source</th></tr></thead>',
        '          <tbody>',
        *rows,
        '          </tbody>',
        '        </table>',
    ])


def script() -> str:
    """engine.js and ui.js in one function scope. engine.js is an ES module
    for the parity test; here its `export` keywords are dropped."""
    engine = (SRC / "engine.js").read_text(encoding="utf-8")
    ui = (SRC / "ui.js").read_text(encoding="utf-8")
    for name, source in (("engine.js", engine), ("ui.js", ui)):
        if re.search(r"^\s*import\b", source, flags=re.M):
            raise BuildError(f"{name} must not import anything: the page is one file")
        if "</script" in source.lower():
            raise BuildError(f"{name} contains '</script'")
    engine, n = re.subn(r"^export (?=(?:class|function|const|let)\b)", "", engine, flags=re.M)
    if n == 0 or re.search(r"^\s*export\b", engine, flags=re.M):
        raise BuildError("engine.js has an export this build does not understand")
    return "(function () {\n'use strict';\n\n" + engine + "\n" + ui + "})();\n"


def fill(template: str, values: dict[str, str]) -> str:
    used = set()

    def put(match: re.Match) -> str:
        used.add(match.group(1))
        if match.group(1) not in values:
            raise BuildError(f"the template asks for {{{{{match.group(1)}}}}}, which the build does not provide")
        return values[match.group(1)]

    out = re.sub(r"\{\{(\w+)\}\}", put, template)
    unused = set(values) - used
    if unused:
        raise BuildError(f"the template never uses: {', '.join(sorted(unused))}")
    return out


def build() -> bytes:
    check_package()
    catalog = PricingCatalog.load()
    models_out = run_cli("models")
    simulate_out = run_cli("simulate", str(EXAMPLE))
    example = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))

    css = fill((SRC / "page.css").read_text(encoding="utf-8"),
               {"font_b64": base64.b64encode(FONT.read_bytes()).decode("ascii")})
    page = fill((SRC / "page.html").read_text(encoding="utf-8"), {
        "version": html.escape(mizanbench.__version__),
        "as_of": html.escape(catalog.as_of),
        "css": css,
        "term": terminal(models_out, simulate_out),
        "static_results": static_results(catalog, simulate_out),
        "catalog_table": catalog_table(catalog),
        "model_count": str(len(catalog.models)),
        "catalog_json": as_json(catalog_data(catalog)),
        "example_json": as_json({"version": mizanbench.__version__, "doc": example,
                                 "carried": carried_forward(catalog)}),
        "script": script(),
    })
    data = page.encode("utf-8")
    guard(page, len(data), catalog)
    return data


# ------------------------------------------------------------------ guards --

def visible_text(page: str) -> str:
    text = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.S | re.I)
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    return " ".join(html.unescape(text).split())


def check_carried_forward(page: str, catalog: PricingCatalog) -> list[str]:
    """The rule itself, and that the page shows its result."""
    problems = []
    rule = [("2026-12-02", "2026-12-02", False), ("2026-11-02", "2026-12-02", False),   # 30 days: not yet
            ("2026-11-01", "2026-12-02", True), ("2026-07-27", "2026-12-02", True), (None, "2026-12-02", False)]
    for verified, as_of, expected in rule:
        if is_carried_forward(verified, as_of) != expected:
            problems.append(f"carried-forward rule: verified {verified}, as_of {as_of} should be {expected}")

    rows = dict(re.findall(r'<tr><th scope="row">([^<]+)</th>(.*?)</tr>', page))
    found = re.search(r'<script type="application/json" id="mb-example">(.*?)</script>', page, flags=re.S)
    handed = json.loads(found.group(1)).get("carried", {}) if found else {}
    expected = carried_forward(catalog)
    name, known_date = KNOWN_CARRIED_FORWARD
    known = catalog.models.get(name)
    if known is not None and known.verified == known_date and name not in expected:
        problems.append(f"{name} (verified {known_date}, as_of {catalog.as_of}) is not counted as carried forward")
    for m in catalog.models.values():
        label = expected.get(m.name)
        row = html.unescape(rows.get(m.name, ""))
        if label:
            if label not in row:
                problems.append(f"{m.name}: its row in the model table does not say {label!r}")
            if handed.get(m.name) != label:
                problems.append(f"{m.name}: the calculator is not given its carried-forward label")
        elif "Carried forward" in row or m.name in handed:
            problems.append(f"{m.name}: labelled carried forward, but verified {m.verified} is within "
                            f"{CARRIED_FORWARD_DAYS} days of {catalog.as_of}")
    return problems


def guard(page: str, size: int, catalog: PricingCatalog) -> None:
    """Checks on the built page. Any failure stops the build."""
    problems = check_carried_forward(page, catalog)
    if size >= MAX_BYTES:
        problems.append(f"the page is {size} bytes; the limit is {MAX_BYTES}")
    if "{{" in page:
        problems.append("an unfilled {{placeholder}} is left in the page")

    bare = re.sub(r"data:[a-z0-9/+.-]+;base64,[A-Za-z0-9+/=]+", "data:", page)   # data URIs out first
    for pattern in FORBIDDEN:
        for where, text in (("the page text", visible_text(bare)), ("the page source", bare)):
            found = re.search(pattern, text, flags=re.I)
            if found:
                problems.append(f"accuracy guard: {found.group(0)!r} is in {where}")
    strays = sorted({ch for ch in bare if ord(ch) > 126 and ord(ch) not in SUBSET})
    if strays:
        problems.append("characters the embedded font cannot draw (no emoji, no arrows): "
                        + " ".join(f"U+{ord(ch):04X}" for ch in strays))
    for pattern in EXTERNAL:
        found = re.search(pattern, bare, flags=re.I)
        if found:
            problems.append(f"offline guard: {found.group(0)!r} could load or store something outside the page")

    levels = [int(n) for n in re.findall(r"<h([1-6])\b", page)]
    if levels.count(1) != 1:
        problems.append(f"expected one h1, found {levels.count(1)}")
    for before, after in zip(levels, levels[1:]):
        if after > before + 1:
            problems.append(f"heading order: an h{after} follows an h{before}")
            break
    if problems:
        raise BuildError("the built page failed its checks:\n  - " + "\n  - ".join(problems))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build site/dist/index.html from the package and site/src.")
    parser.add_argument("--check", action="store_true",
                        help="rebuild and exit non-zero if site/dist/index.html differs; write nothing")
    args = parser.parse_args(argv)
    try:
        data = build()
    except BuildError as exc:
        print(f"build.py: error: {exc}", file=sys.stderr)
        return 1
    digest = hashlib.sha256(data).hexdigest()
    where = OUT.relative_to(ROOT)
    if args.check:
        if not OUT.is_file():
            print(f"build.py: {where} is missing; run `python site/build.py` and commit the result", file=sys.stderr)
            return 1
        if OUT.read_bytes() != data:
            print(f"build.py: {where} is out of date: it is not what the package and site/src build now.\n"
                  "Run `python site/build.py` and commit the result.", file=sys.stderr)
            return 1
        print(f"{where} is up to date: {len(data)} bytes, sha256 {digest}")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(data)
    print(f"wrote {where}: {len(data)} bytes, sha256 {digest} "
          f"(mizanbench {mizanbench.__version__}, prices as of {PricingCatalog.load().as_of})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
