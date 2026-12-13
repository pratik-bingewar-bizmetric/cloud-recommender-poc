# Phase D2 — Databricks Backend Authentication & AWS FinOps Delivery Report

> **Date:** 30 November 2026  
> **Status:** Completed & Verified  
> **Repository:** `cloud-recommender-poc`  
> **Branch:** `feature/unified-multicloud-platform` (Baseline: `3460fda`)  
> **Cloud Provider:** AWS Databricks FinOps (`dbc-8e061b63-c3bf.cloud.databricks.com`, Workspace ID `2250283018608626`)

---

## 1. Executive Summary

Phase D2 establishes permanent, secure, provider-isolated backend authentication for AWS Databricks using the official Databricks SDK (`WorkspaceClient`), while rectifying outstanding AWS monitoring maintenance items.

### Key Outcomes:
1. **Permanent AWS Databricks Backend Authentication:**
   - Authenticated against AWS Databricks workspace `2250283018608626` using dynamic Databricks CLI discovery and CLI OAuth profile `aws-databricks-finops`.
   - Verified live identity: `pratik.bingewar@bizmetric.com`.
   - Dynamic asset discovery executed: retrieved 171 total resources and **9 live jobs** dynamically without synthetic mock data or hardcoding.
2. **Provider Credential Separation & Ambient Collision Prevention:**
   - Eliminated Azure Service Principal ambient environment leakage (`DATABRICKS_CLIENT_ID` / `DATABRICKS_CLIENT_SECRET`) to AWS Databricks by passing an explicit `Config(host=..., profile=..., databricks_cli_path=..., auth_type="databricks-cli")` object to `WorkspaceClient`.
   - Enforced host-provider consistency: host mismatches (e.g. AWS provider with `azuredatabricks.net` or Azure provider with `cloud.databricks.com`) are rejected fail-closed.
3. **Outstanding AWS Maintenance Corrections:**
   - **Empty AWS Inventory:** Returns `null` (`None`) for observed monthly spend when resource inventory is empty, avoiding the false inference of zero historical expenditure.
   - **Bedrock Token Economics:** Uninstrumented accounts return `null` (`None`) for token counts and costs while preserving actionable setup guides.
   - **EBS Pricing:** Replaced flat `$0.08/GB` pricing with region- and volume-type-specific pricing (`gp3`, `gp2`, `io1`, `io2`, `st1`, `sc1`) with explicit assumptions.
   - **Demo Fixtures Guard:** Added fail-closed validation forbidding `ALLOW_DEMO_FIXTURES=true` when `APP_ENV=production`.

---

## 2. Technical Implementation Details

### 2.1 Databricks Authentication Engine (`backend/src/cloud_recommender/services/databricks/auth.py`)
- **Dynamic CLI Discovery (`find_databricks_cli_executable`):**
  Searches `settings.databricks_cli_path`, `PATH`, and standard platform directories (`~/.databricks/bin`, `~/bin`, `~/AppData/Local/Programs/Databricks`, `~/Downloads/databricks_cli_*/databricks.exe`). Discovered binary path: `C:\Users\pratik.bingewar\Downloads\databricks_cli_1.24.0_windows_amd64\databricks.exe`.
- **Strategy Hierarchy:**
  1. **AWS Databricks:** Explicitly forces `auth_type="databricks-cli"` and `profile="aws-databricks-finops"`. Ambient Azure SP environment variables cannot pollute the auth configuration.
  2. **Production Mode:** Requires valid Service Principal credentials; fails closed without falling back to interactive CLI logins.
  3. **Azure Dev Local:** Uses Azure CLI delegated tokens (`az login`).
  4. **Custom Profiles:** Supported with dynamic CLI execution.
- **Provider-Host Validation:**
  ```python
  if cloud_norm == "aws" and "azuredatabricks.net" in host_clean:
      raise DatabricksAuthError("Cloud provider mismatch: Cloud is 'aws' but host is azuredatabricks.net")
  if cloud_norm == "azure" and "cloud.databricks.com" in host_clean:
      raise DatabricksAuthError("Cloud provider mismatch: Cloud is 'azure' but host is cloud.databricks.com")
  ```

### 2.2 Workspace Registry (`backend/src/cloud_recommender/services/databricks/workspace_service.py`)
- Registered connection `databricks-finops-dev`:
  - `workspace_id`: `"2250283018608626"`
  - `workspace_url`: `"https://dbc-8e061b63-c3bf.cloud.databricks.com"`
  - `cloud`: `DatabricksCloud.AWS`
  - `region`: `"us-east-1"`
  - `profile_name`: `"aws-databricks-finops"`
  - `auth_method`: `"cli-profile (aws-databricks-finops)"`

### 2.3 Live Discovery Proof (Dynamic Job Counts)
Invoking `DatabricksWorkspaceService.get_or_discover_workspace("databricks-finops-dev")` executed live queries against workspace `2250283018608626`:
- Discovered resources: **171**
- Discovered live jobs: **9**
  1. `58151609162413`: `rsmigration`
  2. `708312004108517`: `jb_petro_frameworkLoad`
  3. `25596827026299`: `[dev madhivarman_allu] dev_spaceflight_pandas`
  4. `441723498229389`: `test-dba_mlops-model-training-job`
  5. `794156442331470`: `test-dba_mlops-batch-inference-job`
  6. `530273853499058`: `prod-dba_mlops-batch-inference-job`
  7. `891993169827019`: `prod-dba_mlops-model-training-job`
  8. `322842797505474`: `[dev madhivarman_allu] dev-dba_mlops-model-training-job`
  9. `971726299820047`: `[dev madhivarman_allu] dev-dba_mlops-batch-inference-job`

---

## 3. Verification Sequence Results

| Check | Tool / Target | Result | Notes |
| :--- | :--- | :--- | :--- |
| **Lint Check** | `ruff check backend/` | **PASSED** | 0 errors |
| **Format Check** | `ruff format --check backend/` | **PASSED** | 225 files formatted |
| **D2 Auth Tests** | `pytest backend/tests/test_phase_d2_databricks_auth.py` | **PASSED** (6/6) | Covers CLI discovery, ambient SP isolation, host mismatch, prod fail-closed, and live connection/jobs discovery |
| **U4 AWS Tests** | `pytest backend/tests/test_phase_u4_aws_monitoring_integration.py` | **PASSED** (9/9) | Covers null observed spend, null Bedrock tokens, EBS rate engine, and benchmark isolation |
| **Frontend Lint** | `npm --prefix frontend run lint` | **PASSED** | 0 warnings, 0 errors |
| **Frontend Types** | `npm --prefix frontend run typecheck` | **PASSED** | Strict TypeScript check passed |
| **Frontend Build** | `npm --prefix frontend run build` | **PASSED** | Production build successful |

---

## 4. Operational Boundaries Preserved

1. **Zero-Git Policy:** Zero Git commits, pushes, merges, resets, or branch changes executed.
2. **Strict Zero-Execution Boundary:** No clusters, SQL warehouses, or jobs were created, started, modified, or executed on the Databricks workspace.
3. **Read-Only Ingestion:** Only read-only SDK APIs (`jobs.list()`, `current_user.me()`, metadata queries) were invoked.
4. **Credential Security:** No tokens, keys, or passwords were logged or written to disk.

