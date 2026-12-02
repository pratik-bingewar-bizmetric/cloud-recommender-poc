# Databricks System Table Access & Least-Privilege Permission Matrix

> **Date:** 1 December 2026  
> **Workspace:** AWS Databricks FinOps (`2250283018608626`, `https://dbc-8e061b63-c3bf.cloud.databricks.com`)  
> **Verified Identity:** `pratik.bingewar@bizmetric.com` (via Unity Catalog REST API `tables.get`, zero SQL executed)

---

## 1. System Table Accessibility Matrix

| System Table | Exists in Catalog | `USE CATALOG` (`system`) | `USE SCHEMA` | `SELECT` | Live Observed Status |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `system.billing.usage` | Yes | Yes | **No** | **Unverified** *(blocked by missing `USE SCHEMA`)* | `PERMISSION_DENIED` (`does not have USE SCHEMA on Schema 'system.billing'`) |
| `system.billing.list_prices` | Yes | Yes | **No** | **Unverified** *(blocked by missing `USE SCHEMA`)* | `PERMISSION_DENIED` (`does not have USE SCHEMA on Schema 'system.billing'`) |
| `system.lakeflow.jobs` | Yes | Yes | **No** | **Unverified** *(blocked by missing `USE SCHEMA`)* | `PERMISSION_DENIED` (`does not have USE SCHEMA on Schema 'system.lakeflow'`) |
| `system.lakeflow.job_tasks` | Yes | Yes | **No** | **Unverified** *(blocked by missing `USE SCHEMA`)* | `PERMISSION_DENIED` (`does not have USE SCHEMA on Schema 'system.lakeflow'`) |
| `system.lakeflow.job_run_timeline` | Yes | Yes | **No** | **Unverified** *(blocked by missing `USE SCHEMA`)* | `PERMISSION_DENIED` (`does not have USE SCHEMA on Schema 'system.lakeflow'`) |
| `system.lakeflow.job_task_run_timeline` | Yes | Yes | **No** | **Unverified** *(blocked by missing `USE SCHEMA`)* | `PERMISSION_DENIED` (`does not have USE SCHEMA on Schema 'system.lakeflow'`) |
| `system.compute.clusters` | Yes | Yes | **No** | **Unverified** *(blocked by missing `USE SCHEMA`)* | `PERMISSION_DENIED` (`does not have USE SCHEMA on Schema 'system.compute'`) |
| `system.compute.node_types` | Yes | Yes | **No** | **Unverified** *(blocked by missing `USE SCHEMA`)* | `PERMISSION_DENIED` (`does not have USE SCHEMA on Schema 'system.compute'`) |
| `system.compute.node_timeline` | Yes | Yes | **No** | **Unverified** *(blocked by missing `USE SCHEMA`)* | `PERMISSION_DENIED` (`does not have USE SCHEMA on Schema 'system.compute'`) |

> **Diagnostic Note:** Because Unity Catalog checks `USE SCHEMA` prior to evaluating table-level `SELECT`, the absence of `USE SCHEMA` prevents independent verification of `SELECT` privileges via `tables.get`.

---

## 2. Least-Privilege IT Grant Request (No Blanket Admin Requested — Never Auto-Executed)

> **Zero-Execution Policy:** The FinOps platform **never executes `GRANT` statements automatically**. All privileges below are advisory requests for an authorized Databricks account/workspace administrator.

1. **System Table Privileges (Production Service Principal / Authorized FinOps Principal):**
   - `GRANT USE CATALOG ON CATALOG system TO <finops_principal>;`
   - `GRANT USE SCHEMA ON SCHEMA system.billing TO <finops_principal>;`
   - `GRANT SELECT ON TABLE system.billing.usage, system.billing.list_prices TO <finops_principal>;`
   - `GRANT USE SCHEMA ON SCHEMA system.compute TO <finops_principal>;`
   - `GRANT SELECT ON TABLE system.compute.clusters, system.compute.node_types, system.compute.node_timeline TO <finops_principal>;`
   - `GRANT USE SCHEMA ON SCHEMA system.lakeflow TO <finops_principal>;`
   - `GRANT SELECT ON TABLE system.lakeflow.jobs, system.lakeflow.job_tasks, system.lakeflow.job_run_timeline, system.lakeflow.job_task_run_timeline TO <finops_principal>;`
2. **SQL Warehouse Privilege:**
   - `CAN USE` on a designated Serverless/Pro SQL Warehouse (explicitly approved for bounded read-only queries).
3. **Phase D4 Unresolved Source References (after verifying object existence):**
   - `CAN READ` on the 15 user-scoped notebook/DAB paths under `/Workspace/Users/jatin.sukheja@bizmetric.com/rsmigration/...` and `/Workspace/Users/madhivarman.allu@bizmetric.com/.bundle/...`.
   - Read-only artifact/repo access for `spaceflight_pandas` (`python_wheel_task`, 3 tasks).
4. **Azure Databricks Live Verification:**
   - Valid `DATABRICKS_CLIENT_ID` / `DATABRICKS_CLIENT_SECRET` (or active `az login`) assigned to Azure Databricks workspace `642006393507276`.

