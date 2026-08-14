"""Runs with stdlib unittest (python -m unittest discover tests) and pytest alike."""
import unittest

from mizanbench.pricing import ModelPrice, PricingCatalog
from mizanbench.simulator import Workload, simulate_cascade, simulate_mix, simulate_single


def catalog() -> PricingCatalog:
    return PricingCatalog({
        "cheap":    ModelPrice("cheap", "t", input_per_1m=0.10, output_per_1m=0.40),
        "mid":      ModelPrice("mid", "t", input_per_1m=1.00, output_per_1m=4.00),
        "frontier": ModelPrice("frontier", "t", input_per_1m=10.00, output_per_1m=40.00),
    }, as_of="test")


# 1000 req/day * 10 days = 10_000 requests; 1000 in + 500 out tokens each.
W = Workload(requests_per_day=1000, avg_input_tokens=1000, avg_output_tokens=500, days=10)


class TestSingle(unittest.TestCase):
    def test_single_cost(self):
        # per request: (1000*10 + 500*40)/1e6 = 0.03 USD; 10_000 req => 300 USD
        res = simulate_single(catalog(), W, "frontier")
        self.assertAlmostEqual(res.per_request_cost, 0.03)
        self.assertAlmostEqual(res.monthly_cost, 300.0)

    def test_unknown_model(self):
        with self.assertRaises(KeyError):
            simulate_single(catalog(), W, "nope")


class TestMix(unittest.TestCase):
    def test_mix_weights(self):
        res = simulate_mix(catalog(), W, {"cheap": 0.5, "frontier": 0.5})
        # cheap per-req: (1000*0.1+500*0.4)/1e6 = 0.0003; frontier 0.03
        expected = 5000 * 0.0003 + 5000 * 0.03
        self.assertAlmostEqual(res.monthly_cost, expected)

    def test_mix_must_sum_to_one(self):
        with self.assertRaises(ValueError):
            simulate_mix(catalog(), W, {"cheap": 0.5, "frontier": 0.4})


class TestCascade(unittest.TestCase):
    def test_cascade_honest_accounting(self):
        res = simulate_cascade(catalog(), W, [
            {"model": "cheap", "resolve_rate": 0.8},
            {"model": "frontier"},
        ])
        # all 10k pay cheap (0.0003) = 3.0 ; 2k escalate and pay frontier (0.03) = 60.0
        self.assertAlmostEqual(res.monthly_cost, 63.0)
        self.assertAlmostEqual(res.tiers[0].requests, 10_000)
        self.assertAlmostEqual(res.tiers[1].requests, 2_000)
        self.assertAlmostEqual(res.tiers[1].resolved, 2_000)  # final tier resolves all

    def test_cascade_beats_frontier_baseline(self):
        base = simulate_single(catalog(), W, "frontier")
        cas = simulate_cascade(catalog(), W, [
            {"model": "cheap", "resolve_rate": 0.8},
            {"model": "frontier"},
        ])
        saved, frac = cas.savings_vs(base)
        self.assertGreater(saved, 0)
        self.assertGreater(frac, 0.5)

    def test_bad_resolve_rate(self):
        with self.assertRaises(ValueError):
            simulate_cascade(catalog(), W, [{"model": "cheap", "resolve_rate": 1.5}, {"model": "mid"}])


class TestBundledCatalog(unittest.TestCase):
    def test_default_catalog_loads(self):
        cat = PricingCatalog.load()
        self.assertGreater(len(cat.models), 10)
        self.assertIn("claude-sonnet-5", cat.models)


if __name__ == "__main__":
    unittest.main()
