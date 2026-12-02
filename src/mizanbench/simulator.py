"""Cost simulation engines: single model, traffic mix, and cascade routing.

The cascade model is deliberately honest: a request that escalates past a
cheap tier still PAYS for the cheap tier's attempt (that's how real routers
bill). Charging every tier a request reaches can make cascade savings
smaller than accounting that charges only the tier that resolves it, at the
same prices. Where a model is priced in bands, the lowest band is entered,
so a prompt above the band's limit costs more than shown.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from ._numbers import finite_float
from .pricing import PricingCatalog


@dataclass(frozen=True)
class Workload:
    """A monthly LLM workload described by averages."""
    requests_per_day: float
    avg_input_tokens: float
    avg_output_tokens: float
    days: float = 30.0

    def __post_init__(self) -> None:
        for name in ("requests_per_day", "avg_input_tokens", "avg_output_tokens", "days"):
            value = finite_float(name, getattr(self, name), allow_text=False)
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
        # Each value may fit in a float while their product does not.
        finite_float("requests_per_day x days", self.requests_per_day * self.days)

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


def _checked(result: SimResult) -> SimResult:
    """Return `result`, or raise ValueError naming its scenario if any
    computed number overflowed to inf or became nan. Inputs that are each
    finite can still produce such a total when they are large enough."""
    values = [result.monthly_cost, result.per_request_cost]
    for t in result.tiers:
        values += [t.cost, t.requests, t.resolved]
    if not all(math.isfinite(v) for v in values):
        raise ValueError(
            f"scenario '{result.label}': the computed cost is not a finite number "
            "(the workload is too large to cost); reduce requests_per_day, days or the token averages"
        )
    return result


def simulate_single(
    catalog: PricingCatalog, workload: Workload, model: str, *, label: str | None = None,
) -> SimResult:
    """Everything goes to one model. `label` names the result (and any
    error); it defaults to "single:<model>"."""
    price = catalog.get(model)
    per_req = price.cost(workload.avg_input_tokens, workload.avg_output_tokens)
    monthly = per_req * workload.monthly_requests
    tiers = [TierResult(model, workload.monthly_requests, workload.monthly_requests, monthly)]
    return _checked(SimResult(label=label or f"single:{model}", monthly_cost=monthly,
                              per_request_cost=per_req, tiers=tiers))


def simulate_mix(
    catalog: PricingCatalog, workload: Workload, mix: dict[str, float], *, label: str | None = None,
) -> SimResult:
    """Traffic split across models. `mix` maps model -> share; each share is
    within [0, 1] and the shares sum to 1.0. `label` defaults to "mix"."""
    if not isinstance(mix, dict) or not mix:
        raise ValueError("mix needs at least one 'model: share' entry")
    for model, share in mix.items():
        number = finite_float(f"mix share for '{model}'", share, allow_text=False)
        if not 0.0 <= number <= 1.0:
            raise ValueError(f"mix share for '{model}' must be between 0 and 1, got {share!r}")
    # Added one after another, in the order written. The built-in sum() is not
    # used: from Python 3.12 it adds floats with a compensated algorithm, so its
    # last bit differs from 3.10 and 3.11, and for shares on the edge of the
    # tolerance below that bit decided whether a mix was accepted.
    total_share = 0.0
    for share in mix.values():
        total_share += share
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
    return _checked(SimResult(label=label or "mix", monthly_cost=monthly, per_request_cost=per_req, tiers=tiers))


def simulate_cascade(
    catalog: PricingCatalog,
    workload: Workload,
    tiers: list[dict],
    *,
    label: str | None = None,
) -> SimResult:
    """Cascade routing: each tier is {model, resolve_rate}. Requests hit tier 1;
    a `resolve_rate` fraction terminates there, the rest escalate to the next
    tier (and still pay the current tier's cost). The final tier resolves all
    remaining traffic regardless of its stated rate: a rate there is optional,
    may be any finite number, and is ignored. Every other tier needs a finite
    resolve_rate within [0, 1]. `label` defaults to "cascade".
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
        rate_name = f"resolve_rate (cascade tier {i + 1}, {model})"
        if final:
            if "resolve_rate" in tier:
                finite_float(rate_name, tier["resolve_rate"])  # checked, then ignored
            rate = 1.0
        else:
            if "resolve_rate" not in tier:
                raise ValueError(f"cascade tier {i + 1} ({model}) needs a resolve_rate between 0 and 1")
            rate = finite_float(rate_name, tier["resolve_rate"])
            if not 0.0 <= rate <= 1.0:
                raise ValueError(f"resolve_rate must be within [0,1] (tier {model}: {rate})")
        cost = price.cost(workload.avg_input_tokens, workload.avg_output_tokens) * remaining
        resolved = remaining * rate
        results.append(TierResult(model, remaining, resolved, cost))
        monthly += cost
        remaining -= resolved
    per_req = monthly / workload.monthly_requests if workload.monthly_requests else 0.0
    return _checked(SimResult(label=label or "cascade", monthly_cost=monthly, per_request_cost=per_req, tiers=results))
