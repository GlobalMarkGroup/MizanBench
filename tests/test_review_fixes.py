"""Regression tests for the review of the 0.1.2 pull request: oversized
numbers, the final cascade tier's ignored rate, one scenario validator for
both entry points, and strict YYYY-MM-DD dates in pricing files.
"""
import unittest
from pathlib import Path

from mizanbench.cli import run_scenarios
from mizanbench.pricing import ModelPrice, PricingCatalog
from mizanbench.simulator import Workload, simulate_cascade, simulate_mix, simulate_single

from test_validation import PRICING, SCENARIOS, WORKLOAD, W, TempFiles, catalog

# A YAML integer this long parses to a Python int that float() cannot hold.
HUGE = 10 ** 309
HUGE_YAML = str(HUGE)
EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "workload.yaml"


# ------------------------------------------------------- oversized numbers --

class TestOversizedNumbersLibrary(unittest.TestCase):
    def test_workload_fields(self):
        for field in ("requests_per_day", "avg_input_tokens", "avg_output_tokens", "days"):
            kw = dict(requests_per_day=1000, avg_input_tokens=1000, avg_output_tokens=500, days=10)
            kw[field] = HUGE
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                Workload(**kw)

    def test_monthly_request_count_too_large(self):
        # Each value fits in a float; their product does not.
        with self.assertRaisesRegex(ValueError, "requests_per_day"):
            Workload(requests_per_day=10 ** 300, avg_input_tokens=1, avg_output_tokens=1, days=10 ** 10)

    def test_mix_share(self):
        with self.assertRaisesRegex(ValueError, "share"):
            simulate_mix(catalog(), W, {"cheap": HUGE})

    def test_resolve_rate_middle_and_final_tier(self):
        for tiers in ([{"model": "cheap", "resolve_rate": HUGE}, {"model": "frontier"}],
                      [{"model": "cheap", "resolve_rate": 0.5}, {"model": "frontier", "resolve_rate": HUGE}]):
            with self.subTest(tiers=len(tiers)), self.assertRaisesRegex(ValueError, "resolve_rate"):
                simulate_cascade(catalog(), W, tiers)

    def test_model_price(self):
        with self.assertRaisesRegex(ValueError, "input price"):
            ModelPrice("m", "t", input_per_1m=HUGE, output_per_1m=1.0)


class TestOversizedNumbersFiles(TempFiles):
    def test_custom_pricing_file_library(self):
        path = self.write("p.yaml", f'as_of: "2026-11-28"\nmodels:\n  m: {{ provider: t, input: {HUGE_YAML}, output: 1 }}\n')
        with self.assertRaisesRegex(ValueError, "'m'.*input"):
            PricingCatalog.load(path)

    def simulate(self, workload_text: str, needle: str):
        pricing = self.write("pricing.yaml", PRICING)
        wl = self.write("w.yaml", workload_text)
        self.assertCleanFailure(["-p", pricing, "simulate", wl], needle)

    def test_cli_workload_field(self):
        self.simulate(WORKLOAD.replace("days: 10", f"days: {HUGE_YAML}") + SCENARIOS, "days")

    def test_cli_mix_share(self):
        self.simulate(WORKLOAD + f"scenarios:\n  - {{ type: mix, mix: {{ cheap: {HUGE_YAML} }} }}\n", "share")

    def test_cli_resolve_rate(self):
        self.simulate(WORKLOAD + f"""\
scenarios:
  - type: cascade
    tiers:
      - {{ model: cheap, resolve_rate: {HUGE_YAML} }}
      - {{ model: frontier }}
""", "resolve_rate")

    def test_cli_custom_price(self):
        pricing = self.write("bad.yaml", f'as_of: "2026-11-28"\nmodels:\n  m: {{ provider: t, input: 1, output: {HUGE_YAML} }}\n')
        self.assertCleanFailure(["-p", pricing, "models"], "'m'")


# --------------------------------------------------- final cascade tier --

class TestFinalTierRateIgnored(TempFiles):
    """0.1.1 behaviour: the final tier accepts any finite resolve_rate,
    ignores it, and resolves all remaining traffic."""

    def test_any_finite_rate_is_ignored(self):
        expected = simulate_cascade(catalog(), W, [
            {"model": "cheap", "resolve_rate": 0.8}, {"model": "frontier"},
        ]).monthly_cost
        for rate in (1.5, -3, 0, 1, 42):
            with self.subTest(rate=rate):
                res = simulate_cascade(catalog(), W, [
                    {"model": "cheap", "resolve_rate": 0.8},
                    {"model": "frontier", "resolve_rate": rate},
                ])
                self.assertAlmostEqual(res.monthly_cost, expected)
                self.assertAlmostEqual(res.tiers[-1].resolved, res.tiers[-1].requests)

    def test_single_tier_cascade_ignores_its_rate(self):
        res = simulate_cascade(catalog(), W, [{"model": "cheap", "resolve_rate": 7}])
        self.assertAlmostEqual(res.tiers[0].resolved, 10_000)

    @unittest.skipUnless(EXAMPLE.exists(), "examples/workload.yaml is not shipped in the sdist")
    def test_example_workload_with_final_rate_1_5(self):
        text = EXAMPLE.read_text()
        final = "- { model: claude-opus-4.8 }"
        self.assertIn(final, text)
        wl = self.write("w.yaml", text.replace(final, "- { model: claude-opus-4.8, resolve_rate: 1.5 }"))
        code, out, err = self.run_cli(["simulate", wl])
        self.assertEqual(code, 0, err)
        cascade = next(l for l in out.splitlines() if l.startswith("cascade nano -> small -> frontier"))
        self.assertIn("$1,285.35", cascade)


