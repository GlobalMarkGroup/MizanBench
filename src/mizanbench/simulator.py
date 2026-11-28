"""Cost simulation engines: single model, traffic mix, and cascade routing.

The cascade model is deliberately honest: a request that escalates past a
cheap tier still PAYS for the cheap tier's attempt (that's how real routers
bill), so cascade savings here are conservative, not marketing numbers.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from numbers import Real

from .pricing import PricingCatalog


def _finite_number(name: str, value: object) -> float:
    """`value` as a float, or ValueError naming `name` if it is not a finite number."""
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number, got {value!r}")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number, got {value!r}") from None
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    return number


@dataclass(frozen=True)
class Workload:
    """A monthly LLM workload described by averages."""
    requests_per_day: float
    avg_input_tokens: float
    avg_output_tokens: float
    days: float = 30.0

    def __post_init__(self) -> None:
        for name in ("requests_per_day", "avg_input_tokens", "avg_output_tokens", "days"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, Real):
                raise ValueError(f"{name} must be a number, got {value!r}")
            if not math.isfinite(value):
                raise ValueError(f"{name} must be a finite number, got {value!r}")
            if value < 0:
                raise ValueError(f"{name} must not be negative, got {value!r}")
        # Zero traffic or zero days leaves nothing to cost: every per-request
        # figure and every saving would be 0/0.
        for name in ("requests_per_day", "days"):
            if getattr(self, name) == 0:
                raise ValueError(f"{name} must be greater than 0, got {getattr(self, name)!r}")
        # One side may be 0 (to isolate input-only or output-only cost), not both.
        if self.avg_input_tokens == 0 and self.avg_output_tokens == 0:
            raise ValueError("avg_input_tokens and avg_output_tokens cannot both be 0")

    @property
    def monthly_requests(self) -> float:
        return self.requests_per_day * self.days


@dataclass(frozen=True)
class TierResult:
    model: str
    requests: float          # requests that REACHED this tier
    resolved: float          # requests resolved (terminated) at this tier
    cost: float              # USD paid to this tier (all requests that reached it)


@dataclass(frozen=True)
class SimResult:
    label: str
    monthly_cost: float
    per_request_cost: float
    tiers: list[TierResult] = field(default_factory=list)

    def savings_vs(self, baseline: "SimResult") -> tuple[float, float]:
        """(absolute USD saved per month, fraction saved) vs a baseline result."""
        saved = baseline.monthly_cost - self.monthly_cost
        frac = saved / baseline.monthly_cost if baseline.monthly_cost else 0.0
        return saved, frac


def simulate_single(catalog: PricingCatalog, workload: Workload, model: str) -> SimResult:
    """Everything goes to one model."""
    price = catalog.get(model)
    per_req = price.cost(workload.avg_input_tokens, workload.avg_output_tokens)
    monthly = per_req * workload.monthly_requests
    tiers = [TierResult(model, workload.monthly_requests, workload.monthly_requests, monthly)]
    return SimResult(label=f"single:{model}", monthly_cost=monthly, per_request_cost=per_req, tiers=tiers)


def simulate_mix(catalog: PricingCatalog, workload: Workload, mix: dict[str, float]) -> SimResult:
    """Traffic split across models. `mix` maps model -> share; each share is
    within [0, 1] and the shares sum to 1.0."""
    if not isinstance(mix, dict) or not mix:
        raise ValueError("mix needs at least one 'model: share' entry")
    for model, share in mix.items():
        if isinstance(share, bool) or not isinstance(share, Real):
            raise ValueError(f"mix share for '{model}' must be a number, got {share!r}")
        if not math.isfinite(share) or not 0.0 <= share <= 1.0:
            raise ValueError(f"mix share for '{model}' must be between 0 and 1, got {share!r}")
    total_share = sum(mix.values())
    if abs(total_share - 1.0) > 1e-6:
        raise ValueError(f"Mix shares must sum to 1.0 (got {total_share})")
    monthly = 0.0
    tiers = []
    for model, share in mix.items():
        price = catalog.get(model)
        reqs = workload.monthly_requests * share
        cost = price.cost(workload.avg_input_tokens, workload.avg_output_tokens) * reqs
        tiers.append(TierResult(model, reqs, reqs, cost))
        monthly += cost
    per_req = monthly / workload.monthly_requests if workload.monthly_requests else 0.0
    return SimResult(label="mix", monthly_cost=monthly, per_request_cost=per_req, tiers=tiers)


def simulate_cascade(
    catalog: PricingCatalog,
    workload: Workload,
    tiers: list[dict],
) -> SimResult:
    """Cascade routing: each tier is {model, resolve_rate}. Requests hit tier 1;
    a `resolve_rate` fraction terminates there, the rest escalate to the next
    tier (and still pay the current tier's cost). The final tier resolves all
    remaining traffic regardless of its stated rate; a stated rate there is
    optional, but if given it must still be a finite number within [0, 1].
    """
    if not tiers:
        raise ValueError("Cascade needs at least one tier")
    for i, tier in enumerate(tiers):
        if not isinstance(tier, dict) or "model" not in tier:
            raise ValueError(f"cascade tier {i + 1} must be a mapping with a 'model' key, got {tier!r}")
    remaining = workload.monthly_requests
    monthly = 0.0
    results = []
    for i, tier in enumerate(tiers):
        model = tier["model"]
        price = catalog.get(model)
        final = i == len(tiers) - 1
        if "resolve_rate" not in tier and not final:
            raise ValueError(f"cascade tier {i + 1} ({model}) needs a resolve_rate between 0 and 1")
        if "resolve_rate" in tier:
            stated = _finite_number(f"resolve_rate (cascade tier {i + 1}, {model})", tier["resolve_rate"])
            if not 0.0 <= stated <= 1.0:
                raise ValueError(f"resolve_rate must be within [0,1] (tier {model}: {stated})")
        rate = 1.0 if final else stated
        cost = price.cost(workload.avg_input_tokens, workload.avg_output_tokens) * remaining
        resolved = remaining * rate
        results.append(TierResult(model, remaining, resolved, cost))
        monthly += cost
        remaining -= resolved
    per_req = monthly / workload.monthly_requests if workload.monthly_requests else 0.0
    return SimResult(label="cascade", monthly_cost=monthly, per_request_cost=per_req, tiers=results)
