"""Bad input is rejected with ValueError (library) and with one clear line and
a non-zero exit (CLI), instead of being accepted silently.
"""
import contextlib
import io
import math
import os
import subprocess
import sys
import tempfile
import textwrap
import traceback
import unittest
from pathlib import Path

from mizanbench.cli import main
from mizanbench.pricing import ModelPrice, PricingCatalog
from mizanbench.simulator import Workload, simulate_cascade, simulate_mix

SRC = Path(__file__).resolve().parent.parent / "src"

NAN = float("nan")
INF = float("inf")


def catalog() -> PricingCatalog:
    return PricingCatalog({
        "cheap":    ModelPrice("cheap", "t", input_per_1m=0.10, output_per_1m=0.40),
        "frontier": ModelPrice("frontier", "t", input_per_1m=10.00, output_per_1m=40.00),
    }, as_of="test")


W = Workload(requests_per_day=1000, avg_input_tokens=1000, avg_output_tokens=500, days=10)

PRICING = """\
as_of: "2026-11-28"
models:
  cheap:    { provider: t, input: 0.10,  output: 0.40 }
  frontier: { provider: t, input: 10.00, output: 40.00 }
"""

WORKLOAD = """\
workload:
  requests_per_day: 1000
  avg_input_tokens: 1000
  avg_output_tokens: 500
  days: 10
"""

SCENARIOS = """\
scenarios:
  - { name: base, type: single, model: frontier, baseline: true }
  - { name: cheap, type: single, model: cheap }
"""


class TempFiles(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)

    def write(self, name: str, text: str) -> str:
        path = Path(self._dir.name) / name
        path.write_text(textwrap.dedent(text))
        return str(path)

    def run_cli(self, argv):
        """(exit code, stdout, stderr). An exception escaping main() is a
        traceback for the user, so it is recorded as such, not re-raised."""
        out, err = io.StringIO(), io.StringIO()
        code = None
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(argv)
            except SystemExit as e:
                code = e.code
            except BaseException:  # noqa: BLE001 - the point is to catch anything
                err.write(traceback.format_exc())
        return code, out.getvalue(), err.getvalue()

    def assertCleanFailure(self, argv, needle: str):
        code, _, err = self.run_cli(argv)
        self.assertNotIn("Traceback", err)
        self.assertIsNotNone(code, "main() raised instead of exiting")
        self.assertNotEqual(code, 0)
        lines = err.strip().splitlines()
        self.assertEqual(len(lines), 1, f"expected one line on stderr, got: {err!r}")
        self.assertTrue(lines[0].startswith("mizanbench: error: "), lines[0])
        self.assertIn(needle, lines[0])


# ---------------------------------------------------------------- workload --

