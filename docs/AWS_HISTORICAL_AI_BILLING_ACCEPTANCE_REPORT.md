# AWS Historical AI Billing Acceptance Report

**Phase:** T1.1  
**Account:** `435305479688` (Connection `061000b0-3641-4fb7-a3e7-5b26cb9fcdae`)  
**Table:** `aws_ai_billing_snapshots` (Alembic `2026_12_04_0017`)

---

## 1. Billing Scope & Unit Normalization

`normalize_billing_usage_quantity(quantity: Decimal, unit: str)` enforces strict unit normalization before any token aggregation:

- `tokens` -> exact integer token count
- `1k-tokens` -> `int(quantity * 1000)`
- `1m-tokens` -> `int(quantity * 1_000_000)`
- Non-token billing units (`Requests`, `Images`, `GB-Mo`, `Hours`, etc.) -> `None` (preserved as non-token line items, never summed into token counts)

## 2. Model Alias Reconciliation

`reconcile_model_alias(usage_type: str, service_name: str)` maps Cost Explorer `usage_type` tokens safely without inventing unverified workload attribution:

- `opus` -> `Claude Opus`
- `sonnet` -> `Claude Sonnet`
- `haiku` -> `Claude Haiku`
- `nova-micro` / `novamicro` -> `Amazon Nova Micro`
- `nova-lite` / `novalite` -> `Amazon Nova Lite`
- `nova-pro` / `novapro` -> `Amazon Nova Pro`
- `gpt` / `astra` / `openai` -> `OpenAI on Bedrock Mantle` (when `mantle` in `service_name`) or `OpenAI Model`
- Unrecognized strings -> `None`

## 3. Financial Integrity Guardrails

1. **Zero Fabrication:** When `aws_ai_billing_snapshots` contains no rows for the selected `date_range` (`24h`, `7d`, `30d`, `90d`, `current_month`, `previous_month`, `custom`), `billing_summary.has_billing_data` is `false` and `observed_billed_spend_usd` is `null`.
2. **Explicit Cost Explorer Approval:** Automated background refresh never triggers chargeable `ce:GetCostAndUsage` (`$0.01/request`) calls without human approval via `plan-ce-ai-billing` (`max_requests=2`, estimated `$0.02`).
3. **Request-Level Separation:** Aggregated monthly/daily Cost Explorer figures are never divided or backfilled into synthetic request-level invoiced costs.
4. **T1.1A Verified Usage Types & Incompatible Units:** Verified classification for `InputTokenCount`, `OutputTokenCount`, `InputTokenCount_Global`, `OutputTokenCount_Global`, `input_tokens_standard`, `output_tokens_standard`, `input_tokens_global_standard`, `cache_read_tokens_standard`, and `cache_write_tokens_standard`, plus `unverified_unit_rows_count` / `incompatible_units_detected` tracking.
