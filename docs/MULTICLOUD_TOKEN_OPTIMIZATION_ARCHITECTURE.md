# Multi-Cloud Token Optimization Architecture (Phase T1)

**Contract:** `backend/src/cloud_recommender/schemas/ai_token_finops.py` (`MultiCloudTokenUsageItem`, `TokenDataAvailabilityState`)

1. **Provider-Independent Schema:** Normalizes `tenant_id`, `connection_id`, `account_or_scope_id`, `provider` (`aws | azure | gcp | databricks`), `service`, `region`, `model_id`, `deployment_or_profile`, `usage_category`, `quantity`, `requests_count`, `telemetry_source`, `pricing_source`, `actual_cost_usd`, `estimated_cost_usd`, `currency`, `coverage_note`, `collected_at`, and `availability_state` (13 explicit states).
2. **AWS Bedrock First:** Separates `AWS/Bedrock` (Runtime) and `AWS/BedrockMantle` (Mantle) namespaces, preserves provenance, and deduplicates invocation operational metadata in `aws_bedrock_invocation_records` with zero prompt/response storage.
3. **Deterministic Optimization Engine:** Evaluates 10 optimization categories (`input_context_reduction`, `output_token_limit_review`, `prompt_caching`, `model_routing`, `model_selection`, `batch_inference`, `service_tiers`, `retry_reduction`, `provisioned_capacity`, `cost_allocation`), returning `estimated_savings_usd=None` when supporting evidence or pricing is absent.
4. **LLM Enrichment Guardrail:** Deterministic rules execute offline without an LLM; optional AI enrichment requires explicit inference approval and receives sanitized operational metadata only.
5. **Historical Billing vs. Operational Telemetry Separation (Phase T1.1):** `aws_ai_billing_snapshots` (`2026_12_04_0017`) stores Cost Explorer aggregated AI spend and normalized token/non-token `UsageQuantity` independently of `aws_bedrock_invocation_records`, preventing monthly billing totals from being fabricated into per-request costs and surfacing explicit bounded-cost approval plans (`plan-cw-historical-455d`, `plan-ce-ai-billing`, `plan-logs-metadata`).

