"""Model pricing catalog: load, validate, and query per-token prices."""
from __future__ import annotations

import math
from dataclasses import dataclass
from importlib import resources
from numbers import Real
from pathlib import Path

import yaml


def _positive_price(model: str, which: str, value: object) -> None:
    """Raise ValueError unless `value` is a positive, finite number."""
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"model '{model}': {which} price must be a number, got {value!r}")
    if not math.isfinite(value) or value <= 0:
        raise ValueError(
            f"model '{model}': {which} price must be a positive, finite number "
            f"(USD per 1M tokens), got {value!r}"
        )


@dataclass(frozen=True)
class ModelPrice:
    name: str
    provider: str
    input_per_1m: float   # USD per 1M input tokens
    output_per_1m: float  # USD per 1M output tokens
    tier: str = "unknown"
    source: str | None = None    # URL the price was read from
    verified: str | None = None  # YYYY-MM-DD the price was last checked there

    def __post_init__(self) -> None:
        _positive_price(self.name, "input", self.input_per_1m)
        _positive_price(self.name, "output", self.output_per_1m)

    def cost(self, input_tokens: float, output_tokens: float) -> float:
        """Cost in USD for the given token counts."""
        return (input_tokens * self.input_per_1m + output_tokens * self.output_per_1m) / 1_000_000


def _price_from_spec(model: str, spec: dict, field: str) -> float:
    if field not in spec:
        raise ValueError(f"model '{model}' is missing its '{field}' price")
    value = spec[field]
    if isinstance(value, bool):
        raise ValueError(f"model '{model}': {field} price must be a number, got {value!r}")
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError(f"model '{model}': {field} price must be a number, got {value!r}") from None


class PricingCatalog:
    def __init__(self, models: dict[str, ModelPrice], as_of: str = "unknown"):
        self.models = models
        self.as_of = as_of

    @classmethod
    def load(cls, path: str | Path | None = None) -> "PricingCatalog":
        """Load pricing from a YAML file, or the bundled default catalog.

        Raises ValueError for a malformed file or a price that is not a
        positive, finite number. The per-entry `source` and `verified` keys
        are optional, so pricing files written for 0.1.1 still load.
        """
        if path is None:
            raw = resources.files("mizanbench").joinpath("data/pricing.yaml").read_text()
        else:
            raw = Path(path).read_text()
        doc = yaml.safe_load(raw)
        if not isinstance(doc, dict) or not isinstance(doc.get("models"), dict) or not doc["models"]:
            raise ValueError("pricing file needs a non-empty 'models:' mapping")
        models = {}
        for name, spec in doc["models"].items():
            if not isinstance(spec, dict):
                raise ValueError(f"model '{name}': entry must be a mapping with input and output prices")
            verified = spec.get("verified")
            models[name] = ModelPrice(
                name=name,
                provider=spec.get("provider", "unknown"),
                input_per_1m=_price_from_spec(name, spec, "input"),
                output_per_1m=_price_from_spec(name, spec, "output"),
                tier=spec.get("tier", "unknown"),
                source=spec.get("source"),
                verified=None if verified is None else str(verified),
            )
        return cls(models, as_of=str(doc.get("as_of", "unknown")))

    def get(self, name: str) -> ModelPrice:
        try:
            return self.models[name]
        except KeyError:
            known = ", ".join(sorted(self.models))
            raise KeyError(f"Unknown model '{name}'. Known models: {known}") from None
