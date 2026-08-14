#!/usr/bin/env python3
"""Sanity-check a MizanBench pricing catalog YAML file.

Checks structure only (every model has a provider, positive input/output
prices, and a parseable as_of date) — it cannot and does not verify that a
price is actually correct. See CONTRIBUTING.md for that requirement.

Usage: python scripts/validate_pricing.py [path/to/pricing.yaml]
Exits 0 with no output on success, prints each problem and exits 1 otherwise.
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import yaml

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "src" / "mizanbench" / "data" / "pricing.yaml"


def validate(doc: dict) -> list[str]:
    """Return a list of human-readable problems; empty means the catalog is valid."""
    errors: list[str] = []

    as_of = doc.get("as_of")
    if as_of is None:
        errors.append("missing top-level 'as_of' date")
    else:
        try:
            date.fromisoformat(str(as_of))
        except ValueError:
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
            try:
                value = float(spec[field])
            except (TypeError, ValueError):
                errors.append(f"{name}: '{field}' is not a number ({spec[field]!r})")
                continue
            if not value > 0:
                errors.append(f"{name}: '{field}' must be positive, got {value}")

    return errors


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else DEFAULT_PATH
    doc = yaml.safe_load(path.read_text())

    errors = validate(doc)
    if errors:
        print(f"Pricing catalog validation failed for {path}:")
        for err in errors:
            print(f"  - {err}")
        return 1

    print(f"OK: {path} ({len(doc['models'])} models, as_of {doc['as_of']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