class TestWorkloadValidation(unittest.TestCase):
    FIELDS = ("requests_per_day", "avg_input_tokens", "avg_output_tokens", "days")

    def make(self, **overrides):
        kw = dict(requests_per_day=1000, avg_input_tokens=1000, avg_output_tokens=500, days=10)
        kw.update(overrides)
        return Workload(**kw)

    def test_negative_rejected(self):
        for field in self.FIELDS:
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                self.make(**{field: -1})

    def test_non_finite_rejected(self):
        for field in self.FIELDS:
            for bad in (NAN, INF, -INF):
                with self.subTest(field=field, value=bad), self.assertRaisesRegex(ValueError, field):
                    self.make(**{field: bad})

    def test_zero_traffic_or_days_rejected(self):
        for field in ("requests_per_day", "days"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                self.make(**{field: 0})

    def test_zero_tokens_on_both_sides_rejected(self):
        with self.assertRaisesRegex(ValueError, "avg_input_tokens"):
            self.make(avg_input_tokens=0, avg_output_tokens=0)

    def test_zero_tokens_on_one_side_allowed(self):
        # Isolating input-only or output-only cost is a legitimate use.
        self.assertEqual(self.make(avg_output_tokens=0).avg_output_tokens, 0)
        self.assertEqual(self.make(avg_input_tokens=0).avg_input_tokens, 0)

    def test_bool_rejected(self):
        with self.assertRaisesRegex(ValueError, "days"):
            self.make(days=True)


# --------------------------------------------------------------------- mix --

class TestMixValidation(unittest.TestCase):
    def test_share_outside_unit_interval_rejected(self):
        # 1.5 + -0.5 == 1.0, so the sum check alone lets this through.
        with self.assertRaisesRegex(ValueError, "share"):
            simulate_mix(catalog(), W, {"cheap": 1.5, "frontier": -0.5})

    def test_non_finite_share_rejected(self):
        for bad in (NAN, INF):
            with self.subTest(value=bad), self.assertRaisesRegex(ValueError, "share"):
                simulate_mix(catalog(), W, {"cheap": bad})

    def test_empty_mix_rejected(self):
        with self.assertRaises(ValueError):
            simulate_mix(catalog(), W, {})


# ----------------------------------------------------------------- cascade --

class TestCascadeValidation(unittest.TestCase):
    def test_non_finite_rate_on_middle_tier_rejected(self):
        for bad in (NAN, INF):
            with self.subTest(value=bad), self.assertRaisesRegex(ValueError, "resolve_rate"):
                simulate_cascade(catalog(), W, [
                    {"model": "cheap", "resolve_rate": bad}, {"model": "frontier"},
                ])

    def test_non_finite_rate_on_final_tier_rejected(self):
        # The final tier's stated rate is not used (it resolves everything
        # left), but a non-finite value there is still an input error.
        for bad in (NAN, INF):
            with self.subTest(value=bad), self.assertRaisesRegex(ValueError, "resolve_rate"):
                simulate_cascade(catalog(), W, [
                    {"model": "cheap", "resolve_rate": 0.5},
                    {"model": "frontier", "resolve_rate": bad},
                ])

    def test_missing_rate_on_middle_tier_is_value_error(self):
        with self.assertRaisesRegex(ValueError, "resolve_rate"):
            simulate_cascade(catalog(), W, [{"model": "cheap"}, {"model": "frontier"}])

    def test_final_tier_still_resolves_everything(self):
        # Documented 0.1.x behaviour, unchanged in 0.1.2.
        res = simulate_cascade(catalog(), W, [
            {"model": "cheap", "resolve_rate": 0.8},
            {"model": "frontier", "resolve_rate": 0.1},
        ])
        self.assertAlmostEqual(res.tiers[1].resolved, res.tiers[1].requests)
        self.assertAlmostEqual(res.monthly_cost, 63.0)


# ----------------------------------------------------------------- pricing --

class TestPriceValidation(TempFiles):
    def test_model_price_rejects_bad_values(self):
        for bad in (-1.0, 0.0, NAN, INF):
            with self.subTest(value=bad), self.assertRaisesRegex(ValueError, "price"):
                ModelPrice("m", "t", input_per_1m=bad, output_per_1m=1.0)
            with self.subTest(value=bad), self.assertRaisesRegex(ValueError, "price"):
                ModelPrice("m", "t", input_per_1m=1.0, output_per_1m=bad)

    def test_custom_pricing_file_rejects_bad_prices(self):
        for bad in ("-1.0", "0", ".nan", ".inf"):
            with self.subTest(value=bad):
                path = self.write("p.yaml", f"""\
                    as_of: "2026-11-28"
                    models:
                      m: {{ provider: t, input: {bad}, output: 1.0 }}
                    """)
                with self.assertRaisesRegex(ValueError, "'m'"):
                    PricingCatalog.load(path)

    def test_custom_pricing_file_without_provenance_loads(self):
        cat = PricingCatalog.load(self.write("p.yaml", PRICING))
        self.assertEqual(set(cat.models), {"cheap", "frontier"})
        self.assertIsNone(cat.get("cheap").verified)
        self.assertIsNone(cat.get("cheap").source)

    def test_provenance_keys_are_read(self):
        cat = PricingCatalog.load(self.write("p.yaml", """\
            as_of: "2026-11-28"
            models:
              m: { provider: t, input: 1, output: 2, source: "https://example.com/p", verified: 2026-11-28 }
            """))
        self.assertEqual(cat.get("m").source, "https://example.com/p")
        self.assertEqual(cat.get("m").verified, "2026-11-28")  # unquoted YAML date -> str


# --------------------------------------------------------------------- CLI --

class TestCliRejectsBadInput(TempFiles):
    def simulate(self, workload_text: str, needle: str):
        pricing = self.write("pricing.yaml", PRICING)
        wl = self.write("w.yaml", workload_text)
        self.assertCleanFailure(["-p", pricing, "simulate", wl], needle)

    def test_negative_requests(self):
        self.simulate(WORKLOAD.replace("1000\n  avg_input", "-5\n  avg_input") + SCENARIOS,
                      "requests_per_day")

    def test_nan_tokens(self):
        self.simulate(WORKLOAD.replace("500", ".nan") + SCENARIOS, "avg_output_tokens")

    def test_inf_days(self):
        self.simulate(WORKLOAD.replace("days: 10", "days: .inf") + SCENARIOS, "days")

    def test_zero_days(self):
        self.simulate(WORKLOAD.replace("days: 10", "days: 0") + SCENARIOS, "days")

    def test_non_numeric_value(self):
        self.simulate(WORKLOAD.replace("days: 10", "days: ten") + SCENARIOS, "days")

    def test_missing_workload_field(self):
        self.simulate(WORKLOAD.replace("  avg_input_tokens: 1000\n", "") + SCENARIOS,
                      "avg_input_tokens")

    def test_mix_share_out_of_range(self):
        self.simulate(WORKLOAD + """\
scenarios:
  - name: bad mix
    type: mix
    mix: { cheap: 1.5, frontier: -0.5 }
""", "share")

    def test_non_finite_resolve_rate(self):
        self.simulate(WORKLOAD + """\
scenarios:
  - name: c
    type: cascade
    tiers:
      - { model: cheap, resolve_rate: 0.5 }
      - { model: frontier, resolve_rate: .nan }
""", "resolve_rate")

    def test_empty_scenarios(self):
        self.simulate(WORKLOAD + "scenarios: []\n", "scenarios")

    def test_missing_scenarios(self):
        self.simulate(WORKLOAD, "scenarios")

    def test_two_baselines(self):
        self.simulate(WORKLOAD + """\
scenarios:
  - { name: a, type: single, model: frontier, baseline: true }
  - { name: b, type: single, model: cheap, baseline: true }
""", "baseline")

    def test_unknown_model(self):
        self.simulate(WORKLOAD + "scenarios:\n  - { type: single, model: nope }\n", "nope")

    def test_unknown_scenario_type(self):
        self.simulate(WORKLOAD + "scenarios:\n  - { type: magic, model: cheap }\n", "magic")

    def test_missing_workload_file(self):
        self.assertCleanFailure(["simulate", str(Path(self._dir.name) / "absent.yaml")],
                                "absent.yaml")

    def test_bad_pricing_file(self):
        for bad in ("-1.0", "0", ".nan", ".inf"):
            with self.subTest(value=bad):
                pricing = self.write("bad.yaml", f"""\
                    as_of: "2026-11-28"
                    models:
                      m: {{ provider: t, input: 1.0, output: {bad} }}
                    """)
                self.assertCleanFailure(["-p", pricing, "models"], "'m'")

    def test_real_process_prints_no_traceback(self):
        pricing = self.write("pricing.yaml", PRICING)
        wl = self.write("w.yaml", WORKLOAD + "scenarios: []\n")
        env = dict(os.environ, PYTHONPATH=str(SRC))
        proc = subprocess.run(
            [sys.executable, "-m", "mizanbench.cli", "-p", pricing, "simulate", wl],
            capture_output=True, text=True, env=env,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(len(proc.stderr.strip().splitlines()), 1, proc.stderr)


class TestCliValidInputUnchanged(TempFiles):
    def test_simulate_with_custom_pricing(self):
        pricing = self.write("pricing.yaml", PRICING)
        wl = self.write("w.yaml", WORKLOAD + SCENARIOS)
        code, out, err = self.run_cli(["-p", pricing, "simulate", wl])
        self.assertEqual(code, 0, err)
        # frontier: 10_000 req x 0.03 = $300.00 ; cheap: x 0.0003 = $3.00
        self.assertIn("$300.00", out)
        self.assertIn("$3.00", out)
        self.assertIn("-99.0%", out)

    def test_models_shows_verified_column(self):
        pricing = self.write("pricing.yaml", """\
            as_of: "2026-11-28"
            models:
              checked:   { provider: t, input: 1, output: 2, source: "https://example.com", verified: "2026-11-01" }
              unchecked: { provider: t, input: 3, output: 4 }
            """)
        code, out, err = self.run_cli(["-p", pricing, "models"])
        self.assertEqual(code, 0, err)
        self.assertIn("verified", out.splitlines()[2])
        checked = next(l for l in out.splitlines() if l.startswith("checked"))
        unchecked = next(l for l in out.splitlines() if l.startswith("unchecked"))
        self.assertIn("2026-11-01", checked)
        self.assertTrue(unchecked.rstrip().endswith("-"), unchecked)

    def test_bundled_models_lists_every_entry_with_a_date(self):
        code, out, err = self.run_cli(["models"])
        self.assertEqual(code, 0, err)
        rows = [l for l in out.splitlines()[4:] if l.strip()]
        self.assertEqual(len(rows), len(PricingCatalog.load().models))
        for row in rows:
            self.assertRegex(row, r"\d{4}-\d{2}-\d{2}\s*$")


if __name__ == "__main__":
    unittest.main()
