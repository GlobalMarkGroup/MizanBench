"""A number written as text (a quoted YAML value, say) may contain only ASCII
digits, one optional sign, one decimal point and an exponent.

0.1.2 handed such text to Python's float(), which also takes digits from
other scripts, underscores between digits and surrounding whitespace. Which
scripts count as digits depends on the Unicode tables built into the
interpreter: Kawi digits were added in Python 3.12 and Ol Onal digits in
3.13. So the same workload file was accepted by one Python and refused by
another. Now the rule is spelled out, and it is the same everywhere.

YAML numbers that are not text (20000, 1_000, 3.0e+1) are untouched: YAML
reads those itself, with ASCII digits only.
"""
import math
import unittest

from mizanbench._numbers import finite_float
from mizanbench.pricing import PricingCatalog
from mizanbench.simulator import simulate_cascade

from test_validation import PRICING, SCENARIOS, W, TempFiles, catalog

ACCEPTED = {
    "20000": 20000.0, "1200.5": 1200.5, "+5": 5.0, "-5": -5.0, "5.": 5.0, ".5": 0.5, "0": 0.0, "00012": 12.0,
    "1e5": 100000.0, "1E+5": 100000.0, "3e-2": 0.03, "2.5E-1": 0.25, "0.1": 0.1,
    "4.9e-324": 5e-324, "1.7976931348623157e308": 1.7976931348623157e308,
}

# The digits 1 and 2 (or thereabouts) in other scripts, and look-alike signs and points.
OTHER_SCRIPTS = {
    "Arabic-Indic digits": "١٢٣",
    "Extended Arabic-Indic (Persian) digits": "۴۲",
    "Devanagari digits": "१२",
    "full-width digits": "１２.５",
    "Kawi digits (digits to Python 3.12 and later)": "\U00011f51\U00011f52",
    "Ol Onal digits (digits to Python 3.13 and later)": "\U0001e5f1\U0001e5f2",
    "ASCII and Arabic-Indic digits mixed": "1٢",
    "a full-width digit before an ASCII point": "１.5",
    "a full-width plus sign": "＋5",
    "the minus sign U+2212": "−5",
    "the Arabic decimal separator": "1٫5",
    "a full-width exponent letter": "1ｅ5",
}

OTHER_TEXT = [
    "1_000", "1_0.5", "1e1_0",                                   # underscores
    " 12", "12 ", " 12 ", "\t12\n", " 12", "12　",      # surrounding whitespace
    "", " ", "abc", "1,000", "1 000", "1.2.3", "0x10", "0b1", "1d5", "--1", "+-1", "1e", "1e+", "e5", ".",
    "$5", "5%",
    "inf", "-inf", "Infinity", "nan", "NaN", "+nan",             # words float() takes for numbers
]


class TestNumberTextLibrary(unittest.TestCase):
    def test_ascii_numbers_are_accepted(self):
        for text, value in ACCEPTED.items():
            with self.subTest(text=text):
                self.assertEqual(finite_float("x", text), value)

    def test_minus_zero_keeps_its_sign(self):
        self.assertEqual(math.copysign(1.0, finite_float("x", "-0")), -1.0)

    def test_digits_from_other_scripts_are_rejected(self):
        for what, text in OTHER_SCRIPTS.items():
            with self.subTest(what=what), self.assertRaisesRegex(ValueError, "x must be a number"):
                finite_float("x", text)

    def test_other_text_is_rejected(self):
        for text in OTHER_TEXT:
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "x must be a number"):
                finite_float("x", text)

    def test_text_too_large_for_a_float_is_still_not_finite(self):
        for text in ("1e999", "-1e999"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "finite"):
                finite_float("x", text)

    def test_bytes_follow_the_same_rule(self):
        for value in (b"1_000", b" 12 ", bytearray(b"1_0")):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "x must be a number"):
                finite_float("x", value)

    def test_real_numbers_are_untouched(self):
        self.assertEqual(finite_float("x", 20000), 20000.0)
        self.assertEqual(finite_float("x", 0.65), 0.65)
        with self.assertRaisesRegex(ValueError, "x must be a number"):
            finite_float("x", True)

    def test_resolve_rate_as_text(self):
        result = simulate_cascade(catalog(), W, [{"model": "cheap", "resolve_rate": "0.5"}, {"model": "frontier"}])
        self.assertEqual(result.tiers[0].resolved, result.tiers[0].requests * 0.5)
        for rate in ("٠.٥", "0.5_0", " 0.5"):
            with self.subTest(rate=rate), self.assertRaisesRegex(ValueError, "resolve_rate"):
                simulate_cascade(catalog(), W, [{"model": "cheap", "resolve_rate": rate}, {"model": "frontier"}])
            with self.subTest(final_rate=rate), self.assertRaisesRegex(ValueError, "resolve_rate"):
                simulate_cascade(catalog(), W, [{"model": "cheap", "resolve_rate": 0.5},
                                                {"model": "frontier", "resolve_rate": rate}])


class TestNumberTextFiles(TempFiles):
    def workload(self, requests_per_day: str) -> str:
        return self.write("w.yaml", f"""\
workload:
  requests_per_day: {requests_per_day}
  avg_input_tokens: 1000
  avg_output_tokens: 500
  days: 10
""" + SCENARIOS)

    def test_quoted_number_in_another_script_is_one_error_line(self):
        pricing = self.write("pricing.yaml", PRICING)
        for what, text in OTHER_SCRIPTS.items():
            with self.subTest(what=what):
                self.assertCleanFailure(["-p", pricing, "simulate", self.workload(f'"{text}"')], "requests_per_day")

    def test_quoted_number_with_underscore_or_spaces_is_rejected(self):
        pricing = self.write("pricing.yaml", PRICING)
        for text in ("1_000", " 1000 "):
            with self.subTest(text=text):
                self.assertCleanFailure(["-p", pricing, "simulate", self.workload(f'"{text}"')], "requests_per_day")

    def test_yaml_numbers_and_plain_ascii_text_still_work(self):
        pricing = self.write("pricing.yaml", PRICING)
        # 1000 as YAML writes numbers (an underscore is YAML's own digit separator),
        # as quoted ASCII text, and as 1e3, which YAML 1.1 hands over as text.
        for written in ("1000", "1_000", "1000.0", "1.0e+3", '"1000"', '"1e3"', "1e3"):
            with self.subTest(written=written):
                code, out, err = self.run_cli(["-p", pricing, "simulate", self.workload(written)])
                self.assertEqual(code, 0, err)
                self.assertIn("workload: 1,000 req/day x 10 days", out)

    def test_price_as_text_in_a_pricing_file(self):
        good = self.write("good.yaml", 'models:\n  m: { provider: t, input: "1.5", output: 2 }\n')
        self.assertEqual(PricingCatalog.load(good).get("m").input_per_1m, 1.5)
        for text in ("١.٥", "1_0", " 1.5 "):
            bad = self.write("bad.yaml", f'models:\n  m: {{ provider: t, input: "{text}", output: 2 }}\n')
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "'m'"):
                PricingCatalog.load(bad)


if __name__ == "__main__":
    unittest.main()
