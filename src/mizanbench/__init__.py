"""MizanBench — open LLM cost simulator.

Estimate what an LLM workload costs across single-model, traffic-mix, and
cascade-routing strategies, using a transparent, PR-updatable pricing catalog.
"""
__version__ = "0.1.2"  # keep equal to pyproject.toml; tests/test_version.py enforces it

from .pricing import ModelPrice, PricingCatalog
from .simulator import SimResult, TierResult, Workload, simulate_cascade, simulate_mix, simulate_single

__all__ = [
    "ModelPrice", "PricingCatalog", "Workload", "SimResult", "TierResult",
    "simulate_single", "simulate_mix", "simulate_cascade",
]
