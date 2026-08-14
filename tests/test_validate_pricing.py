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


if __name__ == "__main__":
    unittest.main()
