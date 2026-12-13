# Databricks D0–D5 (+ D6 Persisted) Live Functional & Browser Acceptance Report

> **Date:** 1 December 2026  
> **Target Workspace:** AWS Databricks FinOps (`connection_id: databricks-finops-dev`, `workspace_id: 2250283018608626`, `https://dbc-8e061b63-c3bf.cloud.databricks.com`)  
> **Backend:** `http://127.0.0.1:8000` (FastAPI + PostgreSQL `cloud_recommender` at Alembic `2026_12_01_0008`)  
> **Frontend:** `http://localhost:3000` (Next.js 14.2.35 production build)

---

## 1. Live REST & PostgreSQL Persistence Verification (PASS)

| Phase | Endpoint Verified | Live Observed Output | Status |
| :--- | :--- | :--- | :---: |
| **D0–D2** | `GET /api/v1/databricks/connections` | 3 configured connections (`databricks-azure-dev`, `databricks-azure-prod`, `databricks-finops-dev`) | **PASS** |
| **D3** | `GET /api/v1/databricks/connections/databricks-finops-dev/jobs-intelligence` | `total_jobs: 9`, `data_source: "persisted_postgresql"` | **PASS** |
| **D4** | `GET /api/v1/databricks/connections/databricks-finops-dev/source-intelligence` | `discovered_source_references: 20`, `accessible_source_references: 2` (job-associated), standalone sample isolated | **PASS** |
| **D5** | `GET /api/v1/databricks/connections/databricks-finops-dev/compute-performance` | `total_compute_snapshots: 21`, `telemetry_coverage: "UNAVAILABLE_NO_PERMISSION"` | **PASS** |
| **D5** | `GET /api/v1/databricks/connections/databricks-finops-dev/cost-analysis` | `billing_coverage: "UNAVAILABLE_NO_PERMISSION"` (zero SQL executed; warehouse remains `STOPPED`) | **PASS** |
| **D6** | `POST /api/v1/databricks/connections/databricks-finops-dev/optimization-recommendations/generate` & `GET` | `analysis_status: "ready"`, `total_recommendations: 18` (deterministic), `jobs_assessed: 9` (`8 Medium`, `1 Large`), `standalone_samples_excluded: 1`, `estimated_monthly_savings_usd: null`, persisted reload `data_source: "persisted"` | **PASS** |

---

## 2. Browser Acceptance Status (BLOCKED ON CHROME DEVTOOLS REMOTE DEBUGGING)

- **Frontend Server:** Confirmed serving HTTP `200` on `http://localhost:3000`.
- **Browser Automation (`chrome_devtools` MCP):** Blocked because Chrome remote debugging (`DevToolsActivePort` at `C:\Users\pratik.bingewar\AppData\Local\Google\Chrome\User Data\DevToolsActivePort`) was not enabled in the user's running Chrome session (`ENOENT`).
- **Pending Manual/Re-run Action:** Enable Chrome remote debugging at `chrome://inspect/#remote-debugging` (or open `http://localhost:3000` directly in Chrome/Edge) to complete interactive screenshot capture across Jobs, Source Intelligence, Compute Performance, Cost Analysis, and AI Optimization tabs.
- **Unverified Environments:** Azure Databricks live workspace (`642006393507276`) and AWS U5 browser parity remain pending external credentials/browser verification.

