# AWS Token Unit and Pricing Validation Report (Phase T1.2)

**Date:** 2026-12-04

---

## 1. Unit Verification & Normalization

- `verify_billing_unit(unit)` distinguishes `VERIFIED` token units (`tokens`, `1k-tokens`, `1m-tokens`, `million tokens`) from `UNVERIFIED_UNIT` (including generic `"Units"`).
- `normalize_billing_usage_quantity(Decimal("55.619377"), "Units")` returns `None` — never assuming generic `Units` means millions of tokens.
- `normalize_billing_usage_quantity(Decimal("52.934811"), "1m-tokens")` returns `52934811` using `Decimal` arithmetic.

## 2. Independent Usage-Type Category Mapping

`classify_usage_type_category(usage_type)` maps each line item independently:
- `uncached_input`, `output`, `cache_read`, `cache_write`, `ttl_cache_write`, `other_token`, `non_token`, `unknown`.
- `is_streaming_usage_type()` classifies `InvokeModelStreamingInference` (`Streaming`) vs `InvokeModelInference` (`Non-Streaming`) without inferring workload purpose.

## 3. Pricing Catalog & Newer Model Guardrails

- `AwsBedrockModelPricingRate` supports `ttl_cache_write_rate_per_1m_usd`, `routing_scope` (`regional` / `global`), `service_tier`, `batch_discount_pct`, `effective_date`, and `is_historical_estimate`.
- Newer / Marketplace models (`Claude Opus 5`, `OpenAI GPT-6 Astra`, `Claude Sonnet 5`) remain unpriced (`PRICING_UNAVAILABLE` / `0/N billed model(s) in static catalog`) rather than inventing synthetic rates.
