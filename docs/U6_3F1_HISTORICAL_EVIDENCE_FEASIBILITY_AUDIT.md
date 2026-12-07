# U6.3F.1 — Historical Evidence Discovery and Feasibility Audit

**Date:** 2026-12-04  
**Database:** PostgreSQL `cloud_recommender` (Alembic head: `2026_12_05_0022`)  
**Audit Mode:** Strictly Read-Only (`READ ONLY` PostgreSQL transactions, zero code mutations, zero paid provider API calls)

---

## 1. Executive Summary

**Can we populate the existing FinOps dashboards with real historical data without making additional cloud provider calls?**

- **AWS AI & Infrastructure:** **YES (Partially — Immediately Available Offline).** PostgreSQL already holds genuine September 2026 AWS AI billing (`52` snapshot rows = `26` monthly + `26` daily; `$67.956745` monthly total, `55,619,819` billed tokens across `7` Marketplace models), `103` billing query coverage periods (`2025-12-01`–`2026-12-03` proving Oct/Nov/Dec 2026 have `0` AI billing rows), `46` `AWS/Bedrock` CloudWatch datapoints (`us-east-1`, `2026-09-18`–`2026-09-19`), `1` Groq `openai/gpt-oss-120b` recommendation set, `213` CloudTrail events, `82` observability metric points, and `135` historical resource signals.
  - **Critical Data-Integrity Finding:** `aws_ai_billing_snapshots` stores **both** `26` MONTHLY (`2026-09-01`–`10-01`, `$67.956745`) and `26` DAILY (`2026-09-18`–`09-20`, `$19.539047 + $48.417698 = $67.956745`) rows. Queries that sum across both grains without filtering `granularity`/interval double-count to `$135.913490` (`111,239,638` tokens).
  - **Session Blocker:** `cloud_connections` (`061000b0-...`) is currently `auth_failed` (`finops-dev` `aws login` session expired), and routes that unconditionally call `_build_aws_credentials_from_record` block persisted reads unless guarded by `if refresh:`.
- **Databricks:** **PARTIAL (Operational & Job History Available; Financial DBU Billing Missing).** PostgreSQL has `9` job snapshots, `20` tasks, `6` job runs (`2026-11-11`–`11-12`), `21` compute snapshots, `9` compute utilization rows, `21` source records, `7` source findings, `18` optimization recommendations, and `7` AI invocation records (`2026-12-01`–`12-03`), plus `14` saved API audit JSONs in `docs/databricks_api_audit/`. However, `databricks_dbu_usage_records = 0`, `databricks_cost_attributions = 0`, `databricks_sku_pricing_records = 0`, and `billing_ingestion_runs` (`1` row) is `approval_required`.
- **Microsoft Azure & GCP:** **NO HISTORICAL BILLING PERSISTED (`0` rows).** `cloud_connections` currently contains only `3` AWS connections (`0` Azure, `0` GCP, `0` Databricks). `billing_usage_records = 0` and `billing_price_records = 0`. Fresh authorized retrieval (subject to Azure HTTP 429 throttling controls and approval) is required.

---

## 2. Actual Database Inventory (`cloud_recommender`)

