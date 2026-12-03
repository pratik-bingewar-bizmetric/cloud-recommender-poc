# Phase T1.1A — AWS Historical Billing Reconciliation and Live Telemetry Acceptance Report

**Date:** 2026-12-04  
**Account:** `435305479688` (Connection `061000b0-3641-4fb7-a3e7-5b26cb9fcdae`, Profile `finops-dev`)  
**CLI Principal Verified:** `arn:aws:iam::435305479688:user/pratik.bingewar@bizmetric.com`

---

## 1. Confirmed Root Causes (Corrected Claims)

1. **Date-Range Mismatch:** Previous `date_range=previous_month` resolved to November 2026, whereas verified historical AWS AI expenditure (`~$67.96`) occurred in **September 2026** (`2026-09-01` inclusive to `2026-10-01` exclusive). Fixed via explicit `start_date`/`end_date` custom filtering in backend & UI.
2. **Marketplace Service Naming:** Bedrock expenditure was billed under model-specific Marketplace service names (`Claude Opus 5 (Amazon Bedrock Edition)`, `OpenAI GPT-6 Astra (Amazon Bedrock Edition)`, etc.) rather than `SERVICE=Amazon Bedrock`. Fixed via `classify_ai_billing_service()`.
3. **Approval-Gated vs. Completed Cost Explorer Calls:** An HTTP `200` with `data_source="live_aws_sdk"` reflects Bedrock catalog/CloudWatch/Logs inspection only; chargeable Cost Explorer `GetCostAndUsage` calls remain gated behind `POST /api/v1/aws/ai/billing/sync` (`approved=true`, fails closed with HTTP `403` otherwise).
4. **Regional Logging Isolation:** `eu-north-1` logging (`/aws/bedrock/finops-telemetry`, 7-day retention) is configured with 0 genuine invocations; `us-east-1` logging is **not configured** (`FinOpsBedrockInvocationLoggingUSE1Role` exists with valid `bedrock.amazonaws.com` trust policy for account `435305479688`, while `PutModelInvocationLoggingConfiguration` failed `ValidationException` during log-group permission validation).

---

## 2. Separate Verification Status

| Area | Status | Evidence |
| :--- | :--- | :--- |
| **Implementation** | **WORKING / VERIFIED** | `source_states` (7 independent states), 9 usage-type classifications, `1M tokens` Decimal conversion, placeholder rejection, billing-based scenario recommendations |
| **Automated Tests** | **WORKING / VERIFIED** | `48/48` backend `pytest` (`T1.1A` `2/2`, `T1.2` `4/4`, `T1.1` `3/3`, `T1` `5/5`, `D9.6.2A`–`D.1` `34/34`); `ruff check` & `mypy` (`3 files`) passed; frontend `typecheck`, `lint`, `19/19` suites, `next build` passed |
| **Database Verification** | **WORKING / VERIFIED** | Alembic `2026_12_04_0017` (`aws_ai_billing_snapshots`); PostgreSQL `db_session` persistence, September vs `previous_month` isolation, incompatible-unit tracking, and tenant isolation verified |
| **Live Provider Verification** | **PARTIALLY WORKING** | `sts get-caller-identity`, `iam get-role`, Bedrock catalog (`60` EU / `127` US models), and logging config verified; live September Cost Explorer sync & synthetic inference remain **APPROVAL_REQUIRED** |
| **UI Acceptance** | **BLOCKED / NOT WORKING** | Live `http://localhost:3000` responds HTTP `200`, but automated browser UI verification is blocked because neither Chrome `DevToolsActivePort` nor Playwright is available on the host |

---

## 3. Remaining Approval Requests & Bounded Cost Estimates

1. **Approved Cost Explorer Historical Billing Sync (`2026-09-01` to `2026-10-01`):** `POST /api/v1/aws/ai/billing/sync` with `approved=true` — max `3` pages (`$0.03` USD max; `$0.01/request`).
2. **Optional Controlled Live Inference (`eu-north-1`):** `eu.amazon.nova-micro-v1:0`, `bedrock-runtime:Converse`, `max_output_tokens=8`, `request_limit=1`, `max_attempts=1` — estimated max `$0.0001` USD (executed by separate workload identity only).
3. **Browser UI Acceptance Unblock:** Enable `chrome://inspect/#remote-debugging` (or install Playwright) to execute authenticated browser verification and capture sanitized screenshots.

