"""FOCUS 1.5-aligned financial & AI token normalization mapper (F11, F15).

Implements:
- Versioned FOCUS 1.5 schema mapping (``FOCUS_SCHEMA_VERSION = "1.5"``)
- Provider-specific token metering semantics (inclusive vs exclusive cache reads,
  cache writes, reasoning tokens, and non-token provisioned capacity / DBU separation)
- Strict SkuPriceDetails rules (omitted when SkuPriceId is null; omits TokenCacheAction
  on output/combined meters; omits TokenDirection on combined/non-token meters)
- Conformance validation gate so partial/estimated records are never falsely exported
  as FOCUS 1.5 conformant.
"""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel

FOCUS_SCHEMA_VERSION = "1.5"
_MILLION = Decimal("1000000")


class TokenMeterSemantics(StrEnum):
    """How a provider reports input tokens relative to cached input tokens."""

    INCLUSIVE_INPUT = "INCLUSIVE_INPUT"  # input_tokens includes cached_read_tokens
    EXCLUSIVE_INPUT = "EXCLUSIVE_INPUT"  # input_tokens excludes cached_read_tokens


class TokenCostBreakdown(BaseModel):
    """Deterministic Decimal token cost breakdown without double-counting."""

    uncached_input_tokens: int
    cached_read_tokens: int
    cache_write_tokens: int
    output_tokens: int
    reasoning_tokens: int
    uncached_input_cost: Decimal
    cached_read_cost: Decimal
    cache_write_cost: Decimal
    output_cost: Decimal
    reasoning_cost: Decimal
    total_token_cost: Decimal
    currency: str = "USD"


def calculate_token_cost(
    *,
    input_tokens: int,
    output_tokens: int,
    cached_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    reasoning_tokens: int = 0,
    semantics: TokenMeterSemantics = TokenMeterSemantics.INCLUSIVE_INPUT,
    input_rate_per_1m: Decimal = Decimal("0"),
    cached_read_rate_per_1m: Decimal = Decimal("0"),
    cache_write_rate_per_1m: Decimal = Decimal("0"),
    output_rate_per_1m: Decimal = Decimal("0"),
    reasoning_rate_per_1m: Decimal | None = None,
    currency: str = "USD",
) -> TokenCostBreakdown:
    """Calculate deterministic token cost respecting provider inclusive/exclusive semantics.

    Example (v4 spec):
        10,000 inclusive input (8,000 cache read) + 1,000 output at $3/$0.30/$15 per 1M:
        uncached = 2,000 -> $0.006; cached = 8,000 -> $0.0024; output = 1,000 -> $0.015;
        total = $0.0234.
    """
    if input_tokens < 0 or output_tokens < 0 or cached_read_tokens < 0 or cache_write_tokens < 0:
        raise ValueError("Token counts cannot be negative.")
    if semantics == TokenMeterSemantics.INCLUSIVE_INPUT:
        uncached_input = max(0, input_tokens - cached_read_tokens)
    else:
        uncached_input = input_tokens

    uncached_cost = (Decimal(uncached_input) / _MILLION) * input_rate_per_1m
    cached_read_cost = (Decimal(cached_read_tokens) / _MILLION) * cached_read_rate_per_1m
    cache_write_cost = (Decimal(cache_write_tokens) / _MILLION) * cache_write_rate_per_1m
    output_cost = (Decimal(output_tokens) / _MILLION) * output_rate_per_1m
    eff_reasoning_rate = (
        reasoning_rate_per_1m if reasoning_rate_per_1m is not None else output_rate_per_1m
    )
    reasoning_cost = (Decimal(reasoning_tokens) / _MILLION) * eff_reasoning_rate

    total = uncached_cost + cached_read_cost + cache_write_cost + output_cost + reasoning_cost
    return TokenCostBreakdown(
        uncached_input_tokens=uncached_input,
        cached_read_tokens=cached_read_tokens,
        cache_write_tokens=cache_write_tokens,
        output_tokens=output_tokens,
        reasoning_tokens=reasoning_tokens,
        uncached_input_cost=uncached_cost,
        cached_read_cost=cached_read_cost,
        cache_write_cost=cache_write_cost,
        output_cost=output_cost,
        reasoning_cost=reasoning_cost,
        total_token_cost=total,
        currency=currency,
    )


class Focus15Record(BaseModel):
    """FOCUS 1.5 normalized billing/usage record."""

    FocusSchemaVersion: str = FOCUS_SCHEMA_VERSION
    BillingAccountId: str
    SubAccountId: str | None = None
    BillingPeriodStart: str
    BillingPeriodEnd: str
    ChargePeriodStart: str
    ChargePeriodEnd: str
    BillingCurrency: str
    ProviderName: str
    HostProviderName: str | None = None
    InvoiceIssuerName: str
    ServiceCategory: str
    ServiceSubcategory: str | None = None
    ServiceName: str
    SkuId: str
    SkuPriceId: str | None = None
    SkuPriceDetails: dict[str, Any] | None = None
    ChargeCategory: str = "Usage"
    ChargeClass: str = "Regular"
    PricingCategory: str = "Standard"
    ConsumedQuantity: Decimal
    ConsumedUnit: str
    PricingQuantity: Decimal
    PricingUnit: str
    ListUnitPrice: Decimal | None = None
    ContractedUnitPrice: Decimal | None = None
    ListCost: Decimal | None = None
    ContractedCost: Decimal | None = None
    BilledCost: Decimal | None = None
    EffectiveCost: Decimal
    PrincipalId: str | None = None
    CredentialId: str | None = None
    IsEstimated: bool = False
    ConformanceValidated: bool = False


