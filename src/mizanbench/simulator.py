"""Cost simulation engines: single model, traffic mix, and cascade routing.

The cascade model is deliberately honest: a request that escalates past a
cheap tier still PAYS for the cheap tier's attempt (that's how real routers
bill), so cascade savings here are conservative, not marketing numbers.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .pricing import PricingCatalog


@dataclass(frozen=True)
class Workload:
    """A monthly LLM workload described by averages."""
    requests_per_day: float
    avg_input_tokens: float
    avg_output_tokens: float
    days: float = 30.0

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
    """Traffic split across models. `mix` maps model -> share; shares must sum to 1.0."""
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
    remaining traffic regardless of its stated rate.
    """
    if not tiers:
        raise ValueError("Cascade needs at least one tier")
    remaining = workload.monthly_requests
    monthly = 0.0
    results = []
    for i, tier in enumerate(tiers):
        model = tier["model"]
        price = catalog.get(model)
        rate = 1.0 if i == len(tiers) - 1 else float(tier["resolve_rate"])
        if not 0.0 <= rate <= 1.0:
            raise ValueError(f"resolve_rate must be within [0,1] (tier {model}: {rate})")
        cost = price.cost(workload.avg_input_tokens, workload.avg_output_tokens) * remaining
        resolved = remaining * rate
        results.append(TierResult(model, remaining, resolved, cost))
        monthly += cost
        remaining -= resolved
    per_req = monthly / workload.monthly_requests if workload.monthly_requests else 0.0
    return SimResult(label="cascade", monthly_cost=monthly, per_request_cost=per_req, tiers=results)
