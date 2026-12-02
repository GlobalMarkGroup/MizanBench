"""Tests for scripts/validate_pricing.py.

Adds the repo's scripts/ dir to sys.path directly since it isn't a package
under src/mizanbench — run with PYTHONPATH=src python -m unittest discover -s tests,
same as the rest of the suite.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from validate_pricing import validate  # noqa: E402


def good_doc() -> dict:
    return {
        "as_of": "2026-07-27",
        "models": {
            "cheap": {"provider": "acme", "input": 0.10, "output": 0.40},
            "frontier": {"provider": "acme", "input": 5.00, "output": 30.00},
        },
    }


class TestValidatePricing(unittest.TestCase):
    def test_good_doc_has_no_errors(self):
        self.assertEqual(validate(good_doc()), [])

    def test_bundled_catalog_is_valid(self):
        import yaml
        path = Path(__file__).resolve().parent.parent / "src/mizanbench/data/pricing.yaml"
        doc = yaml.safe_load(path.read_text())
        self.assertEqual(validate(doc), [])

    def test_missing_as_of(self):
        doc = good_doc()
        del doc["as_of"]
        errors = validate(doc)
        self.assertTrue(any("as_of" in e for e in errors))

    def test_bad_as_of_format(self):
        doc = good_doc()
        doc["as_of"] = "July 27 2026"
        errors = validate(doc)
        self.assertTrue(any("as_of" in e for e in errors))

    def test_missing_provider(self):
        doc = good_doc()
        del doc["models"]["cheap"]["provider"]
        errors = validate(doc)
        self.assertTrue(any("cheap" in e and "provider" in e for e in errors))

    def test_non_positive_price(self):
        doc = good_doc()
        doc["models"]["cheap"]["input"] = 0
        errors = validate(doc)
        self.assertTrue(any("cheap" in e and "input" in e for e in errors))

    def test_negative_price(self):
        doc = good_doc()
        doc["models"]["cheap"]["output"] = -1.0
        errors = validate(doc)
        self.assertTrue(any("cheap" in e and "output" in e for e in errors))

    def test_non_numeric_price(self):
        doc = good_doc()
        doc["models"]["cheap"]["input"] = "free"
        errors = validate(doc)
        self.assertTrue(any("cheap" in e and "input" in e for e in errors))

    def test_no_models(self):
        errors = validate({"as_of": "2026-07-27", "models": {}})
        self.assertTrue(any("models" in e for e in errors))

    def test_non_finite_price(self):
        for bad in (float("inf"), float("nan")):
            with self.subTest(value=bad):
                doc = good_doc()
                doc["models"]["cheap"]["input"] = bad
                errors = validate(doc)
                self.assertTrue(any("cheap" in e and "input" in e for e in errors), errors)


def provenanced_doc() -> dict:
    doc = good_doc()
    for spec in doc["models"].values():
        spec["source"] = "https://example.com/pricing"
        spec["verified"] = "2026-07-27"
    return doc


class TestProvenance(unittest.TestCase):
    """`source` and `verified` are optional for users' own files and required
    in the bundled catalogue."""

    def test_optional_by_default(self):
        self.assertEqual(validate(good_doc()), [])

    def test_complete_provenance_passes(self):
        self.assertEqual(validate(provenanced_doc(), require_provenance=True), [])

    def test_missing_source(self):
        doc = provenanced_doc()
        del doc["models"]["cheap"]["source"]
        errors = validate(doc, require_provenance=True)
        self.assertTrue(any("cheap" in e and "source" in e for e in errors), errors)

    def test_source_must_be_a_url(self):
        doc = provenanced_doc()
        doc["models"]["cheap"]["source"] = "the provider's page"
        errors = validate(doc, require_provenance=True)
        self.assertTrue(any("cheap" in e and "source" in e for e in errors), errors)

    def test_missing_verified(self):
        doc = provenanced_doc()
        del doc["models"]["cheap"]["verified"]
        errors = validate(doc, require_provenance=True)
        self.assertTrue(any("cheap" in e and "verified" in e for e in errors), errors)

    def test_bad_verified_date(self):
        doc = provenanced_doc()
        doc["models"]["cheap"]["verified"] = "last week"
        errors = validate(doc, require_provenance=True)
        self.assertTrue(any("cheap" in e and "verified" in e for e in errors), errors)

    def test_verified_after_as_of(self):
        doc = provenanced_doc()
        doc["models"]["cheap"]["verified"] = "2026-08-01"
        errors = validate(doc, require_provenance=True)
        self.assertTrue(any("cheap" in e and "verified" in e for e in errors), errors)

    def test_yaml_date_object_accepted(self):
        import datetime
        doc = provenanced_doc()
        doc["models"]["cheap"]["verified"] = datetime.date(2026, 7, 1)
        self.assertEqual(validate(doc, require_provenance=True), [])

    def test_bundled_catalog_has_provenance(self):
        import yaml
        path = Path(__file__).resolve().parent.parent / "src/mizanbench/data/pricing.yaml"
        doc = yaml.safe_load(path.read_text())
        self.assertEqual(validate(doc, require_provenance=True), [])

    def test_main_requires_provenance_for_bundled_catalog_only(self):
        import contextlib
        import io
        import tempfile
        import yaml
        import validate_pricing
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "custom.yaml"
            path.write_text(yaml.safe_dump(good_doc()))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(validate_pricing.main(["validate_pricing.py", str(path)]), 0)
                original = validate_pricing.DEFAULT_PATH
                validate_pricing.DEFAULT_PATH = path
                try:
                    self.assertEqual(validate_pricing.main(["validate_pricing.py"]), 1)
                finally:
                    validate_pricing.DEFAULT_PATH = original


class TestStrictDatesAndHugeNumbers(unittest.TestCase):
    """Only YYYY-MM-DD dates that exist, and a clean error (not an
    OverflowError) for an integer too large for a float."""

    def test_compact_as_of_rejected(self):
        doc = good_doc()
        doc["as_of"] = "20261128"  # Python 3.11+ fromisoformat accepts this
        self.assertTrue(any("as_of" in e for e in validate(doc)))

    def test_impossible_as_of_rejected(self):
        doc = good_doc()
        doc["as_of"] = "2026-02-30"
        self.assertTrue(any("as_of" in e for e in validate(doc)))

    def test_compact_verified_rejected(self):
        doc = provenanced_doc()
        doc["models"]["cheap"]["verified"] = "20260727"
        errors = validate(doc, require_provenance=True)
        self.assertTrue(any("cheap" in e and "verified" in e for e in errors), errors)

    def test_impossible_verified_rejected(self):
        doc = provenanced_doc()
        doc["models"]["cheap"]["verified"] = "2026-02-30"
        errors = validate(doc, require_provenance=True)
        self.assertTrue(any("cheap" in e and "verified" in e for e in errors), errors)

    def test_datetime_verified_rejected(self):
        import datetime
        doc = provenanced_doc()
        doc["models"]["cheap"]["verified"] = datetime.datetime(2026, 7, 1, 10, 0)
        errors = validate(doc, require_provenance=True)
        self.assertTrue(any("cheap" in e and "verified" in e for e in errors), errors)

    def test_oversized_price_reported_not_raised(self):
        doc = good_doc()
        doc["models"]["cheap"]["input"] = 10 ** 309
        errors = validate(doc)
        self.assertTrue(any("cheap" in e and "input" in e for e in errors), errors)


class TestPriceText(unittest.TestCase):
    """A price written as text follows the loader's rule: ASCII digits, one
    optional sign, one decimal point and an exponent. Kept in step with
    mizanbench._numbers.finite_float."""

    def errors_for(self, price) -> list[str]:
        doc = good_doc()
        doc["models"]["cheap"]["input"] = price
        return validate(doc)

    def test_ascii_text_price_is_accepted(self):
        for price in ("1.5", "2", "2.5e-1"):
            with self.subTest(price=price):
                self.assertEqual(self.errors_for(price), [])

    def test_other_scripts_underscores_and_spaces_are_rejected(self):
        for price in ("\u0661.\u0665", "\uff11\uff12", "\U00011f51", "\U0001e5f1", "1_0", " 1.5 ", "inf", "nan"):
            with self.subTest(price=price):
                errors = self.errors_for(price)
                self.assertEqual(len(errors), 1, errors)
                self.assertIn("not a number", errors[0])


if __name__ == "__main__":
    unittest.main()
