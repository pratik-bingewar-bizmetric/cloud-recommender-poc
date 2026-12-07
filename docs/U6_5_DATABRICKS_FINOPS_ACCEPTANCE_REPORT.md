# U6.5 — Databricks FinOps Integration Acceptance Report

**Date:** 2026-12-04  
**Branch:** `feature/unified-multicloud-platform`  
**Workspace:** `2250283018608626` (`aws-databricks-finops` CLI OAuth; `finops-dev` and `azure-dev` confirmed invalid)  
**Warehouse:** `49b83e4b7b4b75f2` (`Serverless Starter Warehouse`, `STOPPED` — never started)

---

## 1. Root Cause & Recovered Data
- **Why only 6 runs were previously persisted:** `DatabricksJobIntelligenceService` only queried `jobs.list_runs(job_id=...)` per currently visible job definition (`9` jobs) with `limit=10`. The remaining **46** historical runs belong to deleted/archived job ID `910045837203724` (`rsmigration`), while active `rsmigration` (`58151609162413`) holds **6** runs.
- **Fix implemented:**
  - `backend/src/cloud_recommender/services/databricks/job_intelligence_service.py`: added workspace-wide `client.jobs.list_runs(expand_tasks=True)` ingestion, extracted `_parse_run_summary`, capped per-page SDK `limit` at `min(limit, 25)` (avoiding `Invalid limit 100`), raised default `runs_limit_per_job=100`, and synthesized archived `JobInventoryItem` records (`lifecycle_status: deleted_or_archived`) so all **52** historical runs are preserved and persisted.
  - `backend/src/cloud_recommender/services/databricks/workspace_service.py` & `backend/src/cloud_recommender/api/routes/databricks.py`: raised `runs_limit` query/default from `10` (`le=50`) to `100` (`le=500`).
- **Actual Persisted & API-Verified Counts:**
  - **Jobs:** `10` job records (`9` active definitions + `1` archived parent `910045837203724`).
  - **Historical Runs:** `52` unique runs (`46` on `910045837203724` + `6` on `58151609162413`), `27` succeeded, `23` failed, `2` canceled.
  - **Model Serving Endpoints:** `55` discovered endpoints (`55` `READY`), classified into `Chat`, `Embedding`, and `SystemOne`, with explicit guardrail that `READY` is deployment state (not active usage).
  - **SQL Warehouse:** `49b83e4b7b4b75f2` (`STOPPED`).

## 2. Financial Correctness & Permission Blockers
- **Blocked Schemas:** `system.billing`, `system.compute`, `system.lakeflow`, `system.query`, `system.access` — `PERMISSION_DENIED` (`USE SCHEMA` missing).
- **UI & API Guardrails (`DatabricksWorkspaceDetailView.tsx`):**
  - `Recorded DBUs` and `Catalog Est. Cost` display `NULL` with exact `system.billing.usage` / `system.billing.list_prices` `USE SCHEMA` blocker notes.
  - Model Serving table displays `NULL` when scale metadata is absent and never treats `READY` as token consumption.
  - Jobs tab surfaces aggregate run count, succeeded/failed/canceled counts, aggregate/failed duration, and task failure concentration.
  - Internal FinOps Groq usage (`recent_invocations`, `cache_hit` = `NULL` tokens) remains isolated in `DatabricksAiOptimizationSection.tsx`.

## 3. Verification
- **API Calls (Read-Only):** `GET /api/v1/databricks/connections/databricks-finops-dev/jobs-intelligence` (`jobs=10, total_runs=52`), `GET /api/v1/databricks/connections/databricks-finops-dev/discovery` (`serving_endpoints=55, warehouses=49b83e4b7b4b75f2:STOPPED`). **Zero paid operations, zero warehouse starts, zero inference, zero Groq calls.**
- **Backend Tests:** `test_phase_d3_job_intelligence.py` (`8 passed` including `test_orphan_historical_runs_preserved`), `test_phase_d2_databricks_auth.py` (`6 passed`), `test_phase_d5_compute_cost.py` (`3 passed`), `test_phase_d6_optimization.py` (`5 passed`); `ruff check` passed (0 errors).
- **Frontend Checks:** `tsc --noEmit` (0 errors), `next lint` (0 warnings/errors), `node test/run-all-tests.js` (**24 suites passed**).

