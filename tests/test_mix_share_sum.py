"""Mix shares are added one after another, left to right, so every supported
Python gives the same answer to "do these shares sum to 1?".

0.1.2 used the built-in sum(). From Python 3.12 that adds floats with a
compensated algorithm, while 3.10 and 3.11 add them plainly, and the two
totals can differ in the last bit. For shares that sit exactly on the edge
of the 1e-6 tolerance that one bit decided whether the mix was accepted, so
the same workload file ran on one Python and was refused on another.

Each mix below sits on that edge, and the two ways of adding disagree about
it. The expected answer is the plain left-to-right one.
"""
import unittest

from mizanbench.pricing import ModelPrice, PricingCatalog
from mizanbench.simulator import Workload, simulate_mix

W = Workload(requests_per_day=1000, avg_input_tokens=1000, avg_output_tokens=500, days=10)

# Plain addition puts these inside the tolerance; a compensated sum does not.
ACCEPTED = [
    [0.182, 0.395, 0.423001],               # 1.000001 plainly, 1.0000010000000001 compensated
    [0.388, 0.45, 0.16199899999999998],     # 0.9999990000000001 plainly, 0.999999 compensated
]
# Plain addition puts these outside the tolerance; a compensated sum does not.
REJECTED = [
    [0.249, 0.143, 0.608001],               # 1.0000010000000001 plainly, 1.000001 compensated
    [0.731, 0.089, 0.17999900000000005],    # 0.999999 plainly, 0.9999990000000001 compensated
]


def catalog() -> PricingCatalog:
    return PricingCatalog({
        name: ModelPrice(name, "t", input_per_1m=price, output_per_1m=price * 4)
        for name, price in (("a", 0.10), ("b", 1.00), ("c", 10.00))
    }, as_of="test")


def plain_total(shares: list[float]) -> float:
    total = 0.0
    for share in shares:
        total += share
    return total


class TestMixSharesAreAddedPlainly(unittest.TestCase):
    def test_the_cases_are_on_the_edge(self):
        # Guards the fixtures themselves: plain addition must put each on the stated side.
        for shares in ACCEPTED:
            self.assertLessEqual(abs(plain_total(shares) - 1.0), 1e-6, shares)
        for shares in REJECTED:
            self.assertGreater(abs(plain_total(shares) - 1.0), 1e-6, shares)

    def test_accepted_on_every_python(self):
        for shares in ACCEPTED:
            with self.subTest(shares=shares):
                result = simulate_mix(catalog(), W, dict(zip("abc", shares)))
                self.assertEqual(len(result.tiers), 3)

    def test_rejected_on_every_python(self):
        for shares in REJECTED:
            with self.subTest(shares=shares), self.assertRaisesRegex(ValueError, "sum to 1.0"):
                simulate_mix(catalog(), W, dict(zip("abc", shares)))

    def test_shares_are_added_in_the_order_written(self):
        # The same three shares, written in another order, add up differently in
        # the last bit. The answer follows the order in the file.
        shares = REJECTED[0]                                # 0.249 + 0.143 + 0.608001
        reordered = [shares[0], shares[2], shares[1]]       # 0.249 + 0.608001 + 0.143
        self.assertLessEqual(abs(plain_total(reordered) - 1.0), 1e-6)
        simulate_mix(catalog(), W, dict(zip("abc", reordered)))
        with self.assertRaisesRegex(ValueError, "sum to 1.0"):
            simulate_mix(catalog(), W, dict(zip("abc", shares)))

    def test_ordinary_mixes_are_unaffected(self):
        for shares in ([0.7, 0.3], [0.5, 0.25, 0.25], [1.0], [0.1] * 10, [0, 1], [1 / 3, 1 / 3, 1 / 3]):
            with self.subTest(shares=shares):
                simulate_mix(catalog10(), W, {f"m{i}": share for i, share in enumerate(shares)})
        for shares in ([0.6, 0.3], [0.6, 0.5], [0.5, 0.500002]):
            with self.subTest(shares=shares), self.assertRaisesRegex(ValueError, "sum to 1.0"):
                simulate_mix(catalog10(), W, {f"m{i}": share for i, share in enumerate(shares)})


def catalog10() -> PricingCatalog:
    return PricingCatalog({
        f"m{i}": ModelPrice(f"m{i}", "t", input_per_1m=1.0 + i, output_per_1m=4.0 + i) for i in range(10)
    }, as_of="test")


if __name__ == "__main__":
    unittest.main()