| Table | Row Count | Earliest Date | Latest Date | Provider / Scope |
| :--- | :---: | :--- | :--- | :--- |
| `cloud_connections` | `3` | `2026-11-27` | `2026-12-04` | AWS (`061000b0-...` `auth_failed`, plus `tenant-a`, `tenant-b`) |
| `aws_ai_billing_snapshots` | `52` | `2026-09-01` | `2026-10-01` | AWS `435305479688` (`26` monthly + `26` daily) |
| `aws_ai_billing_query_periods` | `103` | `2025-12-01` | `2026-12-03` | AWS (`13` monthly + `90` daily) |
| `aws_ai_metric_datapoints` | `46` | `2026-09-18 13:00Z` | `2026-09-19 08:00Z` | AWS `us-east-1` `AWS/Bedrock` |
| `aws_ai_metric_queries` | `4` | `2026-09-01` | `2026-12-03` | AWS (`1` `available`, `3` `no_datapoints`) |
| `aws_ai_recommendation_sets` | `1` | `2026-12-03` | `2026-12-03` | AWS Groq (`openai/gpt-oss-120b`, `4,945` tokens, `$0.00258907`) |
| `aws_bedrock_invocation_records` | `0` | — | — | AWS (no live invocation log delivery observed) |
| `aws_observability_metric_points` | `82` | `2026-12-03` | `2026-12-03` | AWS (`eu-north-1`, `us-east-1`) |
| `aws_cloudtrail_events` | `213` | `2026-12-03` | `2026-12-04` | AWS |
| `aws_historical_resource_signals` | `135` | — | — | AWS |
| `aws_database_resources` / `recovery_points` | `2` / `46` | — | — | AWS Redshift Serverless |
| `aws_glue_jobs` / `aws_lambda_functions` / `aws_s3_buckets` | `4` / `8` / `23` | — | — | AWS |
| `billing_ingestion_runs` | `1` | `2026-12-01` | `2026-12-01` | Databricks `2250283018608626` (`approval_required`, `0` rows) |
| `billing_usage_records` / `billing_price_records` | `0` / `0` | — | — | Azure / GCP / Shared |
| `databricks_job_snapshots` / `tasks` / `runs` | `9` / `20` / `6` | `2026-11-11` | `2026-11-12` | Databricks |
| `databricks_compute_snapshots` / `utilization` | `21` / `9` | — | — | Databricks |
| `databricks_source_records` / `findings` | `21` / `7` | — | — | Databricks |
| `databricks_optimization_recommendations` / `runs` | `18` / `2` | — | — | Databricks |
| `databricks_ai_invocation_records` | `7` | `2026-12-01` | `2026-12-03` | Databricks (`Groq` audit) |
| `databricks_dbu_usage_records` / `cost_attributions` / `sku_pricing_records` | `0` / `0` / `0` | — | — | Databricks Financial (Missing) |

---

## 3. Provider-Specific Historical Evidence & Verified Date Ranges

### 3.1 AWS (`435305479688`)
- **Monthly Billing (`2026-09-01` to `2026-10-01`):** `26` rows, `$67.956745`, `55,619,819` tokens (`is_estimated=False`, `Unit="1M tokens"`).
- **Daily Billing (`2026-09-18`–`2026-09-19` & `2026-09-19`–`2026-09-20`):** `4` rows (`$19.539047`, `6,867,995` tokens) + `22` rows (`$48.417698`, `48,751,824` tokens) = `$67.956745` (`55,619,819` tokens).
- **Query Coverage (`aws_ai_billing_query_periods`):** `12` complete months (`2025-12-01`–`2026-12-01`, `is_estimated=False`) + `1` current month (`2026-12-01`–`12-03`, `is_estimated=True`); `88` complete days (`2026-09-04`–`2026-12-01`). All periods outside September 2026 returned `0` rows.
- **Operational Telemetry (`aws_ai_metric_datapoints`):** `46` datapoints in `us-east-1` `AWS/Bedrock` (`2026-09-18 13:00Z`–`2026-09-19 08:00Z`): `Invocations=624` (`9` pts), `InputTokenCount=90,070` (`9` pts), `OutputTokenCount=520,694` (`9` pts), `CacheReadInputTokenCount=46,762,091` (`5` pts), `CacheWriteInputTokenCount=1,456,508` (`5` pts), `InvocationLatency` avg sum = `115,118.777804` ms (`9` pts).

### 3.2 Microsoft Azure (`fe82a67c-...`, `9636348b-...`)
- `0` persisted billing usage/price records, `0` persisted Azure Monitor token records, `0` Azure rows in `cloud_connections`.

### 3.3 Google Cloud Platform (GCP)
- `0` persisted billing usage/price records, `0` persisted GCP AI token records, `0` GCP rows in `cloud_connections`.

