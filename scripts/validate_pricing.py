#!/usr/bin/env python3
"""Sanity-check a MizanBench pricing catalog YAML file.

Checks structure only (every model has a provider, positive finite
input/output prices, and a parseable as_of date) — it cannot and does not
verify that a price is actually correct. See CONTRIBUTING.md for that
requirement.

The bundled catalogue must also carry per-entry provenance: `source` (the
https URL the price was read from) and `verified` (the YYYY-MM-DD it was last
checked there, not later than `as_of`). Those keys are optional in any other
file, so users' own pricing files still pass.

Usage: python scripts/validate_pricing.py [path/to/pricing.yaml]
Prints one OK line and exits 0 on success; prints each problem and exits 1
otherwise.
"""
from __future__ import annotations

import math
import re
import sys
from datetime import date
from pathlib import Path

import yaml

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "src" / "mizanbench" / "data" / "pricing.yaml"


_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
# A price written as text: ASCII digits, one optional sign, one decimal point
# and an exponent. float() alone would also take digits of other scripts
# (which ones depends on the Python version), underscores and spaces. Kept in
# step with mizanbench._numbers.finite_float.
_NUMBER_TEXT = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def _as_date(value) -> date | None:
    """A real date written exactly YYYY-MM-DD (or a YAML date object), else None.

    Python 3.11+ date.fromisoformat also takes forms such as 20261128, so the
    shape is checked first. Kept in step with mizanbench._numbers.iso_date;
    this script deliberately does not import the package.
    """
    if type(value) is date:
        return value
    if isinstance(value, str) and _ISO_DATE.fullmatch(value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return None


def validate(doc: dict, require_provenance: bool = False) -> list[str]:
    """Return a list of human-readable problems; empty means the catalog is valid.

    With require_provenance=True every entry must also have `source` and
    `verified` (see the module docstring).
    """
    errors: list[str] = []

    as_of = doc.get("as_of")
    as_of_date = None
    if as_of is None:
        errors.append("missing top-level 'as_of' date")
    else:
        as_of_date = _as_date(as_of)
        if as_of_date is None:
            errors.append(f"'as_of' value {as_of!r} is not a valid YYYY-MM-DD date")

    models = doc.get("models")
    if not models:
        errors.append("no 'models' entries found")
        return errors

    for name, spec in models.items():
        if not isinstance(spec, dict):
            errors.append(f"{name}: entry is not a mapping")
            continue

        provider = spec.get("provider")
        if not provider or not isinstance(provider, str):
            errors.append(f"{name}: missing or empty 'provider'")

        for field in ("input", "output"):
            if field not in spec:
                errors.append(f"{name}: missing '{field}' price")
                continue
            if isinstance(spec[field], bool) or (
                    isinstance(spec[field], str) and not _NUMBER_TEXT.fullmatch(spec[field])):
                errors.append(f"{name}: '{field}' is not a number ({spec[field]!r})")
                continue
            try:
                value = float(spec[field])
            except OverflowError:
                errors.append(f"{name}: '{field}' is too large; it must be a finite number")
                continue
            except (TypeError, ValueError):
                errors.append(f"{name}: '{field}' is not a number ({spec[field]!r})")
                continue
            if not (math.isfinite(value) and value > 0):
                errors.append(f"{name}: '{field}' must be positive and finite, got {value}")

        if require_provenance:
            source = spec.get("source")
            if not isinstance(source, str) or not source.startswith("https://"):
                errors.append(f"{name}: 'source' must be the https URL the price was read from, got {source!r}")
            if "verified" not in spec:
                errors.append(f"{name}: missing 'verified' date")

        # A `verified` date, when present, must be well formed in any file.
        if "verified" in spec:
            verified = _as_date(spec["verified"])
            if verified is None:
                errors.append(f"{name}: 'verified' value {spec['verified']!r} is not a valid YYYY-MM-DD date")
            elif as_of_date is not None and verified > as_of_date:
                errors.append(f"{name}: 'verified' {verified} is later than as_of {as_of_date}")

    return errors


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else DEFAULT_PATH
    doc = yaml.safe_load(path.read_text())

    bundled = path.resolve() == Path(DEFAULT_PATH).resolve()
    errors = validate(doc, require_provenance=bundled)
    if errors:
        print(f"Pricing catalog validation failed for {path}:")
        for err in errors:
            print(f"  - {err}")
        return 1

    print(f"OK: {path} ({len(doc['models'])} models, as_of {doc['as_of']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
