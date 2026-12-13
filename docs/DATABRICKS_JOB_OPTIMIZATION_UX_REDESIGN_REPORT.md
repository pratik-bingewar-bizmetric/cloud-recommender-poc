# Databricks Job Optimization — Enterprise UI/UX Redesign Report

> **Date:** 1 December 2026  
> **Scope:** Phase D8 Frontend Redesign & Functional Corrections (`Jobs & Workflows` -> `DatabricksJobDetailsModal` -> `Optimize Job with AI` -> `Roadmap`)  
> **Repository:** `cloud-recommender-poc` (`feature/unified-multicloud-platform`)

---

## 1. Key UX & Navigation Improvements

1. **Simplified Landing Page (`frontend/src/components/DatabricksWorkspaceDetailView.tsx`):**
   - Renamed heading from `Databricks Job & Task Execution Intelligence` to **`Jobs & Workflows`** with subtitle `Monitor job execution, compute efficiency and optimization opportunities.`
   - Removed `Phase D3 Active` badge, 3 oversized KPI cards (`Active Monitored Jobs`, `Sample Observation Window`, `Execution Boundary`), and the 5 separate top navigation buttons (`Source Intelligence`, `Compute Performance`, `Cost Analysis`, `AI Optimization`, `Roadmap`).
   - Replaced with a compact workspace summary bar (`Discovered jobs`, `Requiring attention`, `Last refreshed`, and read-only window tooltip) plus Search, Status filter, and Refresh controls.
2. **Enterprise Job Inventory Table:**
   - 8 clean columns: `Job name` (with secondary `job_id`), `Workload type` (`ETL Pipeline`, `Batch Processing`, `ML Training`, `ML Inference`, `Streaming`, `General Workflow`), `Tasks`, `Last execution status`, `Average duration`, `Complexity`, `Optimization status`, and `Actions` (`View Details`).
   - Eliminated inline row expansion; clicking any row (or pressing `Enter`/`Space` or clicking `View Details`) opens `DatabricksJobDetailsModal` while preserving search filters and scroll position.
3. **Zero AI Provider Branding & Zero Phase Labels in Job Workflow:**
   - Removed `Groq AI`, `GPT-OSS`, `Mode A/B`, `Generate Deterministic Recommendations`, and `Phase D3/D4/D5` labels from the job inspection workflow.
   - Consolidated optimization into a single **`Optimize Job with AI`** action with a contextual human-approval confirmation dialog (`showApprovalDialog`), 5-stage progress UI (`ANALYSIS_STAGES`) respecting `prefers-reduced-motion`, and a structured Executive/Engineering report.

---

## 2. Resolved Screenshot & Functional Defects

| Defect | Root Cause | Resolution |
| :--- | :--- | :--- |
| **Incorrect execution label (`Clean execution` with 0 runs)** | `DatabricksWorkspaceDetailView.tsx` defaulted empty `evidence_signals` to `"Clean execution"` | Replaced with explicit `No execution history` when `sample_runs_count === 0` or `HISTORY_UNAVAILABLE` |
| **Complexity mismatch (`rsmigration` Large vs Medium)** | D3 `job_intelligence` used a separate heuristic from D6 `d6-complexity-v1` | Reconciled `get_job_intelligence()` in `workspace_service.py` against canonical persisted D6 `DatabricksComplexityAssessmentModel` |
| **Compute count mismatch (`21` total vs `19` categorized)** | `ComputePerformanceResponse` omitted `UNKNOWN` compute snapshots | Added `unknown_compute_count` and `unique_physical_compute_count` in `compute_cost_service.py` so categories sum to `total_compute_snapshots` |
| **Source availability conflated** | `SourceIntelligence` collapsed distinct error states | Preserved distinct labels (`Available`, `Access required`, `Source not found`, `Source type not supported`, `Not analyzed`, `Temporarily unavailable`) |
| **AI provenance isolation** | Synthetic Groq validation test used `synth-groq-live-test` | Strictly isolated from `databricks-finops-dev` and cleaned up after execution |

---

## 3. Phase D9 Permission Intelligence & Access Request Integration

- Extended the `Overview` tab of `DatabricksJobDetailsModal.tsx` with **Permissions & Access Availability**, displaying available/restricted/unavailable capabilities, resolved approver, active request badges, **Recheck Access**, and **Request Access** (launching `AccessRequestModal.tsx`).

