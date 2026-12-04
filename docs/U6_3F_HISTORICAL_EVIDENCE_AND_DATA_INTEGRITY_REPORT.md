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
- **Azure 21 vs 20 Resource Reconciliation:** CLI resource ID list was not supplied yet; `reconcile_inventories()` remains ready and unforced.
- **API Cost Register:** `docs/FinOps_Cloud_API_Cost_Register.xlsx` is **missing** on disk and was not fabricated.

---

## 4. Verification & Remaining Paid Approvals

- **Backend `pytest`:** `46/46` passed (`test_phase_u6_3f_historical_integrity.py` `4/4`, `U6.3` `28/28`, `T1.1A`/`T1.2`/`T1.1`/`T1` `14/14`).
- **Static Checks:** `ruff check` & `mypy` (`4` source files) passed.
- **Remaining External/Paid Approvals:**
  1. Re-authenticate `aws login --profile finops-dev` for live AWS regression (`U6.3` / `U6.2` / `U6.1` / `T1.3` live browser runs).
  2. Supply Azure CLI resource ID list (`az resource list --query "[].id" -o tsv`) to close `21 vs 20`.
  3. Approve bounded Azure Cost Management query (`$0.00`, subject to `Retry-After`) or supply Azure CSV export, and approve Databricks `system.billing.usage` SQL warehouse execution.
