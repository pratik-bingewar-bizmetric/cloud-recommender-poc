# U6.5B — Live Functional Acceptance Report

**Date:** 2026-12-04  
**Branch:** `feature/unified-multicloud-platform`  
**Status:** **CONDITIONAL GO** (AWS + AWS Databricks Jobs/Serving + Azure Databricks Metadata **GO**; Azure Databricks SQL Billing & AWS `system.*` **HOLD / PENDING**)

---

## 1. End-to-End Verification Summary (DB -> Backend API -> Frontend)

| Provider / Workspace | Actual Data Visibility | Status | Blockers / Notes |
| :--- | :--- | :--- | :--- |
| **AWS (`435305479688`)** | `48` resources; `$67.956745` Sept spend, `55,619,819` tokens, `7` models, `624` CW invocations, `4` Groq + `7` deterministic recs; `error_rate=None`, `cpu=[]` | **WORKING** | Live workload telemetry (`bedrock_invocation_delivery`) remains **BLOCKED** without separate workload identity |
| **AWS Databricks (`2250283018608626`, `aws-databricks-finops`)** | `10` job records (`52` runs: `46` archived + `6` active), `55` `READY` serving endpoints, warehouse `49b83e4b7b4b75f2` `STOPPED` | **PARTIAL** | 5 `system.*` schemas (`billing`, `compute`, `lakeflow`, `query`, `access`) **BLOCKED** (`USE SCHEMA` `PERMISSION_DENIED`) |
| **Azure Databricks (`642006393507276`, `azure-databricks-finops`)** | `27` serving endpoints, `0` jobs/runs/clusters, warehouse `05ed10a52697a344` `RUNNING` (2X-Small Serverless, `5m` auto-stop); all 15 `system.*` tables visible via UC REST | **PARTIAL / PENDING** | SQL verification plan (`0.05 DBU` marginal / `0.3333 DBU` idle-tail) **PENDING** explicit human approval |
| **Azure (`f718c261-...`, `9636348b-...`)** | `18` resources in monitoring overview, `error_rate=None`, `cpu=[]` | **PARTIAL** | `0` live Cost Management rows (HTTP 429 / no native AI resources) |
| **GCP (`cloud-recommender-pricing-dev`)** | `39` resources in monitoring overview, `error_rate=None`, `cpu=[]` | **PARTIAL** | `0` billing rows persisted |
| **Azure Databricks Prod (`7405608085231210`)** | Registered in workspace registry (`azure-prod`) | **NOT VERIFIED** | No live credentials in local dev |

---

## 2. Defects Found & Fixed During Live Acceptance
1. **Stale Backend Process on Port 8000:** Port `8000` was serving pre-U6.5 code (`databricks-azure-dev` still reported `azure-dev` instead of `azure-databricks-finops` and lacked `/system-tables/verification-plan`). Restarted `uvicorn` on `127.0.0.1:8000` and verified `databricks-azure-dev -> azure-databricks-finops` live.

---

## 3. Charges & Test Results
- **Charges Incurred:** **$0.00** (zero paid SQL, zero warehouse startups, zero model inference, zero Groq API calls).
- **Backend Tests & Lint:** `24` Databricks tests passed (`d2`, `d3`, `d5`, `d6`); `ruff check` passed.
- **Frontend Checks:** `tsc --noEmit` (0 errors), `next lint` (0 warnings/errors), `24` unit test suites passed.
- **Browser (`1440x900` System Chrome):** Loaded `http://localhost:3000` with `0` console errors and `0` HTTP 5xx; verified AWS Token Economics (`$67.96`, `55.62M`, `awsHeroRecs: true`).

