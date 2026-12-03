# Phase D9.2 — Real Workload Integration Report

> **Date:** 2 December 2026  
> **Repository:** `cloud-recommender-poc` (`feature/unified-multicloud-platform`)

---

## 1. Root Cause of Zero Persisted Workloads (Phase D9.1)

1. **Unlinked Organization Databricks Connection:** The 9 real AWS Databricks jobs (`2250283018608626`), 20 tasks, 21 source records, 21 compute snapshots, and 18 recommendations are persisted under `connection_id="databricks-finops-dev"` and `tenant_id="default"`. `UnifiedWorkloadOptimizationService.list_workloads()` previously queried only user-owned UUIDs from `cloud_connections`, excluding organization-configured `DatabricksWorkspaceService().list_connections()` entries.
2. **Source Status & Column Parity:** `DatabricksSourceRecordModel` stores `"SOURCE_ACCESSIBLE"` (not `"ACCESSIBLE"`), and `DatabricksJobRunModel` / `DatabricksOptimizationRecommendationModel` use `run_duration_seconds`, `confidence_score`, `problem_statement`, `proposed_change`, `evidence_summary`, `risks_and_tradeoffs_json`, `validation_steps_json`, and `rollback_plan`.

## 2. Live Integration Results After Fix

- **`GET /api/v1/workload-optimization/workloads`:** **200 OK** — **9/9 AWS Databricks jobs** returned (`owners_resolved_count: 9/9`).
- **`jb_petro_frameworkLoad` (`708312004108517`):**
  - `GET .../workloads/708312004108517`: **200 OK** (1 deterministic recommendation).
  - `GET .../permissions`: **200 OK** (`available: [workload_metadata, source_code, compute_metrics]`, `restricted: [cost_attribution]`, `unavailable: [execution_history]`).
  - `GET .../owner`: **200 OK** (`omkar.masal@bizmetric.com`, `resolution_source: databricks_job_creator`).
- **Source Classification Integrity:**
  - `jb_petro_frameworkLoad`: `ACCESS_GRANTED` (2 job-associated notebooks).
  - `[dev madhivarman_allu] dev_spaceflight_pandas`: `SOURCE_TYPE_UNSUPPORTED` (Python wheel task).
  - Remaining 7 jobs: `SOURCE_NOT_FOUND` (not falsely marked `ACCESS_DENIED`).

