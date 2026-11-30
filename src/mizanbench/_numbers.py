"""Shared input checks: every bad number becomes a ValueError naming its field."""
from __future__ import annotations

import math
import re
from datetime import date
from numbers import Real

_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _show(value: object) -> str:
    text = repr(value)
    return text if len(text) <= 60 else text[:57] + "..."


def finite_float(name: str, value: object, *, allow_text: bool = True) -> float:
    """`value` as a finite float, or ValueError naming `name`.

    With allow_text=False only real numbers are accepted, not numeric strings.
    An integer too large for a float (a 310-digit YAML integer, say) is a
    ValueError here rather than an OverflowError.
    """
    if isinstance(value, bool) or (not allow_text and not isinstance(value, Real)):
        raise ValueError(f"{name} must be a number, got {_show(value)}")
    try:
        number = float(value)
    except OverflowError:
        raise ValueError(f"{name} is too large; it must be a finite number") from None
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number, got {_show(value)}") from None
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number, got {_show(value)}")
    return number


def iso_date(name: str, value: object) -> str:
    """`value` as a YYYY-MM-DD string, or ValueError naming `name`.

    Accepts a date object (what YAML makes of an unquoted 2026-11-28) or a
    string of exactly that shape naming a day that exists. Rejects forms that
    Python 3.11+ `date.fromisoformat` would also take, such as 20261128.
    """
    if type(value) is date:
        return value.isoformat()
    if isinstance(value, str) and _ISO_DATE.fullmatch(value):
        try:
            date.fromisoformat(value)
            return value
        except ValueError:
            pass
    raise ValueError(f"{name} must be a real date written YYYY-MM-DD, got {_show(value)}")