### 3.4 Databricks (`2250283018608626` / `642006393507276`)
- Persisted job/task/run/compute/source/optimization records exist in PostgreSQL (`9` jobs, `6` runs `2026-11-11`–`11-12`, `21` compute snapshots, `18` recommendations), **but `0` DBU usage, `0` SKU pricing, and `0` cost attribution records**. `billing_ingestion_runs` has `1` `approval_required` row (`2026-11-01`–`12-01`).

---

## 4. Historical File Inventory & API Cost Register

- **`docs/FinOps_Cloud_API_Cost_Register.xlsx`:** **MISSING** (`Test-Path` = `False`).
- **Repo CSV/Parquet/XLSX Search:** `0` genuine provider billing export files found under `backend/` or `docs/`.
- **`docs/databricks_api_audit/*.json`:** `14` saved Databricks REST API audit JSONs (`2026-11-11T11:32Z`, workspace `642006393507276`, `84` endpoints probed: `59` `SUCCESS`, `6` `FORBIDDEN_403`, `8` `NOT_FOUND_404`, `10` `SUCCESS_EMPTY`). Useful as API capability audit evidence, not financial DBU billing records.

---

## 5. Existing Endpoint Visibility & Auth Audit

| Provider | Historical Endpoint | Cloud Auth Required? | Storage Source | Frontend Visibility |
| :--- | :--- | :--- | :--- | :--- |
| AWS AI | `GET /api/v1/aws/ai/token-economics` | **No** when `refresh=false` (`if refresh: raise`) | `aws_ai_billing_snapshots`, `aws_ai_metric_datapoints`, `aws_ai_recommendation_sets` | **Visible** in `AwsAiTokenFinopsPanel.tsx` (defaults to latest period; must deduplicate monthly vs daily grains!) |
| AWS Infra | `GET /api/v1/aws/connections/{id}/resources` & `monitoring/overview` | **Yes** (`_build_aws_credentials_from_record` fails if `finops-dev` expired) | Live AWS SDK + in-memory cache | **Blocked** when `finops-dev` login session expires |
| Azure | `GET /api/v1/monitoring/token-economics` | Yes for live Monitor | None persisted (`0` rows) | Shows `no_eligible_resources` / NULL |
| Databricks | `GET /api/v1/databricks/*` | Depends on route + `databricks_aws_cli_profile` bug | `databricks_*` tables | Job/compute visible; DBU financial dashboard empty (`0` rows) |
| GCP | `GET /api/v1/gcp/*` | Yes for live discovery | None persisted (`0` rows) | No billing pipeline |

---

## 6. Viability Classification Matrix

*(Classes: **A**=Immediately available, **B**=Available not exposed, **C**=File import, **D**=Provider export, **E**=Fresh retrieval required, **F**=Blocked, **G**=N/A, **H**=Unknown)*

