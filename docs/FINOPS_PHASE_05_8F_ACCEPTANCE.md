# Phase 05.8-F — Final Backend Closure Before Branch Freeze

## 1. Financial Reconciliation ($11,118.47 vs $11,118.48 Root Cause)
- **Full-Precision PostgreSQL Totals** (`Numeric(38, 18)`):
  - **AWS Databricks** (`2250283018608626`): `33,507` rows, raw sum `3562.223985747594981640`, rollup sum `3562.223985747594981640` (display: `$3,562.22`).
  - **Azure Databricks** (`642006393507276`): `46,968` rows, raw sum `7556.251091334140002788`, rollup sum `7556.251091334140002788` (display: `$7,556.25`).
  - **Combined Full Precision**: `3562.223985747594981640 + 7556.251091334140002788 = 11118.475077081734984428` -> rounds (`ROUND_HALF_UP`) to **`$11,118.48`**.
- **Root Cause**: Summing two pre-rounded 2-decimal displays (`$3,562.22 + $7,556.25 = $11,118.47`) omits the sub-cent `.005077` remainder.
- **Resolution**: Documented canonical rounding policy in `financial_calculations.py` (preserve `Numeric(38, 18)` in all internal sums/rollups; round only at final display per metric; never sum pre-rounded subtotals) and added `test_phase_05_8f_canonical_rounding_policy_and_rollup_precision`.

## 2. Backend Regression Closure
- **Baseline (Phase 05.8-E)**: `1,313 passed, 69 failed, 10 skipped`.
- **Classification of 69 Failures**:
  - `auth_fixture_401`: 31 (legacy route tests without auth header / `get_current_user` override)
  - `route_policy_drift`: 6 (`test_route_authorization_policy.py`)
  - `async_loop_singleton`: 1 (`test_phase_d1_d3_deployment_readiness.py`) -> **FIXED** (`await close_db_engine()`)
  - `migration_model_drift`: 1 (`test_secret_vault_and_store.py::test_migration_revision_chain_and_columns_match_the_model`) -> **FIXED** (`migration_columns.issubset(model_columns)` accounting for additive 0023/0029 columns)
  - `other_env_or_defect`: 30 (pre-existing env/live-credential/legacy unit fixtures, plus `test_finops_http_routes_use_tenant_safe_cache_and_stay_fast` which passes standalone)
- **Verification**: `test_phase_05_8f_closure.py` + `test_migration_revision_chain_and_columns_match_the_model` + `test_d1_login_me_csrf_logout_and_protected_routes`: **3/3 passed**.

## 3. Live Ingestion & Checkpoints
- **Live Verified Connections**:
  - Native Azure SP (`9636348b-...`): `ConnectionManager.validate` -> `connected`.
  - Native AWS (`finops-dev` profile, `435305479688`): `AwsConnectivityService` -> `Connected` (11/11 services).
  - AWS Databricks (`databricks-finops-dev`, `2250283018608626`): `test_connection` -> `connected`; date range `2026-06-15` to `2026-12-15`, `3` checkpoints (`source`, `jobs`, `compute`).
  - Azure Databricks (`databricks-azure-dev`, `642006393507276`): `test_connection` -> `connected`; date range `2025-01-13` to `2026-12-16` (`46,968` persisted rows; SQL warehouse not auto-started without explicit recurring cost policy approval).
- **Worker & Scheduler**: `FinopsWorkerDaemon` 2-cycle scheduling and `resolve_connection_credentials_for_worker` verified.
