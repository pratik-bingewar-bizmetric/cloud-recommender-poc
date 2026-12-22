"""Provider-neutral cost-evidence helpers (U6.3).

A cost total is only meaningful when every resource has pricing evidence. Unpriced resources are
never treated as zero: the total becomes unavailable (None) and the priced part is reported
separately, so a partial catalog can never masquerade as a complete expenditure figure.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from decimal import Decimal
from typing import Literal

from cloud_recommender.schemas.inventory import CostEvidence, DiscoveredResource

TWO_PLACES = Decimal("0.01")


def is_priced(resource: DiscoveredResource) -> bool:
    return resource.pricing_status != "unpriced"


def priced_cost(resource: DiscoveredResource) -> Decimal | None:
    """The resource's estimate, or None when no pricing evidence exists (never a default zero)."""
    return resource.estimated_monthly_cost if is_priced(resource) else None


def sum_costs(
    resources: Iterable[DiscoveredResource],
) -> tuple[Decimal | None, Decimal | None, int, int]:
    """Returns (complete_total, priced_subtotal, priced_count, unpriced_count).

    complete_total is None whenever at least one resource is unpriced (or there are no resources).
    priced_subtotal is None when no resource is priced.
    """
    priced: list[Decimal] = []
    unpriced = 0
    for r in resources:
        c = priced_cost(r)
        if c is None:
            unpriced += 1
        else:
            priced.append(c)
    subtotal = sum(priced, Decimal("0.00")).quantize(TWO_PLACES) if priced else None
    total = subtotal if (priced and unpriced == 0) else None
    return total, subtotal, len(priced), unpriced


def build_cost_evidence(
    resources: list[DiscoveredResource],
    pricing_sources: list[str],
    notes: list[str] | None = None,
) -> CostEvidence:
    total, subtotal, n_priced, n_unpriced = sum_costs(resources)
    unpriced_types = Counter(r.native_resource_type for r in resources if not is_priced(r))
    provisional = any(r.pricing_status == "provisional" for r in resources if is_priced(r))
    verification: Literal["unavailable", "assumption_based", "partially_supported", "estimated"]
    if n_priced == 0:
        verification = "unavailable"
    elif n_unpriced > 0:
        verification = "partially_supported"
    elif provisional:
        verification = "assumption_based"
    else:
        verification = "estimated"
    return CostEvidence(
        estimated_total=total,
        priced_subtotal=subtotal,
        priced_resource_count=n_priced,
        unpriced_resource_count=n_unpriced,
        unpriced_resource_types=[f"{t} x{n}" for t, n in sorted(unpriced_types.items())],
        pricing_sources=pricing_sources,
        verification=verification,
        notes=notes or [],
    )
