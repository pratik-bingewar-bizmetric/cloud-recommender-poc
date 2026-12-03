# Phase T1.1 — AWS Historical and Live Token Intelligence Report

**Date:** 2026-12-04  
**Account:** `435305479688` (Connection `061000b0-3641-4fb7-a3e7-5b26cb9fcdae`)  
**Regions Scanned:** `eu-north-1`, `us-east-1`  
**Status:** Backend, Persistence, Frontend UI, and Live Read-Only Endpoint Verified; Interactive Browser Screenshots Pending `DevToolsActivePort`

---

## 1. Executive Summary

Phase T1.1 extends the Phase T1 AWS AI FinOps module so that **AWS Token Economics** operates meaningfully even when no real-time AI workload is currently active. It introduces:

1. **Historical AI Billing & `UsageQuantity` Ingestion (`aws_ai_billing_snapshots`):** Alembic migration `2026_12_04_0017` (`AwsAiBillingSnapshotModel`) persists Cost Explorer historical AI spend (`UnblendedCost`, `BlendedCost`), token/non-token `UsageQuantity` normalization, and model-alias reconciliation without ever fabricating request-level costs from monthly billing totals.
2. **Runtime vs. Mantle Metric Separation:** Explicit separation between `AWS/Bedrock` (`RUNTIME_METRIC_SPECS`: `InputTokenCount`, `OutputTokenCount`, `CacheReadInputTokenCount`, `CacheWriteInputTokenCount`, `Invocations`, `InvocationLatency`, `InvocationClientErrors`, `InvocationServerErrors`, `InvocationThrottles`) and `AWS/BedrockMantle` (`MANTLE_METRIC_SPECS`: `InputTokens`, `OutputTokens`, `CachedTokens`, `TotalTokens`, `Requests`, `Latency`, `TimeToFirstToken`) with `up to 455 days` CloudWatch retention awareness.
3. **Strict Billing vs. Operational Telemetry Separation:** Live API responses expose `billing_telemetry_banner` (`Operational token telemetry unavailable` when `usageObserved=false`) alongside `billing_summary` and `approval_plans`.
4. **3-Mode Frontend UI (`AwsAiTokenFinopsPanel.tsx`):**
   - **Historical Financial Intelligence** (Cost Explorer billing breakdown, `UsageQuantity`, reconciliation notes)
   - **Live Operational Telemetry** (Runtime vs. Mantle metrics, Bedrock catalog, logging status, bounded-cost approval plans, controlled inference acceptance plan)
   - **Optimization Scenarios** (evidence-backed recommendations + interactive optimization simulator, with `estimated_savings_usd=null` when zero genuine invocations exist)
   - **7 Date Range Presets:** `24h`, `7d`, `30d`, `90d`, `current_month`, `previous_month`, `custom`.

---

## 2. Live AWS Verification Results

- **Bedrock Catalog Verification (`us-east-1`):**
  - `aws bedrock get-foundation-model --model-identifier amazon.nova-micro-v1:0 --profile finops-dev --region us-east-1` -> `status: ACTIVE`, `inferenceTypesSupported: ["ON_DEMAND", "INFERENCE_PROFILE"]`, `inputModalities: ["TEXT"]`, `outputModalities: ["TEXT"]`.
- **Live Endpoint Probe (`GET /api/v1/aws/ai/token-economics?connection_id=061000b0-3641-4fb7-a3e7-5b26cb9fcdae&date_range=previous_month&refresh=true`):**
  - `data_source`: `live_aws_sdk`
  - `availability_state`: `LOGGING_CONFIGURED_NO_USAGE_OBSERVED`
  - `billing_telemetry_banner`: `Operational token telemetry unavailable`
  - `date_range_preset`: `previous_month`
  - `billing_summary.has_billing_data`: `false` (no persisted Cost Explorer AI billing records in selected range; Cost Explorer live retrieval gated behind explicit approval plan `plan-ce-ai-billing`)
  - `approval_plans`: 3 bounded-cost plans (`plan-cw-historical-455d`, `plan-ce-ai-billing`, `plan-logs-metadata`)
  - `controlled_inference_plan`: `amazon.nova-micro-v1:0` in `us-east-1`, `bedrock-runtime:Converse`, `synthetic_prompt="Reply with OK"`, `max_output_tokens=10`, `request_limit=1`, `retry_policy="max_attempts=1 (automatic retries disabled)"`, `finops_identity_remains_read_only=true`.

---

## 3. Verification Summary

| Check | Result | Notes |
| :--- | :--- | :--- |
| Alembic `upgrade head` | **Passed** | `2026_12_04_0016 -> 2026_12_04_0017` (`aws_ai_billing_snapshots`) |
| `pytest` (T1.1 + T1 + D9.6.2A–D.1) | **42/42 Passed** | Deterministic offline tests covering unit normalization, alias reconciliation, cache ratio, approval plans, persistence dedup & tenant isolation |
| `ruff check` | **Passed** | 0 errors across modified schemas, service, routes, and tests |
| `mypy` | **Passed** | `Success: no issues found in 2 source files` (`ai_token_finops.py`, `token_finops_service.py`) |
| Frontend `typecheck` / `lint` / `test` / `build` | **Passed** | `tsc --noEmit`, `next lint`, 19 test suites, `next build` (`NEXT_DIST_DIR=.next_verify`) |
| Live FastAPI + Next.js | **HTTP 200** | Backend on `127.0.0.1:8000`, Frontend on `localhost:3000` |

> **Phase T1.1A Correction Note:** Previous `previous_month` probes resolved to November 2026 rather than September 2026 (`2026-09-01`–`2026-10-01`). See [PHASE_T1_1A_AWS_ACCEPTANCE_REPORT.md](file:///c:/Users/pratik.bingewar/OneDrive%20-%20bizmetric.com/Desktop/Workspace/cloud-recommender-poc/docs/PHASE_T1_1A_AWS_ACCEPTANCE_REPORT.md) for separate verification status (`48/48` backend tests, `source_states`, `PARTIALLY WORKING` live provider, `BLOCKED` browser UI acceptance).
