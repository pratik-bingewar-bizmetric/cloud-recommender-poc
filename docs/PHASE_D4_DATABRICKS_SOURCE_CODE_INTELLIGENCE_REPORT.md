# Phase D4 — Databricks Source Code Intelligence & D3 Corrective Acceptance Report

> **Date:** 1 December 2026  
> **Status:** Implementation, Automated Tests, PostgreSQL Persistence & Live Partial Source Analysis Verified  
> **Repository:** `cloud-recommender-poc`  
> **Branch:** `feature/unified-multicloud-platform` (Baseline: `3460fda`)  
> **Target Workspace:** AWS Databricks FinOps (`2250283018608626`, `https://dbc-8e061b63-c3bf.cloud.databricks.com`)

---

## 1. Executive Summary

Phase D4 delivers **Databricks Source Code Intelligence** along with full **D3 Corrective Acceptance** (durable PostgreSQL persistence, explicit historical execution coverage, compute/Spot policy inspection, preliminary complexity labeling, and removal of unconditional financial savings percentages).

### Key Outcomes
1. **D3 Corrective Acceptance Completed:**
   - **Durable PostgreSQL Persistence:** Created 6 new SQLAlchemy ORM models and Alembic migration `2026_12_01_0006_databricks_job_and_source_intelligence.py` (`databricks_job_snapshots`, `databricks_job_tasks`, `databricks_job_runs`, `databricks_ingestion_checkpoints`, `databricks_source_records`, `databricks_source_findings`). Applied `alembic upgrade head` to PostgreSQL (`cloud_recommender`). Verified idempotent upserts (repeated refresh leaves exact row counts: `9` job snapshots, `20` tasks, `6` runs, `21` source records, `7` findings).
   - **Historical Execution Coverage Audited Across All 9 Jobs:**
     - `rsmigration` (`58151609162413`): `AVAILABLE` — `6` historical runs (`4` `SUCCESS`, `2` `FAILED`, `66.7%` success rate, `101.09s` mean duration across all 6 runs vs `73.58s` on the D1 5-run sample because the oldest run `17636756915264` took `238.64s`).
     - Remaining `8` jobs: `EMPTY_CONFIRMED` — successfully queried `client.jobs.list_runs()`, no visible runs returned within the verified query scope (does not prove they never executed outside retention or under another identity).
   - **Compute & Spot Policy Accuracy:**
     - `rsmigration`: `SERVERLESS` (`env_key=Default`), `SpotPolicy.NOT_APPLICABLE`, `is_spot_eligible=False`.
     - `dev_spaceflight_pandas` & 3 MLOps `model-training` jobs: `AUTOMATED_JOB_COMPUTE`, `SpotPolicy.SPOT_WITH_FALLBACK` already active (`is_spot_eligible=False`).
     - `jb_petro_frameworkLoad`: `for_each_task:notebook_task` unwrapped cleanly.
   - **Financial Assumptions Corrected:** Removed unconditional `30-50% DBU waste` claims from code and roadmap.
   - **Separated Persisted GET vs Manual Refresh:** `GET` endpoints load persisted PostgreSQL snapshots without triggering live APIs; `POST .../refresh` performs authorized live ingestion + persistence.

2. **Phase D4 Source Code Intelligence Delivered:**
   - **Live Job-Associated Source Coverage (9 jobs / 20 tasks):**
     - `2` tasks **genuinely job-associated & `SOURCE_ACCESSIBLE`** (both in `jb_petro_frameworkLoad`):
       - `tsk_getIngestionControlDetail` (`/Workspace/Shared/Petro_Framework_dbx/nb_getIngestionControlDetail`, `11,011` bytes, `python`, SHA-256 `5941898812e9366d...`, `1` finding: `PY_COLLECT` at line 241).
       - `Loading_Bronze` via `for_each_task` (`/Workspace/Shared/Petro Demo/Notebooks/transformation/nb_load_bronze`, `3,648` bytes, `python`, SHA-256 `a35fdbd7bd13f473...`, `2` findings: `PY_UNNECESSARY_SORT` at line 100, `PY_FULL_RELOAD_WRITE` at line 119).
     - `15` tasks classified `SOURCE_NOT_FOUND` (user-scoped paths under `/Workspace/Users/jatin.sukheja@bizmetric.com/...` and `/Workspace/Users/madhivarman.allu@bizmetric.com/.bundle/...`; `RESOURCE_DOES_NOT_EXIST` is not conclusive proof of insufficient permissions and may reflect missing, moved, or inaccessible paths).
     - `3` tasks classified `SOURCE_TYPE_UNSUPPORTED` (`dev_spaceflight_pandas` compiled `python_wheel_task`).
     - `0` tasks classified `SOURCE_RESTRICTED` or `SOURCE_UNAVAILABLE`.
     - **Task-level source coverage:** `2 / 20` tasks (`10.0%`), `3` job-associated findings, `job_level_source_status = PARTIAL`.
     - **Job-level source coverage:** `1 / 9` jobs (`11.1%`, `jb_petro_frameworkLoad`).
     - **Git & Revision Tracking:** Inspected `git_source` on all 9 jobs (`None` on all 9); historical run source revision tracking remains unverified (`historical_revision_availability=False`).
   - **Standalone Validation Sample (Unassociated):** `/Shared/Petro_Framework_dbx/nb_load_silver` (`22,119` bytes, SHA-256 `97fe8a031a3dc8ce...`, `4` standalone validation findings: `PY_COLLECT` line 390, `PY_UNNECESSARY_SORT` lines 443 & 600, `PY_FULL_RELOAD_WRITE` line 490) — explicitly labeled `is_standalone_validation_sample=True` and kept separate from the `3` job-associated findings.

