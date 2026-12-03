# AWS AI Billing Reconciliation Report (Phase T1.2)

**Period Reference:** `2026-09-01` to `2026-10-01` (end exclusive)  
**Account:** `435305479688`

---

## 1. Data Quality & Placeholder Guardrails

- `is_placeholder_value()` and `parse_billing_decimal()` reject non-numeric placeholders (`"TBD"`, `"see_usage_type_table"`, `"<placeholder>"`, `"N/A"`, `"--"`, `""`, `None`) without ever converting them to `0` or inferring missing quantities.
- `row_grain` (`usage_type_record` vs `service_total` vs `operation_total` vs `category_total`) prevents double-counting across aggregation grains.
- `reconciled_total_unblended_usd` and `reconciliation_difference_usd` are computed in `Decimal` before rounding.

## 2. Three Independent Data Layers

1. **Layer A — Actual Billing Expenditure & Usage Quantities (`aws_ai_billing_snapshots`):** Monthly/daily Cost Explorer `UnblendedCost`, `BlendedCost`, and verified `UsageQuantity`.
2. **Layer B — Native CloudWatch Operational Telemetry (`AWS/Bedrock`, `AWS/BedrockMantle`):** Aggregate token & latency metrics (`up to 455 days` retention).
3. **Layer C — Approved Invocation-Level Metadata (`aws_bedrock_invocation_records`):** Allowlisted invocation operational metadata (zero prompts/responses).

## 3. September Acceptance Reference Reconciliation (Automated Test Verified)

Using `db_session` with isolated test rows (never persisted as live AWS data in production tables), `_load_billing_summary(date_range_preset="custom", start_date="2026-09-01", end_date="2026-10-01")` verified:

- `reconciled_total_unblended_usd`: `$67.9568` (`reconciliation_difference_usd = $0`)
- `by_model`: `Claude Opus 5 = $48.4163`, `OpenAI GPT-6 Astra = $19.5390`, `Claude Sonnet 4.5 = $0.0015`
- `by_token_category["cache_read"]`: `$32.5091`
- `by_streaming_mode`: `Streaming = $67.9553`, `Non-Streaming = $0.0015`
- `total_billed_tokens`: `53,935,253` (only verified `1m-tokens` rows summed; generic `Units` row kept `normalized_tokens=None`).