# ------------------------------------------------ one scenario validator --

class TestRunScenariosValidates(unittest.TestCase):
    def run_it(self, scenarios):
        return run_scenarios(catalog(), W, scenarios)

    def test_empty_list(self):
        with self.assertRaisesRegex(ValueError, "scenarios"):
            self.run_it([])

    def test_not_a_list(self):
        with self.assertRaisesRegex(ValueError, "scenarios"):
            self.run_it(None)

    def test_two_baselines(self):
        with self.assertRaisesRegex(ValueError, "baseline"):
            self.run_it([
                {"name": "a", "type": "single", "model": "frontier", "baseline": True},
                {"name": "b", "type": "single", "model": "cheap", "baseline": True},
            ])

    def test_scenario_without_type(self):
        with self.assertRaisesRegex(ValueError, "type"):
            self.run_it([{"model": "cheap"}])

    def test_valid_list_still_runs(self):
        results, baseline = self.run_it([
            {"name": "a", "type": "single", "model": "frontier", "baseline": True},
            {"name": "b", "type": "single", "model": "cheap"},
        ])
        self.assertAlmostEqual(baseline.monthly_cost, 300.0)
        self.assertEqual([n for n, _, _ in results], ["a", "b"])


# ------------------------------------------------------- strict dates --

class TestLoaderDates(TempFiles):
    def pricing(self, as_of: str, verified: str | None = None) -> str:
        extra = f', verified: "{verified}"' if verified is not None else ""
        return self.write("p.yaml", f'as_of: "{as_of}"\nmodels:\n  m: {{ provider: t, input: 1, output: 2{extra} }}\n')

    def test_compact_as_of_rejected(self):
        with self.assertRaisesRegex(ValueError, "as_of"):
            PricingCatalog.load(self.pricing("20261128"))

    def test_impossible_as_of_rejected(self):
        with self.assertRaisesRegex(ValueError, "as_of"):
            PricingCatalog.load(self.pricing("2026-02-30"))

    def test_compact_verified_rejected(self):
        with self.assertRaisesRegex(ValueError, "verified"):
            PricingCatalog.load(self.pricing("2026-11-28", "20261128"))

    def test_impossible_verified_rejected(self):
        with self.assertRaisesRegex(ValueError, "verified"):
            PricingCatalog.load(self.pricing("2026-11-28", "2026-02-30"))

    def test_good_dates_and_yaml_date_objects_load(self):
        PricingCatalog.load(self.pricing("2026-11-28", "2026-02-28"))
        cat = PricingCatalog.load(self.write("d.yaml", "as_of: 2026-11-28\nmodels:\n  m: { provider: t, input: 1, output: 2, verified: 2026-11-01 }\n"))
        self.assertEqual((cat.as_of, cat.get("m").verified), ("2026-11-28", "2026-11-01"))

    def test_cli_reports_bad_date_in_one_line(self):
        self.assertCleanFailure(["-p", self.pricing("20261128"), "models"], "as_of")


# ------------------------------------------- non-finite computed costs --

# Every input is a finite float, but the monthly cost overflows to inf.
W_OVERFLOW = Workload(requests_per_day=1e200, avg_input_tokens=1e200, avg_output_tokens=1, days=1)
# frontier's per-request cost overflows; a 0 share then gives inf * 0 = nan.
W_NAN = Workload(requests_per_day=1, avg_input_tokens=1e308, avg_output_tokens=1, days=1)

OVERFLOW_WORKLOAD = """\
workload:
  requests_per_day: 1.0e+200
  avg_input_tokens: 1.0e+200
  avg_output_tokens: 1
  days: 1
"""