| Provider | Data Category | Available? | Count | Earliest | Latest | Unit / Curr | Visible? | Source | Provenance | Completeness | Class | Impl Req? | API Calls Req | Est. Cost | Blocker | Next Action |
| :--- | :--- | :---: | :---: | :--- | :--- | :--- | :---: | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :--- | :--- |
| AWS | Resource inventory | Yes | 48 | 2026-12-03 | 2026-12-04 | count | Partial | `aws_s3_buckets`, `aws_lambda_functions`, etc. | Live SDK snapshots | Partial (IAM/VPC not in dedicated tables) | **B** | Guard offline reads | 0 (offline) | $0.00 | `finops-dev` expired | Allow persisted snapshot reads when `refresh=false` |
| AWS | Actual expenditure (account) | No | 0 | — | — | USD | No | `billing_usage_records` | — | Empty | **E** | CE account ingestion | 1–2 | $0.01–$0.02 | `finops-dev` expired + approval | Scope in U6.3F.2 if approved |
| AWS | AI expenditure | Yes | 52 (26 unique) | 2026-09-01 | 2026-10-01 | USD | Yes | `aws_ai_billing_snapshots` | Cost Explorer SDK | Complete (Sept 2026; `0` in Oct–Dec) | **A** | Deduplicate monthly vs daily grain | 0 | $0.00 | Grain overlap (`2x` sum risk) | Add grain selector in `_load_billing_summary` |
| AWS | Billed token quantities | Yes | 52 (26 unique) | 2026-09-01 | 2026-10-01 | tokens (`1M tokens`) | Yes | `aws_ai_billing_snapshots` | Cost Explorer SDK | Complete (`55,619,819`) | **A** | Grain dedup | 0 | $0.00 | Grain overlap | Same as above |
| AWS | Operational input tokens | Yes | 9 | 2026-09-18 | 2026-09-19 | tokens | Yes | `aws_ai_metric_datapoints` | CloudWatch `AWS/Bedrock` | Partial (`us-east-1` only; `90,070`) | **A** | None | 0 | $0.00 | None | Keep separated from billing |
| AWS | Operational output tokens | Yes | 9 | 2026-09-18 | 2026-09-19 | tokens | Yes | `aws_ai_metric_datapoints` | CloudWatch `AWS/Bedrock` | Partial (`520,694`) | **A** | None | 0 | $0.00 | None | Keep separated from billing |
| AWS | Cache tokens (operational) | Yes | 10 | 2026-09-18 | 2026-09-19 | tokens | Yes | `aws_ai_metric_datapoints` | CloudWatch `AWS/Bedrock` | Partial (`46.76M` read, `1.46M` write) | **A** | None | 0 | $0.00 | None | Keep separated from billing |
| AWS | Requests (`Invocations`) | Yes | 9 | 2026-09-18 | 2026-09-19 | count | Yes | `aws_ai_metric_datapoints` | CloudWatch `AWS/Bedrock` | Partial (`624`) | **A** | None | 0 | $0.00 | None | Keep separated |
| AWS | Latency (`InvocationLatency`) | Yes | 9 | 2026-09-18 | 2026-09-19 | ms | Yes | `aws_ai_metric_datapoints` | CloudWatch `AWS/Bedrock` | Partial | **A** | None | 0 | $0.00 | None | Keep separated |
| AWS | Errors | No | 0 | — | — | count | No | `aws_ai_metric_datapoints` | — | Not observed | **E** | Bounded CW query | 1 | <$0.001 | `finops-dev` expired | Optional |
| AWS | Model portfolio | Yes | 7 billed | 2026-09-01 | 2026-10-01 | USD/tokens | Yes | `aws_ai_billing_snapshots` | Cost Explorer SDK | Complete | **A** | Grain dedup | 0 | $0.00 | None | Keep historical models distinct from catalog |
| AWS | Pricing | Partial | 5 catalog | 2026-12-01 | 2026-12-01 | USD/1M | Yes | `AWS_BEDROCK_PRICING_CATALOG` + effective rates | Official + derived | `0/7` official for Sept models | **A** | Fix `pricing_service.py` `MaxResults=1` | 0 | $0.00 | Newer models unpriced in Price List | Replace `MaxResults=1` bug |
| AWS | Historical recommendations | Yes | 1 set | 2026-12-03 | 2026-12-03 | USD | Yes | `aws_ai_recommendation_sets` | Groq `gpt-oss-120b` | Complete for Sept 2026 | **A** | None | 0 | $0.00 | None | Preserve cached set |
| Azure | Actual expenditure | No | 0 | — | — | USD | No | `billing_usage_records` | — | Empty | **F** | Azure CM adapter | 1–2 | $0.00 | HTTP 429 throttling | Respect Retry-After & approval |
| Azure | AI expenditure / tokens | No | 0 | — | — | — | No | `monitoring_service.py` | — | `0` AI resources | **G/F** | CM billing-first recovery | 1 | $0.00 | No AI resources + 429 | Remove GPT-4o baseline heuristic |
| Databricks | Job history | Yes | 9 / 20 / 6 | 2026-11-11 | 2026-11-12 | runs/ms | Yes | `databricks_job_*` | Databricks SDK | Partial | **A** | Fix `databricks_aws_cli_profile` | 0 | $0.00 | `Settings` missing attr | Fix `config.py` in U6.5 |
| Databricks | DBUs & cost | No | 0 | — | — | DBU/USD | No | `databricks_dbu_usage_records` | — | `approval_required` | **F** | Approved SQL warehouse sync | 1+ SQL | Warehouse compute | Approval + SQL warehouse stopped | Keep `0` until approved |
| Databricks | Historical recommendations | Yes | 18 | 2026-12-01 | 2026-12-03 | — | Yes | `databricks_optimization_recommendations` | Deterministic + Groq | Available | **A** | None | 0 | $0.00 | None | Preserve |
| GCP | Actual expenditure / AI | No | 0 | — | — | — | No | `billing_usage_records` | — | Empty | **E** | BigQuery/Billing ingestion | 1+ | BQ scan | No BQ export configured | Defer to GCP phase |

