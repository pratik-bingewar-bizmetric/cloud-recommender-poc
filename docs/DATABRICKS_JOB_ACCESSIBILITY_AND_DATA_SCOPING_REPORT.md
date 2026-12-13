# Databricks Job Accessibility & Data Scoping Report

> **Date:** 1 December 2026  
> **Scope:** Investigation & Backend/Frontend Fixes for Multi-Job Accessibility and Job-Scoped APIs

---

## 1. Root Cause Analysis: Why Only Two Sources Were Accessible vs Nine Discovered Jobs

- **Complete Job Inventory (`9` Jobs, `20` Tasks):** All 9 jobs in `databricks-finops-dev` (`2250283018608626`) are discovered via `jobs.list` and persisted in PostgreSQL (`databricks_job_snapshots` & `databricks_job_tasks`).
- **Source Coverage (`2/20` Tasks, `1/9` Jobs):** Only 2 job-associated notebooks (`nb_getIngestionControlDetail`, `nb_load_bronze` in `jb_petro_frameworkLoad`) are accessible via `/api/2.0/workspace/export`. The remaining 18 task references are either user-scoped paths returning `RESOURCE_DOES_NOT_EXIST` (15 tasks) or `python_wheel_task` artifacts (`dev_spaceflight_pandas`, 3 tasks).
- **Resolution:**
  - The job inventory and `DatabricksJobDetailsModal` are populated strictly from the complete authorized job inventory—never gated on source accessibility.
  - Every discovered job opens all 6 tabs independently; missing source code or billing telemetry degrades gracefully per tab without blocking overview, compute configuration, or deterministic optimization.

---

## 2. Backend Job-Scoped API Extensions

- `GET /api/v1/databricks/connections/{connection_id}/compute-performance?job_id=...` — filters snapshots & utilization observations to `job_id` and reconciles `unknown_compute_count` + `unique_physical_compute_count`.
- `GET /api/v1/databricks/connections/{connection_id}/cost-analysis?job_id=...` — filters cost attributions to `job_id` and never returns workspace-wide totals as job cost.
- `GET /api/v1/databricks/connections/{connection_id}/optimization-recommendations?job_id=...` — filters assessments and recommendations to `job_id` (excluding workspace-wide `job_id is None` governance items).
- `GET /api/v1/databricks/connections/{connection_id}/optimization-roadmap?job_id=...` — filters roadmap items to `job_id` and returns the 4 job-scoped phases (`immediate_improvements`, `medium_effort_improvements`, `strategic_improvements`, `access_dependent_investigations`).
- `POST /api/v1/databricks/connections/{connection_id}/jobs/{job_id}/optimize` — coordinates deterministic generation and optional approval-gated Mode A AI enrichment strictly for `job_id`.

