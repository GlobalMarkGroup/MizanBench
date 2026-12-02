"""Run workload files written by the calculator back through the package.

    python site/tests/check_yaml.py exported.json

site/tests/parity.mjs calls this. `exported.json` holds
{"files": {id: YAML text}, "numbers": YAML text of one list}. For each file
this prints what the package makes of it (the totals, the scenario names and
the CLI's own output), and for the list, each value as YAML read it and
whether YAML took it as a number. The reply is JSON on stdout.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
try:
    import mizanbench  # noqa: F401
except ModuleNotFoundError:  # not installed: use this checkout
    sys.path.insert(0, str(ROOT / "src"))

import yaml

from mizanbench import PricingCatalog, cli


def main() -> int:
    exported = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    catalog = PricingCatalog.load()
    reply = {"files": {}, "numbers": []}
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "workload.yaml"
        for key, text in exported["files"].items():
            path.write_text(text, encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["simulate", str(path)])
            if code != 0:
                reply["files"][key] = {"ok": False, "error": err.getvalue().strip()}
                continue
            workload, scenarios = cli.load_workload_file(path)
            results, baseline = cli.run_scenarios(catalog, workload, scenarios)
            reply["files"][key] = {
                "ok": True,
                "names": [name for name, _, _ in results],
                "monthly_cost": [res.monthly_cost for _, res, _ in results],
                "per_request_cost": [res.per_request_cost for _, res, _ in results],
                "baseline": next(i for i, (_, res, _) in enumerate(results) if res is baseline),
                "cli_text": out.getvalue(),
            }
    for value in yaml.safe_load(exported["numbers"]):
        is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
        reply["numbers"].append({"number": is_number, "value": float(value) if is_number else None})
    json.dump(reply, sys.stdout, ensure_ascii=True, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
