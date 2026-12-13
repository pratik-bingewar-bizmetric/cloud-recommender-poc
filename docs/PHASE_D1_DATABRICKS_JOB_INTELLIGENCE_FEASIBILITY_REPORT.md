# Phase D1 — Databricks Job Intelligence Technical Feasibility Report

> **Document Status:** Authoritative Technical Feasibility Reference  
> **Repository:** `cloud-recommender-poc`  
> **Branch:** `feature/unified-multicloud-platform`  
> **Date:** November 30, 2026  
> **Target Workspace:** AWS Databricks (Workspace ID: `2250283018608626`, Host: `https://dbc-8e061b63-c3bf.cloud.databricks.com`)

---

## 1. Executive Summary

Phase D1 evaluates the technical feasibility of **Databricks Job, Task, Source Code, and Execution Intelligence** on the AWS Databricks workspace using verified CLI operations and direct API capabilities.

### Key Feasibility Findings
1. **Core Feasibility Confirmed:**  
   Technical feasibility for Job and Task Discovery, Dependency Mapping, Run History Analysis, Task-level Duration and Metric Breakdown, and Stack Trace / Error Intelligence is **100% verified** using live API calls.
2. **Authorized Source Export Proven:**  
   Notebook export via Databricks Workspace API (`/api/2.0/workspace/export`) is verified (Python notebook `/Shared/Petro_Framework_dbx/nb_load_silver` exported successfully, 22,119 bytes).
3. **Application-Level Error Inspection Proven:**  
   Detailed task run output extraction via `/api/2.1/jobs/runs/get-output` successfully isolated runtime exceptions, line numbers, and application-level verification failure messages.
4. **Known Source Access Boundaries Documented:**  
   Export operations returned path-not-found / inaccessible for specific user-scoped notebooks (`/Workspace/Users/...`), establishing that the application must gracefully handle missing source code without failing job-level or configuration-level optimization.

---

## 2. Verified Live CLI & API Evidence

### 2.1 Workspace Identity & Entitlements
- **Databricks CLI Version:** 1.28.0
- **Valid Development Profile:** `aws-databricks-finops` (Interactive OAuth via Databricks CLI).
- **Invalid / Unrelated Profiles:** `finops-dev` (AWS CLI profile, invalid in Databricks context), `azure-dev` (Azure CLI profile).
- **Verified Entitlements:**
  - Workspace Access: `AVAILABLE`
  - Databricks SQL Access: `AVAILABLE`
  - Workspace Consume: `AVAILABLE`

### 2.2 Discovered Workload Jobs (9 Discovered)

| Job ID | Job Name | Complexity Signals | Architecture / Task Flow |
| :--- | :--- | :--- | :--- |
| `58151609162413` | `rsmigration` | Multi-task DAG | Bronze $\to$ Silver $\to$ Gold (Notebooks) |
| `708312004108517` | `jb_petro_frameworkLoad` | Batch Ingestion | Orchestrated data load |
| `25596827026299` | `[dev madhivarman_allu] dev_spaceflight_pandas` | Single Task | Python pandas pipeline |
| `441723498229389` | `test-dba_mlops-model-training-job` | MLOps Test | Training pipeline |
| `794156442331470` | `test-dba_mlops-batch-inference-job` | MLOps Test | Batch scoring pipeline |
| `530273853499058` | `prod-dba_mlops-batch-inference-job` | Production MLOps | Inference bundle |
| `891993169827019` | `prod-dba_mlops-model-training-job` | Production MLOps | Train $\to$ ModelValidation $\to$ ModelDeployment |
| `322842797505474` | `[dev madhivarman_allu] dev-dba_mlops-model-training-job` | Dev MLOps | Dev training pipeline |
| `971726299820047` | `[dev madhivarman_allu] dev-dba_mlops-batch-inference-job` | Dev MLOps | Dev scoring pipeline |

*Note: These 9 jobs represent observed discovery results. All production integrations must dynamically paginate through `/api/2.1/jobs/list`.*

---

## 3. Deep-Dive Workload & Task-Level Intelligence

### 3.1 Job Analysis: `rsmigration` (`58151609162413`)
- **Settings:** Environment version 6, `PERFORMANCE_OPTIMIZED`, `max_concurrent_runs: 1`, queue enabled.
- **Run Sample Analysis (5 Retrieved Runs):**
  - Run 1: 58.269s — `SUCCESS`
  - Run 2: 85.379s — `SUCCESS`
  - Run 3: 72.326s — `FAILED`
  - Run 4: 68.619s — `FAILED`
  - Run 5: 83.296s — `SUCCESS`
  - **Sample Success Rate:** 60.0% (3/5)
  - **Sample Mean Duration:** 73.58 seconds

### 3.2 Granular Task Execution Analysis (Parent Run `74064255635480`)
Parent total elapsed duration: `68.619s`.

