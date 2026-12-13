# Databricks Source Access & IT Dependency Report

> **Date:** 1 December 2026  
> **Workspace:** AWS Databricks FinOps (`2250283018608626`, `https://dbc-8e061b63-c3bf.cloud.databricks.com`)  
> **Authenticated Identity:** `pratik.bingewar@bizmetric.com` (via `aws-databricks-finops` CLI OAuth)

---

## 1. Live Task Source Accessibility Summary (9 Jobs / 20 Tasks)

| Job ID | Job Name | Task Count | Accessible | Not Found / Inaccessible | Unsupported Artifact |
| :--- | :--- | :---: | :---: | :---: | :---: |
| `708312004108517` | `jb_petro_frameworkLoad` | 2 | **2** | 0 | 0 |
| `58151609162413` | `rsmigration` | 3 | 0 | **3** | 0 |
| `25596827026299` | `[dev madhivarman_allu] dev_spaceflight_pandas` | 3 | 0 | 0 | **3** (`python_wheel_task`) |
| `441723498229389` | `test-dba_mlops-model-training-job` | 3 | 0 | **3** | 0 |
| `794156442331470` | `test-dba_mlops-batch-inference-job` | 1 | 0 | **1** | 0 |
| `530273853499058` | `prod-dba_mlops-batch-inference-job` | 1 | 0 | **1** | 0 |
| `891993169827019` | `prod-dba_mlops-model-training-job` | 3 | 0 | **3** | 0 |
| `322842797505474` | `[dev madhivarman_allu] dev-dba_mlops-model-training-job` | 3 | 0 | **3** | 0 |
| `971726299820047` | `[dev madhivarman_allu] dev-dba_mlops-batch-inference-job` | 1 | 0 | **1** | 0 |
| **Total** | **9 Jobs** | **20** | **2 (10.0%)** | **15 (75.0%)** | **3 (15.0%)** |

---

## 2. Specific IT Dependencies Required for 100% Source Coverage

1. **User-Scoped Notebook Read Access (`CAN READ`):**
   - `/Workspace/Users/jatin.sukheja@bizmetric.com/rsmigration/{Bronze,Silver,Gold}` (3 tasks)
   - `/Workspace/Users/madhivarman.allu@bizmetric.com/.bundle/dba_mlops_usecase/{dev,test,prod}/...` (12 tasks)
   - *Note:* Databricks Workspace API returns `RESOURCE_DOES_NOT_EXIST` when the caller lacks `CAN READ` on another user's `/Workspace/Users/...` folder or DAB bundle path. Granting read-only workspace ACLs (`CAN READ`) to the FinOps service identity or migrating production DABs to `/Workspace/Shared/` will unlock static analysis for these 15 tasks.
2. **Wheel Artifact Repository Access (Optional / Future):**
   - `spaceflight_pandas` (`python_wheel_task`, 3 tasks) is a packaged wheel rather than a workspace notebook.