---

## 7. Simulated & Unsupported Production Code Audit

| File & Line | Code Pattern | Classification |
| :--- | :--- | :--- |
| `backend/src/cloud_recommender/services/monitoring/monitoring_service.py:342` | `total_ops = max(error_count + 500, 1000)` | **Synthetic or simulated production data** |
| `backend/src/cloud_recommender/services/monitoring/monitoring_service.py:795` | `summary = "Intermittent HTTP 504 Gateway Timeouts observed."` | **Unsupported assumption** |
| `backend/src/cloud_recommender/services/monitoring/monitoring_service.py:1175, 1294` | `math.sin(idx * 0.5) * 12.0` / `base_cpu + math.sin(idx * 0.7) * 20.0` | **Synthetic or simulated production data** |
| `backend/src/cloud_recommender/services/monitoring/monitoring_service.py:1556, 2039, 2153, 2185, 2200, 2415, 2609, 2621` | Hardcoded `"gpt-4o"` / `"gpt-4o-mini"` rates & `60/30/10` token split | **Unsupported assumption** |
| `backend/src/cloud_recommender/services/aws/pricing_service.py:270` | `"MaxResults": 1` (arbitrary first product returned by AWS Price List) | **Unsupported assumption** |

---

## 8. Recommended `U6.3F.2` Scope & API Cost Plan

1. **Zero-Cost Immediate Fixes (No Cloud Calls):**
   - Deduplicate `MONTHLY` vs `DAILY` grains in `aws_ai_billing_snapshots` (`token_finops_service.py`) so `$67.956745` (`55,619,819` tokens) is never double-counted to `$135.913490`.
   - Allow read-only persisted AWS infrastructure & monitoring snapshot endpoints (`aws.py`) to serve PostgreSQL data when `refresh=false` even when `finops-dev` login session is expired.
   - Remove/replace simulated `math.sin` time-series, `max(error_count + 500, 1000)`, hardcoded `gpt-4o` rates (`monitoring_service.py`), and `MaxResults=1` (`pricing_service.py`) with `NULL` / `unavailable` when no real datapoints exist.
   - Define `databricks_aws_cli_profile` in `core/config.py` (`Settings`).
   - Create `docs/FinOps_Cloud_API_Cost_Register.xlsx` (or structured register) once approved.
2. **Deferred Paid Provider Calls (Approval Required Later):**
   - **AWS Account-Level Cost Explorer (`ce:GetCostAndUsage`):** `1`–`2` calls (`$0.01`–`$0.02` USD) after `aws login --profile finops-dev`.
   - **Azure Cost Management (`ActualCost`):** `1` call (`$0.00` USD, subject to `Retry-After` / HTTP 429 cooldown).
   - **Databricks `system.billing.usage`:** Requires explicit SQL warehouse approval.