class TestNonFiniteCostsLibrary(unittest.TestCase):
    def test_single(self):
        with self.assertRaisesRegex(ValueError, "single:frontier"):
            simulate_single(catalog(), W_OVERFLOW, "frontier")

    def test_mix(self):
        with self.assertRaisesRegex(ValueError, "'mix'"):
            simulate_mix(catalog(), W_OVERFLOW, {"cheap": 0.5, "frontier": 0.5})

    def test_mix_nan_from_zero_share(self):
        with self.assertRaisesRegex(ValueError, "'mix'"):
            simulate_mix(catalog(), W_NAN, {"cheap": 1.0, "frontier": 0.0})

    def test_cascade(self):
        with self.assertRaisesRegex(ValueError, "'cascade'"):
            simulate_cascade(catalog(), W_OVERFLOW, [
                {"model": "cheap", "resolve_rate": 0.5}, {"model": "frontier"},
            ])

    def test_label_names_the_scenario(self):
        with self.assertRaisesRegex(ValueError, "'my plan'"):
            simulate_single(catalog(), W_OVERFLOW, "frontier", label="my plan")
        self.assertEqual(simulate_single(catalog(), W, "frontier", label="my plan").label, "my plan")

    def test_run_scenarios_names_the_scenario(self):
        with self.assertRaisesRegex(ValueError, "'huge one'"):
            run_scenarios(catalog(), W_OVERFLOW, [{"name": "huge one", "type": "single", "model": "frontier"}])

    def test_finite_results_unchanged(self):
        # Default labels and values for ordinary input stay as in 0.1.1.
        self.assertEqual(simulate_single(catalog(), W, "frontier").label, "single:frontier")
        self.assertEqual(simulate_mix(catalog(), W, {"cheap": 1.0}).label, "mix")
        self.assertEqual(simulate_cascade(catalog(), W, [{"model": "cheap"}]).label, "cascade")


class TestNonFiniteCostsCli(TempFiles):
    def test_overflow_is_one_error_line(self):
        pricing = self.write("pricing.yaml", PRICING)
        wl = self.write("w.yaml", OVERFLOW_WORKLOAD
                        + "scenarios:\n  - { name: too big, type: single, model: frontier }\n")
        self.assertCleanFailure(["-p", pricing, "simulate", wl], "'too big'")

    def test_nan_is_one_error_line(self):
        pricing = self.write("pricing.yaml", PRICING)
        wl = self.write("w.yaml", WORKLOAD.replace("avg_input_tokens: 1000", "avg_input_tokens: 1.0e+308")
                        + "scenarios:\n  - { name: zero share, type: mix, mix: { cheap: 1.0, frontier: 0.0 } }\n")
        self.assertCleanFailure(["-p", pricing, "simulate", wl], "'zero share'")


# ----------------------------- final tier: non-numbers still rejected --

class TestFinalTierNonNumberRejected(TempFiles):
    """0.1.1 ignored these on the final tier; 0.1.2 rejects them."""

    def test_library(self):
        for bad in (None, True, "abc"):
            with self.subTest(value=bad), self.assertRaisesRegex(ValueError, "resolve_rate"):
                simulate_cascade(catalog(), W, [
                    {"model": "cheap", "resolve_rate": 0.5}, {"model": "frontier", "resolve_rate": bad},
                ])

    def test_cli(self):
        pricing = self.write("pricing.yaml", PRICING)
        for bad in ("null", "true", "abc"):
            with self.subTest(value=bad):
                wl = self.write("w.yaml", WORKLOAD + f"""\
scenarios:
  - type: cascade
    tiers:
      - {{ model: cheap, resolve_rate: 0.5 }}
      - {{ model: frontier, resolve_rate: {bad} }}
""")
                self.assertCleanFailure(["-p", pricing, "simulate", wl], "resolve_rate")


# --------------------------------------- present-but-null dates rejected --

class TestNullDates(TempFiles):
    """An absent as_of / verified is allowed (legacy custom files); a key
    that is present must hold a real YYYY-MM-DD, so null is rejected."""

    def test_as_of_null_rejected(self):
        path = self.write("p.yaml", "as_of: null\nmodels:\n  m: { provider: t, input: 1, output: 2 }\n")
        with self.assertRaisesRegex(ValueError, "as_of"):
            PricingCatalog.load(path)

    def test_as_of_empty_value_rejected(self):
        # `as_of:` with nothing after it is YAML null too.
        path = self.write("p.yaml", "as_of:\nmodels:\n  m: { provider: t, input: 1, output: 2 }\n")
        with self.assertRaisesRegex(ValueError, "as_of"):
            PricingCatalog.load(path)

    def test_verified_null_rejected(self):
        path = self.write("p.yaml", 'as_of: "2026-11-28"\nmodels:\n  m: { provider: t, input: 1, output: 2, verified: null }\n')
        with self.assertRaisesRegex(ValueError, "'m'.*verified"):
            PricingCatalog.load(path)

    def test_absent_keys_still_load(self):
        cat = PricingCatalog.load(self.write("p.yaml", "models:\n  m: { provider: t, input: 1, output: 2 }\n"))
        self.assertEqual(cat.as_of, "unknown")
        self.assertIsNone(cat.get("m").verified)

    def test_cli_as_of_null_is_one_line(self):
        path = self.write("p.yaml", "as_of: null\nmodels:\n  m: { provider: t, input: 1, output: 2 }\n")
        self.assertCleanFailure(["-p", path, "models"], "as_of")

    def test_cli_verified_null_is_one_line(self):
        path = self.write("p.yaml", 'as_of: "2026-11-28"\nmodels:\n  m: { provider: t, input: 1, output: 2, verified: null }\n')
        self.assertCleanFailure(["-p", path, "models"], "verified")


if __name__ == "__main__":
    unittest.main()