def build_sku_price_details(
    *,
    sku_price_id: str | None,
    model_developer: str | None = None,
    model_family: str | None = None,
    model_id: str | None = None,
    model_version: str | None = None,
    token_direction: str | None = None,
    token_cache_action: str | None = None,
    is_combined_direction: bool = False,
    is_combined_cache: bool = False,
    is_token_meter: bool = True,
) -> dict[str, Any] | None:
    """Construct FOCUS 1.5 SkuPriceDetails obeying all omission rules."""
    if not sku_price_id:
        return None
    details: dict[str, Any] = {}
    if model_developer:
        details["ModelDeveloper"] = model_developer
    if model_family:
        details["ModelFamily"] = model_family
    if model_id:
        details["ModelId"] = model_id
    if model_version:
        details["ModelVersion"] = model_version
    if is_token_meter and not is_combined_direction and token_direction:
        details["TokenDirection"] = token_direction
        if token_direction.lower() == "input" and not is_combined_cache and token_cache_action:
            details["TokenCacheAction"] = token_cache_action
    return details or None


def map_token_usage_to_focus_15(
    *,
    billing_account_id: str,
    sub_account_id: str | None,
    billing_period_start: str,
    billing_period_end: str,
    charge_period_start: str,
    charge_period_end: str,
    currency: str,
    provider_name: str,
    host_provider_name: str | None,
    invoice_issuer_name: str,
    service_name: str,
    sku_id: str,
    sku_price_id: str | None,
    tokens: int,
    unit_price_per_1m: Decimal,
    effective_cost: Decimal,
    model_developer: str | None = None,
    model_family: str | None = None,
    model_id: str | None = None,
    model_version: str | None = None,
    token_direction: str | None = None,
    token_cache_action: str | None = None,
    is_combined_direction: bool = False,
    is_combined_cache: bool = False,
    is_estimated: bool = False,
    principal_id: str | None = None,
    credential_id: str | None = None,
    charge_class: str = "Regular",
) -> Focus15Record:
    """Map an AI token meter into a FOCUS 1.5 record and validate conformance."""
    consumed_qty = Decimal(tokens)
    pricing_qty = consumed_qty / _MILLION
    details = build_sku_price_details(
        sku_price_id=sku_price_id,
        model_developer=model_developer,
        model_family=model_family,
        model_id=model_id,
        model_version=model_version,
        token_direction=token_direction,
        token_cache_action=token_cache_action,
        is_combined_direction=is_combined_direction,
        is_combined_cache=is_combined_cache,
        is_token_meter=True,
    )
    rec = Focus15Record(
        BillingAccountId=billing_account_id,
        SubAccountId=sub_account_id,
        BillingPeriodStart=billing_period_start,
        BillingPeriodEnd=billing_period_end,
        ChargePeriodStart=charge_period_start,
        ChargePeriodEnd=charge_period_end,
        BillingCurrency=currency,
        ProviderName=provider_name,
        HostProviderName=host_provider_name,
        InvoiceIssuerName=invoice_issuer_name,
        ServiceCategory="AI and Machine Learning",
        ServiceSubcategory="Generative AI",
        ServiceName=service_name,
        SkuId=sku_id,
        SkuPriceId=sku_price_id,
        SkuPriceDetails=details,
        ChargeClass=charge_class,
        ConsumedQuantity=consumed_qty,
        ConsumedUnit="Tokens",
        PricingQuantity=pricing_qty,
        PricingUnit="1000000 Tokens",
        ListUnitPrice=unit_price_per_1m,
        ListCost=pricing_qty * unit_price_per_1m,
        EffectiveCost=effective_cost,
        BilledCost=None if is_estimated else effective_cost,
        PrincipalId=principal_id,
        CredentialId=credential_id,
        IsEstimated=is_estimated,
    )
    ok, _ = validate_focus_15_conformance(rec)
    rec.ConformanceValidated = ok
    return rec


def validate_focus_15_conformance(rec: Focus15Record) -> tuple[bool, list[str]]:
    """Validate mandatory FOCUS 1.5 fields and SkuPriceDetails rules.

    Estimated records are explicitly marked non-conformant for invoice export.
    """
    errors: list[str] = []
    if rec.IsEstimated:
        errors.append("Estimated records cannot be exported as FOCUS 1.5 conformant.")
    for fld in (
        "BillingAccountId",
        "BillingPeriodStart",
        "BillingPeriodEnd",
        "ChargePeriodStart",
        "ChargePeriodEnd",
        "BillingCurrency",
        "ProviderName",
        "InvoiceIssuerName",
        "ServiceCategory",
        "ServiceName",
        "SkuId",
        "ConsumedUnit",
        "PricingUnit",
    ):
        if not getattr(rec, fld, None):
            errors.append(f"Missing mandatory FOCUS 1.5 field: {fld}")
    if rec.SkuPriceId is None and rec.SkuPriceDetails is not None:
        errors.append("SkuPriceDetails must be null when SkuPriceId is null.")
    if rec.BilledCost is None and not rec.IsEstimated:
        errors.append("BilledCost is required on non-estimated FOCUS 1.5 records.")
    return (len(errors) == 0, errors)
