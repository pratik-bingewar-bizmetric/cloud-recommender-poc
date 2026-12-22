"""Deterministic token pricing (Phase 05.8-H.1, Decision 2).

Approved financial policy:

* a verified applicable rate gives a deterministic Decimal cost (full precision; ROUND_HALF_UP only at
  presentation);
* confirmed free usage costs exactly 0;
* an unknown price gives ``None`` (never a guessed or "baseline" rate);
* an unknown token quantity (e.g. only a provider total without the prompt/completion split) gives
  ``None`` unless the usage is confirmed free;
* partial pricing is reported as explicit coverage and the grand total is withheld;
* mixed currencies are kept separate and no combined total is produced.

There are no production prices in this module. The default provider (:data:`UNAVAILABLE_TOKEN_PRICING`)
resolves nothing, so every live cost stays unknown until a verified, versioned catalog is injected.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal, Protocol

_PER_MILLION = Decimal("1000000")
PRESENTATION_QUANTUM = Decimal("0.0001")

LineStatus = Literal["priced", "free", "unpriced", "unknown_quantity"]
CoverageStatus = Literal["complete", "partial", "unpriced", "mixed_currency", "no_usage"]


def present(amount: Decimal | None) -> Decimal | None:
    """Round a raw amount for presentation (ROUND_HALF_UP to 4 dp). ``None`` stays ``None``."""
    if amount is None:
        return None
    return amount.quantize(PRESENTATION_QUANTUM, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class TokenRate:
    """A verified rate per 1,000,000 tokens. ``free=True`` means confirmed no-charge usage."""

    currency: str
    prompt_rate_per_million: Decimal | None = None
    completion_rate_per_million: Decimal | None = None
    free: bool = False
    source: str = ""


class TokenPriceProvider(Protocol):
    """Resolves the applicable verified rate for one usage line, or ``None`` when unknown."""

    @property
    def version_id(self) -> str | None: ...

    @property
    def source(self) -> str: ...

    def resolve(
        self,
        *,
        provider: str,
        resource_id: str | None,
        resource_name: str | None,
        model_id: str | None,
    ) -> TokenRate | None: ...


@dataclass(frozen=True)
class UnavailableTokenPricing:
    """Default provider: no verified token price source, so every cost is unknown."""

    version_id: str | None = None
    source: str = "Pricing unavailable (unattributed model/deployment)"

    def resolve(  # noqa: D102
        self,
        *,
        provider: str,  # noqa: ARG002
        resource_id: str | None,  # noqa: ARG002
        resource_name: str | None,  # noqa: ARG002
        model_id: str | None,  # noqa: ARG002
    ) -> TokenRate | None:
        return None


UNAVAILABLE_TOKEN_PRICING = UnavailableTokenPricing()


@dataclass(frozen=True)
class TokenPricingCatalog:
    """Versioned, explicitly supplied catalog.

    Keys are matched case-insensitively in this order: ``provider:resource_id``, ``provider:resource_name``,
    ``provider:model_id``. An unmatched line is unpriced, never defaulted.
    """

    version_id: str
    source: str
    rates: Mapping[str, TokenRate]

    def resolve(
        self,
        *,
        provider: str,
        resource_id: str | None,
        resource_name: str | None,
        model_id: str | None,
    ) -> TokenRate | None:
        lowered = {k.lower(): v for k, v in self.rates.items()}
        for ident in (resource_id, resource_name, model_id):
            if ident:
                hit = lowered.get(f"{provider}:{ident}".lower())
                if hit is not None:
                    return hit
        return None


@dataclass(frozen=True)
class TokenUsageLine:
    key: str
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    rate: TokenRate | None


@dataclass(frozen=True)
class PricedTokenLine:
    key: str
    status: LineStatus
    currency: str | None
    prompt_cost: Decimal | None
    completion_cost: Decimal | None
    cost: Decimal | None
    total_tokens: int | None
    rate: TokenRate | None


@dataclass(frozen=True)
class TokenCostCoverage:
    catalog_version: str | None
    lines: tuple[PricedTokenLine, ...]
    status: CoverageStatus
    priced_tokens: int
    free_tokens: int
    unpriced_tokens: int
    unknown_quantity_lines: int
    totals_by_currency: dict[str, Decimal] = field(default_factory=dict)
    prompt_totals_by_currency: dict[str, Decimal] = field(default_factory=dict)
    completion_totals_by_currency: dict[str, Decimal] = field(default_factory=dict)

    @property
    def currency(self) -> str | None:
        """The single currency of a complete result; ``None`` when withheld."""
        if self.status != "complete" or len(self.totals_by_currency) != 1:
            return None
        return next(iter(self.totals_by_currency))

    def total(self, kind: Literal["total", "prompt", "completion"] = "total") -> Decimal | None:
        """Raw full-precision total, only when coverage is complete in one currency."""
        cur = self.currency
        if cur is None:
            return None
        source = {
            "total": self.totals_by_currency,
            "prompt": self.prompt_totals_by_currency,
            "completion": self.completion_totals_by_currency,
        }[kind]
        return source.get(cur, Decimal("0"))

    def describe(self) -> str:
        version = self.catalog_version or "none"
        if self.status == "no_usage":
            return f"No token usage to price (pricing catalog: {version})."
        if self.status == "unpriced":
            return f"Cost unknown: no verified token price applies (pricing catalog: {version})."
        if self.status == "complete":
            return f"Cost fully covered by pricing catalog {version}."
        priced = ", ".join(
            f"{cur} {present(amt)}" for cur, amt in sorted(self.totals_by_currency.items())
        )
        if self.status == "mixed_currency":
            return f"Mixed currencies ({priced}); combined total withheld (pricing catalog: {version})."
        return (
            f"Partial pricing coverage: {self.priced_tokens + self.free_tokens} tokens priced "
            f"({priced or 'free only'}), {self.unpriced_tokens} tokens unpriced, "
            f"{self.unknown_quantity_lines} line(s) with unknown quantity; total withheld "
            f"(pricing catalog: {version})."
        )


def _component(tokens: int | None, rate: Decimal | None) -> tuple[bool, Decimal | None]:
    """(known, cost) for one token component. Zero tokens need no rate."""
    if tokens is None:
        return False, None
    if tokens == 0:
        return True, Decimal("0")
    if rate is None:
        return True, None
    return True, Decimal(tokens) * rate / _PER_MILLION


def price_line(line: TokenUsageLine) -> PricedTokenLine:
    rate = line.rate
    if rate is None:
        return PricedTokenLine(
            line.key, "unpriced", None, None, None, None, line.total_tokens, None
        )
    if rate.free:
        zero = Decimal("0")
        return PricedTokenLine(
            line.key, "free", rate.currency, zero, zero, zero, line.total_tokens, rate
        )

    p, c, t = line.prompt_tokens, line.completion_tokens, line.total_tokens
    split_known = p is not None and c is not None and (t is None or t == p + c)
    if not split_known:
        return PricedTokenLine(
            line.key, "unknown_quantity", rate.currency, None, None, None, line.total_tokens, rate
        )
    _, p_cost = _component(p, rate.prompt_rate_per_million)
    _, c_cost = _component(c, rate.completion_rate_per_million)
    if p_cost is None or c_cost is None:
        return PricedTokenLine(
            line.key, "unpriced", None, None, None, None, line.total_tokens, rate
        )
    return PricedTokenLine(
        line.key, "priced", rate.currency, p_cost, c_cost, p_cost + c_cost, line.total_tokens, rate
    )


def price_token_usage(
    lines: Iterable[TokenUsageLine], *, catalog_version: str | None
) -> TokenCostCoverage:
    priced = tuple(price_line(line) for line in lines)
    totals: dict[str, Decimal] = {}
    p_totals: dict[str, Decimal] = {}
    c_totals: dict[str, Decimal] = {}
    priced_tokens = free_tokens = unpriced_tokens = unknown_lines = 0
    for pl in priced:
        tokens = pl.total_tokens or 0
        if pl.status in ("priced", "free") and pl.currency is not None and pl.cost is not None:
            totals[pl.currency] = totals.get(pl.currency, Decimal("0")) + pl.cost
            p_totals[pl.currency] = p_totals.get(pl.currency, Decimal("0")) + (pl.prompt_cost or 0)
            c_totals[pl.currency] = c_totals.get(pl.currency, Decimal("0")) + (
                pl.completion_cost or 0
            )
            if pl.status == "free":
                free_tokens += tokens
            else:
                priced_tokens += tokens
        elif pl.status == "unknown_quantity":
            unknown_lines += 1
            unpriced_tokens += tokens
        else:
            unpriced_tokens += tokens

    status: CoverageStatus
    if not priced:
        status = "no_usage"
    elif not totals:
        status = "unpriced"
    elif unpriced_tokens or unknown_lines:
        status = "partial"
    elif len(totals) > 1:
        status = "mixed_currency"
    else:
        status = "complete"
    return TokenCostCoverage(
        catalog_version=catalog_version,
        lines=priced,
        status=status,
        priced_tokens=priced_tokens,
        free_tokens=free_tokens,
        unpriced_tokens=unpriced_tokens,
        unknown_quantity_lines=unknown_lines,
        totals_by_currency=totals,
        prompt_totals_by_currency=p_totals,
        completion_totals_by_currency=c_totals,
    )
