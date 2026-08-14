"""Model pricing catalog: load, validate, and query per-token prices."""
from __future__ import annotations

from dataclasses import dataclass
from importlib import resources
from pathlib import Path

import yaml


@dataclass(frozen=True)
class ModelPrice:
    name: str
    provider: str
    input_per_1m: float   # USD per 1M input tokens
    output_per_1m: float  # USD per 1M output tokens
    tier: str = "unknown"

    def cost(self, input_tokens: float, output_tokens: float) -> float:
        """Cost in USD for the given token counts."""
        return (input_tokens * self.input_per_1m + output_tokens * self.output_per_1m) / 1_000_000


class PricingCatalog:
    def __init__(self, models: dict[str, ModelPrice], as_of: str = "unknown"):
        self.models = models
        self.as_of = as_of

    @classmethod
    def load(cls, path: str | Path | None = None) -> "PricingCatalog":
        """Load pricing from a YAML file, or the bundled default catalog."""
        if path is None:
            raw = resources.files("mizanbench").joinpath("data/pricing.yaml").read_text()
        else:
            raw = Path(path).read_text()
        doc = yaml.safe_load(raw)
        models = {}
        for name, spec in doc["models"].items():
            models[name] = ModelPrice(
                name=name,
                provider=spec.get("provider", "unknown"),
                input_per_1m=float(spec["input"]),
                output_per_1m=float(spec["output"]),
                tier=spec.get("tier", "unknown"),
            )
        return cls(models, as_of=str(doc.get("as_of", "unknown")))

    def get(self, name: str) -> ModelPrice:
        try:
            return self.models[name]
        except KeyError:
            known = ", ".join(sorted(self.models))
            raise KeyError(f"Unknown model '{name}'. Known models: {known}") from None
