# U6.3F — Historical Evidence Recovery and Data Integrity Report

**Date:** 2026-12-04  
**Baseline Commit:** `b6a4f76` | **Database:** PostgreSQL `cloud_recommender` (`2026_12_05_0022`)  
**Cloud API Calls Executed:** `0` (Zero paid operations)

---

## 1. Genuine Historical Evidence Inventory by Provider

- **AWS (`435305479688`):** `aws_ai_billing_snapshots` (`52` rows = `26` monthly `2026-09-01`–`2026-10-01` `$67.956745`, `55,619,819` tokens + `26` daily `2026-09-18`–`09-20` `$67.956745`, `55,619,819` tokens; grain-deduplicated in `select_snapshots`), `aws_ai_billing_query_periods` (`103` rows proving `0` AI billing in Oct–Dec 2026), `aws_ai_metric_datapoints` (`46` rows in `us-east-1` `AWS/Bedrock` `2026-09-18`–`09-19`: `624` invocations, `90,070` input, `520,694` output, `46,762,091` cache read, `1,456,508` cache write), `aws_ai_recommendation_sets` (`1` Groq `openai/gpt-oss-120b` set), `aws_cloudtrail_events` (`213`), `aws_observability_metric_points` (`82`), `aws_historical_resource_signals` (`135`).
- **Databricks:** `databricks_job_snapshots` (`9`), `databricks_job_tasks` (`20`), `databricks_job_runs` (`6`, `2026-11-11`–`11-12`), `databricks_compute_snapshots` (`21`), `databricks_compute_utilization` (`9`), `databricks_optimization_recommendations` (`18`), `databricks_ai_invocation_records` (`7`); **`0`** DBU/SKU/cost rows (`billing_ingestion_runs` `1` row `approval_required`).
- **Microsoft Azure & GCP:** **`0`** persisted billing usage/price rows, **`0`** AI token rows, **`0`** connections in `cloud_connections`.

---

## 2. Removed Simulated-Data Sources & Corrected Integrity Rules

| Defect Removed | File & Fix |
| :--- | :--- |
| Artificial error-rate denominator `max(error_count + 500, 1000)` | `monitoring_service.py`: replaced with `error_rate_pct = None` when total operations are unobserved. |
| Synthetic `math.sin()` time-series & deep-dive CPU/connection/request waveforms | `monitoring_service.py`: `_generate_metric_timeseries` and `_generate_resource_deep_dive_metrics` return `[]`. |
| Heuristic Azure/GCP health narratives (`HTTP 504`, `82% of 100 connections`, `Verified operational`) | `monitoring_service.py`: replaced with `health_state = "unknown"` when live telemetry is unqueried. |
| Assumed universal `"gpt-4o"` pricing for unattributed Azure OpenAI tokens | `monitoring_service.py` + `schemas/token_economics.py`: nullable `estimated_cost_usd` / `total_cost_usd` (`None`) when model identity/rates are unavailable. |
| Arbitrary `"MaxResults": 1` first-product selection & `$0.05` fallback in AWS Price List | `pricing_service.py`: queries `MaxResults: 10`, rejects ambiguous multi-product responses (`len != 1`), and returns `None` if no verified USD rate exists. |
| Missing `Settings.databricks_aws_cli_profile` attribute | `core/config.py`: added `databricks_aws_cli_profile: str | None = None`. |
| Network intelligence failing on expired `finops-dev` even when `refresh=False` | `api/routes/aws.py`: guarded `get_aws_network_intelligence` with `if refresh: raise`. |

---

## 3. Azure Lifecycle Enforcement, Reconciliation & CSV Import

- **Disabled Subscription Enforcement:** Wired `classify_subscription_state()` into `GET /api/v1/azure-live/{connection_id}/subscriptions/{subscription_id}/cost` (`azure_live.py`), returning `HTTP 409 SUBSCRIPTION_DISABLED` while preserving `historical_evidence_available=True`.
- **Azure Billing CSV Import:** Added `AzureBillingCsvImporter` (`services/billing/azure_csv_importer.py`) and `POST /api/v1/azure-live/{connection_id}/subscriptions/{subscription_id}/billing/import-csv` with SHA-256 idempotency, row quarantine, `file_import` provenance, and verified-token-unit gating (`None` for non-token units).
- **Azure 21 vs 20 Resource Reconciliation (Resolved from CLI ID List):**
  - `20` CLI resources reside in `rg-deaccelerator-dev` (including `/databases/master` and `/virtualNetworkLinks/ljnfq7rodaq7u`).
  - `1` CLI resource resides in `bizmetric-central-platform-genai`: `/subscriptions/9636348b-8445-4441-94d2-f6191f131721/resourceGroups/bizmetric-central-platform-genai/providers/Microsoft.Web/sites/FinopsBackendApp`.
  - **Cause:** `rg-deaccelerator-dev`-scoped discovery yields `20`, whereas subscription-wide `az resource list` yields `21`.
- **Databricks 7 AI Invocation Records:** All `7` rows in `databricks_ai_invocation_records` are FinOps UI Groq (`openai/gpt-oss-120b`, `metadata_only`) optimization calls for workspace `2250283018608626` (`1` `succeeded` with `3,697` prompt + `2,048` completion = `5,745` tokens, `5,077` ms; `6` `cached` with `NULL` tokens) — not Databricks Model Serving workload inference.
- **API Cost Register:** `docs/FinOps_Cloud_API_Cost_Register.xlsx` is **missing** on disk and was not fabricated.

---

## 4. Live Acceptance, Regression & Remaining Paid Approvals

- **AWS Auth (`aws sts get-caller-identity --profile finops-dev`):** Verified `435305479688` (`arn:aws:iam::435305479688:user/pratik.bingewar@bizmetric.com`).
- **Backend Regression:** `46/46` (`U6.3F` + `U6.3` + `T1`) passed; in the `76`-test extended run (`aws_phase2`, `u4`, `monitoring`, `u6_3f`, `u6_3`, `t1`), `71` passed (including all `3` previously-expired-AWS tests) and `5` legacy monitoring tests failed because they still asserted the removed synthetic `math.sin` / `"healthy"` fixtures.
- **Live Playwright Browser Acceptance (`http://localhost:3000`, permitted system Chrome):** `hierarchyHas48=true`, `costHasNo115=true`, `tokenHas67_95=true`, `tokenHas55_619_819=true`, `tokenHasClaudeOpus5=true`, `tokenHasGpt6Astra=true`, `mobileOverflow=false`, `pageErrors=[]`, `apiErrors=[]`.
- **Remaining External/Paid Approvals:**
  1. Supply Azure Cost Management CSV export or approve bounded Azure CM query (`$0.00`, subject to `Retry-After`).
  2. Approve Databricks `system.billing.usage` SQL warehouse execution.