```
[Bronze Task] (Run 130527869114083)
 ├─ Execution: 42s, Setup: 3s
 └─ Result: SUCCESS
      │
      ▼
[Silver Task] (Run 942096869854073)
 ├─ Execution: 19s, Setup: 2s
 └─ Result: FAILED (RuntimeError line 2445)
      │
      ▼
[Gold Task] (Run 305323923503143)
 ├─ Execution: 0s
 └─ Result: SKIPPED (Task not selected in partial run)
```

#### Key Architecture Lessons:
1. **Execution vs Run Duration:** Parent `execution_duration` can report `0` while child tasks report explicit measured seconds (`42s + 19s`). Systems must use `run_duration` for elapsed run time.
2. **Failure Attribution:** Gold was marked skipped because it was unselected in a partial run. Systems must never blindly attribute downstream skipped states solely to immediate parent failures without checking task-level reasons.

### 3.3 Stack Trace & Failure Intelligence
Extracted Silver task failure:
```
RuntimeError: Silver processing completed with 1 failed job(s). Check the processing report and audit table.
```
- **Nature of Error:** Controlled application-level error threshold check (raised when `failed_count > 0`), not a Spark driver crash or JVM out-of-memory.
- **Classification Requirement:** The intelligence engine must distinguish between:
  - Immediate exception (`RuntimeError`).
  - Underlying root cause (Data quality violation / row-level audit failure).
  - Recommended action (Inspect processing audit table, preserve pipeline exception handler).

---

## 4. Production MLOps Job Intelligence (`891993169827019`)

- **Name:** `prod-dba_mlops-model-training-job`
- **DAG Structure:** `Train` $\to$ `ModelValidation` $\to$ `ModelDeployment`
- **Compute Configuration:**
  - Cluster Mode: Shared job cluster
  - Instance Type: `i3.xlarge` (AWS storage-optimized)
  - Worker Sizing: Fixed 3 worker nodes
  - Spot Policy: Spot with on-demand fallback
  - Availability Zone: `us-east-1e`
  - Runtime: `15.3.x-cpu-ml-scala2.12`
  - Elastic Disk: Disabled
  - Deployment: Databricks Asset Bundle (DAB), `UI_LOCKED`

### Feasible Optimizations:
1. **Autoscaling Suitability:** Fixed 3 nodes for intermittent batch jobs may waste compute during validation/deployment phases.
2. **Instance Architecture:** Evaluating graviton (`r6gd`, `c6gd`) or newer generations (`i4i`) for price/performance.

---

## 5. Source Code Intelligence & Access Limitations

### 5.1 Proven Source Extraction Capability
- Discovered 6 notebooks under `/Shared/Petro_Framework_dbx/`.
- Successfully exported `/Shared/Petro_Framework_dbx/nb_load_silver` (Python source, 22,119 bytes).
- Proves authorized REST API source retrieval capability via Databricks Workspace Export.

### 5.2 Documented Access Limitations
- Notebook retrieval for user paths (e.g. `/Workspace/Users/...` or `/Users/...` for `rsmigration` and `prod-dba_mlops`) returned path-not-found / inaccessible.
- **Defensive Design:**
  - Missing source code must be treated as a standard non-fatal state (`source_status: "SOURCE_UNAVAILABLE"`).
  - Full configuration-level, DAG-level, and schedule-level optimization must remain 100% operational even when notebook source code is inaccessible.

---

## 6. Capability Feasibility Matrix

| Intelligence Area | Feasibility | Verified Implementation Path |
| :--- | :---: | :--- |
| **Workspace & Identity** | **100% Verified** | Databricks CLI OAuth / SDK with `aws-databricks-finops`. |
| **Job & Task Discovery** | **100% Verified** | `/api/2.1/jobs/list`, `/api/2.1/jobs/get`. |
| **DAG Dependency Mapping** | **100% Verified** | Parse `depends_on` task keys to construct acyclic graph. |
| **Execution History & Durations**| **100% Verified** | `/api/2.1/jobs/runs/list`, `/api/2.1/jobs/runs/get`. |
| **Task Failure Stack Traces** | **100% Verified** | `/api/2.1/jobs/runs/get-output`, ANSI sequence strip. |
| **Static Code Analysis** | **Feasible** | Parse exported Python/PySpark AST for Spark anti-patterns. |
| **System Tables Billing / SQL** | **Pending Verification** | Requires warehouse CAN USE & system table permissions. |
| **Cost & DBU Attribution** | **Feasible** | Correlate run durations with cluster instance types & DBU rates. |

---

## 7. Conclusion & Next Steps

Phase D1 confirms that **Databricks Job, Task, and Execution Intelligence is technically feasible and verified on the live AWS Databricks workspace**. 

The prerequisite next steps in the authorized sequence are:
1. Complete **Phase U4** (AWS Shared Backend Integration).
2. Complete **Phase U5** (Shared Monitoring UI Consolidation).
3. Proceed to **Phase D2** (Resolving backend Databricks `invalid_client` authentication using the verified `aws-databricks-finops` profile binding).