---

## 2. Modified & Created Files

| File | Purpose |
| :--- | :--- |
| `backend/src/cloud_recommender/db/models.py` | Added 6 ORM models for D3 & D4 persistence |
| `backend/alembic/versions/2026_12_01_0006_databricks_job_and_source_intelligence.py` | Alembic migration creating all 6 tables & unique constraints |
| `backend/src/cloud_recommender/schemas/databricks_jobs.py` | Added `HistoryCoverageStatus`, `ComputeType`, `SpotPolicy`, `preliminary_classification`, `data_source`, `persistence_verified` |
| `backend/src/cloud_recommender/schemas/databricks_source.py` | Full D4 schemas (`SourceAccessStatus`, `SourceRecord`, `SourceFinding`, `SourceComplexityMetrics`, `SourceDependencies`, `SourceIntelligenceResponse`) |
| `backend/src/cloud_recommender/services/databricks/job_intelligence_service.py` | Compute/Spot inspection, `for_each_task` unwrapping, explicit `HistoryCoverageStatus`, removed hardcoded savings % |
| `backend/src/cloud_recommender/services/databricks/source_analyzer.py` | Non-executing AST + SQL static analyzer, notebook cell/magic parser, secret redaction, false-positive safeguards |
| `backend/src/cloud_recommender/services/databricks/source_intelligence_service.py` | Bounded-concurrency job-associated source retrieval, path normalization, error classification |
| `backend/src/cloud_recommender/services/databricks/persistence_service.py` | Idempotent PostgreSQL upserts & persisted loaders for D3 & D4 |
| `backend/src/cloud_recommender/services/databricks/workspace_service.py` | Separated persisted `GET` from `POST` refresh for D3 & D4 |
| `backend/src/cloud_recommender/api/routes/databricks.py` | Added `/jobs-intelligence/refresh`, `/jobs/{job_id}`, `/jobs/{job_id}/runs/{run_id}`, `/source-intelligence`, `/source-intelligence/refresh`, `/jobs/{job_id}/source`, `/source-intelligence/findings` |
| `frontend/src/types/navigation.ts`, `frontend/src/types/index.ts`, `frontend/src/lib/api.ts` | Added D4 TypeScript contracts & API client functions |
| `frontend/src/components/DatabricksWorkspaceDetailView.tsx` | Added **Source Code Intelligence** module, overview cards, job/task filter, finding detail drawer, and navigation from Jobs |
| `backend/tests/test_phase_d4_source_intelligence.py` | 7 unit, security, AST/SQL, Spot, and live PostgreSQL idempotency tests |

---

## 3. Static Analysis Rule Inventory (`d4-v1`)

- **Python / PySpark AST Rules:** `PY_COLLECT`, `PY_TO_PANDAS`, `PY_ACTION_IN_LOOP`, `PY_UDF_USAGE`, `PY_CARTESIAN_JOIN`, `PY_REPARTITION_SHUFFLE`, `PY_COALESCE_SINGLE_PARTITION`, `PY_UNNECESSARY_SORT`, `PY_CACHE_WITHOUT_UNPERSIST`, `PY_REPEATED_TABLE_READ`, `PY_FULL_RELOAD_WRITE`.
- **SQL Rules:** `SQL_SELECT_STAR`, `SQL_CARTESIAN_JOIN`, `SQL_UNNECESSARY_DISTINCT`, `SQL_EXPENSIVE_SORT`, `SQL_REPEATED_TABLE_SCAN`, `SQL_FULL_RELOAD`.

---

## 4. Verification Results

| Check | Command | Result |
| :--- | :--- | :--- |
| **Alembic Migration** | `alembic upgrade head` | **PASSED** (`2026_11_16_0005 -> 2026_12_01_0006`) |
| **Backend Lint & Format** | `ruff check backend/; ruff format --check backend/` | **PASSED** (0 errors, 234 files formatted) |
| **D2 + D3 + D4 + U4 Tests** | `pytest test_phase_d2... test_phase_d3... test_phase_d4... test_phase_u4...` | **29 PASSED** in 100.42s (mocked + live + PostgreSQL idempotency) |
| **HTTP API Verification** | `httpx.AsyncClient(app=app)` | **200 OK** on `/jobs-intelligence`, `/jobs/{id}`, `/source-intelligence`, `/jobs/{id}/source`, `/source-intelligence/findings` |
| **Frontend Lint & Types** | `npm --prefix frontend run lint; npm --prefix frontend run typecheck` | **PASSED** (0 errors, 0 warnings) |
| **Frontend Build** | `npm --prefix frontend run build` | **PASSED** |

---

## 5. Security, Rollback & 4 Dec MVP Impact

- **Security:** Zero code execution (`ast.parse` only), secret redaction before persistence, zero unapproved external AI calls, zero cluster/warehouse startup.
- **Rollback:** `alembic downgrade 2026_11_16_0005` drops D3/D4 tables and deletes all collected D3/D4 data (never execute destructive rollback without explicit approval).
- **4 Dec MVP Impact:** On track. 2 job-associated notebooks (`1/9` jobs, `2/20` tasks) and all 9 job/compute configurations provide immediate evidence for D6 recommendations; AWS U5 runtime acceptance and Azure Databricks live parity remain pending.

