# 05.8-H.1 — Environment-dependent test closure and live-test prerequisites (17 Dec 2026)

Scope: the 10 "environment / live-data dependent" failures listed in `docs/FINOPS_PHASE_05_8H_ACCEPTANCE.md`.
Run from `backend/` with `.venv/Scripts/python.exe -m pytest <file> -p no:cacheprovider -o timeout=120` (one file per process).

## Opt-in flags

Tests marked `@pytest.mark.live(<flags>)` (marker registered in `backend/pyproject.toml`, gate in `tests/conftest.py`)
are skipped with a reported reason unless **every** named flag equals `1`. An unknown flag name is a usage error.

| Flag | Grants access to |
|---|---|
| `RUN_LIVE_DATABRICKS_TESTS` | Real Databricks workspace through the developer's Databricks CLI OAuth profile (network). Existing precedent: `test_phase_d2_databricks_auth.py`. |
| `RUN_LIVE_DB_TESTS` | Real PostgreSQL from `DATABASE_URL` with Alembic head applied; tests write (idempotent upserts). Use a local/isolated DB only. |
| `RUN_LIVE_PROVIDER_TESTS` | Real Azure/AWS provider APIs (reserved; no test uses it yet). |

## Per-test classification

| Test | Root cause / missing prerequisite | Classification | Opt-in flag | Command |
|---|---|---|---|---|
| `test_databricks_workspace.py::test_auth_service_oauth_sp_strategy` | Product: on AWS hosts in non-production the AWS CLI-profile branch ran before explicit caller SP credentials, so explicit SP args were ignored and the developer CLI profile (`~/.databrickscfg`, network discovery) was used; on machines without the CLI it raised. Fixed in `services/databricks/auth.py` (explicit, valid caller SP args → OAuth M2M; ambient env/.env SP still never used for AWS). Test now uses `Settings(_env_file=None)`, pins env, asserts the CLI `Config` is never built. | Fixed defect + fixture-isolated | none | `pytest tests/test_databricks_workspace.py` |
| `test_databricks_workspace.py::test_m1_workspace_registry_registers_dev_and_prod_from_config` | Product: `DatabricksWorkspaceService._excluded_workspace_ids` read the process-global `get_settings()` (developer `.env`) instead of the injected settings. The default `databricks_excluded_workspace_ids="7405608085231210"` hides Prod. Fixed to use `self.settings`; test passes `_env_file=None`, `databricks_excluded_workspace_ids=""` explicitly. | Fixed defect + fixture-isolated | none | same |
| `test_databricks_workspace.py::test_m1_workspace_connection_status_classification_and_isolation` | Same exclusion: Prod was not registered → `connection_error` instead of `auth_failed`. | Fixed defect + fixture-isolated | none | same |
| `test_databricks_workspace.py::test_m1_billing_ingestion_uses_selected_workspace_warehouse_and_auth_status` | Same exclusion → `ValueError: Unknown Databricks workspace '7405608085231210'`. | Fixed defect + fixture-isolated | none | same |
| `test_databricks_workspace.py::test_m2_dev_prod_workspace_isolation_and_routes` | Same exclusion → `StopIteration` looking up Prod. | Fixed defect + fixture-isolated | none | same |
| `test_live_finops_integration.py::test_ai_spend_double_counting_safeguard` | Wall clock: default `period="month"` is month-to-date of *today*; fixture billing rows are dated 2026-11-01..04, so December runs saw no data (`None`). Test now pins `period="all"` (expectations cover the whole fixture). | Fixture-isolated (clock) | none | `pytest tests/test_live_finops_integration.py` |
| `test_live_finops_integration.py::test_child_scope_warehouse_filtering` | Same wall-clock dependency. | Fixture-isolated (clock) | none | same |
| `test_milestone_3h_ingestion.py::test_api_ingestion_preview` | Same wall-clock dependency (preview default window = current month). Test pins `start_date=2026-11-01`, `end_date=2026-11-30`. | Fixture-isolated (clock) | none | `pytest tests/test_milestone_3h_ingestion.py` |
| `test_phase_d4_source_intelligence.py::test_live_d3_d4_ingestion_and_idempotent_postgresql_persistence` | Needs the real AWS Databricks workspace `2250283018608626` (CLI OAuth profile `aws-databricks-finops`), a PostgreSQL at head, and the Phase D4 workspace snapshot (9 jobs / 20 tasks). Live run today: API returned 9 jobs, but the DB holds 10 job snapshots (a historical job persisted by an earlier refresh; history is preserved by design), so `assert 10 == 9`. Needs a fresh isolated DB or an owner re-baseline. | Live-only | `RUN_LIVE_DATABRICKS_TESTS=1 RUN_LIVE_DB_TESTS=1` | `RUN_LIVE_DATABRICKS_TESTS=1 RUN_LIVE_DB_TESTS=1 pytest tests/test_phase_d4_source_intelligence.py` |
| `test_phase_d5_compute_cost.py::test_live_d5_compute_metadata_and_persisted_http_endpoints` | Same workspace + DB; pinned to the D5 snapshot where no system table had a SELECT grant. Live run today: at least one `system_tables_access[].select_granted` is now true (permission state changed in the workspace). Needs an owner re-baseline. Metadata APIs only; no SQL, no warehouse start. | Live-only | `RUN_LIVE_DATABRICKS_TESTS=1 RUN_LIVE_DB_TESTS=1` | `RUN_LIVE_DATABRICKS_TESTS=1 RUN_LIVE_DB_TESTS=1 pytest tests/test_phase_d5_compute_cost.py` |

## Live results (17 Dec 2026, run once with both flags; free Databricks REST metadata calls and a localhost PostgreSQL, no SQL warehouse, no paid inference)

| Test | Result |
|---|---|
| D4 live ingestion/persistence | FAILED: `job_snapshots` 10 != 9 (persisted history vs. pinned snapshot) |
| D5 live compute metadata | FAILED: `select_granted` now true for at least one system table (workspace grants changed) |

Both failures are live-data drift against hard-pinned workspace snapshots, not code regressions. The assertions were not weakened. Re-baselining needs the workspace owner to confirm the current job inventory and grants.
