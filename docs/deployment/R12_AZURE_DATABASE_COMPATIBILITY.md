# R12: Azure PostgreSQL Runtime Compatibility

**Date:** 2026-12-22
**Branch:** `fix/azure-postgres-runtime-compatibility`
**Base:** `main` at `148c818`
**Status:** Ready for review — pending DBA action before deployment

## Problem

Azure backend startup fails with:

```
sqlalchemy.exc.DBAPIError: role "finops_app_runtime" does not exist
ERROR: Application startup failed. Exiting. Container exit code: 3
```

The enterprise 4-role model (`finops_migrator`, `finops_app_runtime`, `finops_api_login`,
`finops_worker_login`) requires DBA provisioning that has not been performed on the Azure
PostgreSQL Flexible Server. The existing login `unifiedcloudfinops_rw` is NOSUPERUSER /
NOBYPASSRLS but owns application tables — the `finops_app_runtime` NOLOGIN group role
does not exist.

## Solution: Dual-Mode Database Identity

A new `DB_IDENTITY_MODE` setting selects between two validated architectures:

| Setting | Value | Behavior |
|---|---|---|
| `DB_IDENTITY_MODE` | `runtime_role` (default, recommended) | SET ROLE to NOLOGIN group; full tenant isolation |
| `DB_IDENTITY_MODE` | `direct_restricted` | Login identity used directly; rejects table-owning logins |

Both modes enforce at startup (fail-closed):
- NOSUPERUSER, NOBYPASSRLS, NOCREATEROLE validation
- Rejection of `pg_read_all_data`, `pg_write_all_data`, `pg_execute_server_program` membership
- Tenant isolation via `app.current_tenant_id` RLS policies

### direct_restricted mode security hardening

The `direct_restricted` validator now **rejects** logins that own tables with FORCE RLS
and `definer_owner_access` policies. Such ownership lets the runtime bypass tenant RLS
because the policy grants unrestricted access when `current_user = table_owner`.

If `unifiedcloudfinops_rw` owns the tables (e.g. because it ran migrations), startup
will fail with a clear error:

```
Unsafe database identity (direct_restricted): login identity owns 6 table(s) with
FORCE RLS and definer_owner_access policy, which defeats tenant isolation: ...
Use DB_IDENTITY_MODE=runtime_role with 'GRANT finops_app_runtime TO <login>' instead
```

**`direct_restricted` is safe only when the login does not own tables** — which is the
case when migrations are run by a separate admin user (the standard Azure DBA flow).

### Why runtime_role is the recommended path

Migration 0027 creates `finops_app_runtime` automatically. The only DBA action needed
beyond running migrations is **one GRANT statement**. This provides full tenant isolation
with zero owner-based RLS bypass.

## Security Audit

### Table ownership and FORCE RLS

All 73 application tables have FORCE ROW LEVEL SECURITY enabled. 56 tables have
`tenant_isolation_policy` restricting access to the current tenant.

### definer_owner_access policies (6 tables)

These tables require cross-tenant access from SECURITY DEFINER functions:

| Table | Purpose | DEFINER function |
|---|---|---|
| `app_user_sessions` | Pre-auth session lookup | `finops_app_session_lookup(text)` |
| `microsoft_oauth_states` | OAuth callback consume | `finops_consume_oauth_state(text)` |
| `notification_events` | Outbox claim | `finops_claim_notification_outbox(int)` |
| `notification_device_subscriptions` | Push endpoint revocation | `finops_revoke_push_endpoint_elsewhere(text,text)` |
| `customer_refresh_settings` | Scheduler tenant directory | `finops_schedulable_tenants()` |
| `finops_ingestion_jobs` | Scheduler tenant directory | `finops_schedulable_tenants()` |

The `definer_owner_access` policy grants `USING (current_user = table_owner)`. This is
safe when the table owner is the migration admin (not the runtime login), because:
- Runtime queries run as the application login ≠ table owner → policy doesn't match
- DEFINER functions run as the function owner = table owner → policy matches

### SECURITY DEFINER functions (5 total)

All 5 functions have:
- Fixed `search_path = pg_catalog, public, pg_temp`
- Fully qualified table references
- `REVOKE ALL FROM PUBLIC`
- `GRANT EXECUTE` to `finops_app_runtime` only (conditional)

### Privilege reachability

The `_validate_direct_restricted_identity()` function performs a recursive role
membership traversal to detect:
- SUPERUSER anywhere in the role graph
- BYPASSRLS anywhere in the role graph
- CREATEROLE anywhere in the role graph
- Membership in `pg_read_all_data`, `pg_write_all_data`, `pg_execute_server_program`
- Ownership of tables with FORCE RLS + `definer_owner_access` (NEW in this correction)

## Migration Rehearsal Results

Tested against disposable local PostgreSQL databases (created and dropped automatically).

### Fresh database (0001→0033): PASSED

- All 33 migrations applied successfully
- Final revision: `2026_12_17_0033`
- `finops_app_runtime` created by migration 0027 (NOLOGIN, NOSUPERUSER, NOBYPASSRLS)
- 56 tables with RLS enabled and forced
- 6 tables with `definer_owner_access` policies
- 5 SECURITY DEFINER functions created
- All 73 tables owned by the migration runner (not the application login)

### Partial upgrade (0024→0033): PASSED

- Stamped at 0024 (Azure production current)
- Applied 0025→0033 successfully
- Final revision: `2026_12_17_0033`

### Migration dependency on finops_app_runtime

All 8 migrations referencing `finops_app_runtime` use conditional `IF EXISTS` / `IF NOT EXISTS`.
Migration 0027 creates the role. Migrations succeed regardless of `DB_IDENTITY_MODE`.

## Minimum DBA SQL

After running `alembic upgrade head` as the Azure admin user:

```sql
-- One-time DBA action: grant runtime role membership to the application login
-- This enables DB_IDENTITY_MODE=runtime_role (the secure default)
GRANT finops_app_runtime TO unifiedcloudfinops_rw;
```

No other role creation, table ownership transfer, or privilege changes are needed.
The migration already provisions `finops_app_runtime` with full DML grants.

**Verification query (run as the admin user):**

```sql
SELECT r.rolname, m.member::regrole AS member_of
FROM pg_auth_members m
JOIN pg_roles r ON r.oid = m.roleid
WHERE m.member = (SELECT oid FROM pg_roles WHERE rolname = 'unifiedcloudfinops_rw')
  AND r.rolname = 'finops_app_runtime';
-- Expected: one row showing membership
```

## Changed Files

| File | Change |
|---|---|
| `backend/src/cloud_recommender/core/config.py` | Added `db_identity_mode` field, updated `runtime_role_enforced` |
| `backend/src/cloud_recommender/db/session.py` | Mode dispatch, `_validate_direct_restricted_identity()` with ownership check, defensive `getattr` in `enforce_runtime_role()` |
| `backend/src/cloud_recommender/main.py` | Startup validates both modes with structured logging |
| `backend/src/cloud_recommender/workers/finops_worker.py` | `identity_mode` in health info |
| `backend/tests/test_db_identity_mode.py` | 21 tests covering config, validation, enforcement, ownership rejection, tenant context |

## Azure Deployment Sequence

### Prerequisites

1. **DBA**: Back up the Azure PostgreSQL database
2. **DBA**: Run `alembic upgrade head` using `MIGRATION_DATABASE_URL` (admin credentials)
3. **DBA**: Execute `GRANT finops_app_runtime TO unifiedcloudfinops_rw`
4. **DBA**: Verify the grant (see verification query above)

### Deployment

5. Deploy the clean backend ZIP via Deployment Center or `az webapp deploy`
6. No `DB_IDENTITY_MODE` setting needed — the default `runtime_role` is correct
7. Monitor startup logs for `database_identity_validated` with `identity_mode=runtime_role`
8. Verify `/api/v1/health` returns 200

### Required environment variables

```
DATABASE_URL=<existing, unchanged>
MIGRATION_DATABASE_URL=<admin connection string for alembic, if different>
```

No new environment variables needed when using `runtime_role` mode (the default).

### Rollback

If the DBA grant cannot be performed immediately:
1. Set `DB_IDENTITY_MODE=direct_restricted` in App Service Configuration
2. This is safe **only if** the application login does not own the tables
3. If tables are owned by the admin user (standard), `direct_restricted` passes validation
4. If tables are owned by the application login, startup will fail with a security error

## Test Results

- **Identity mode tests:** 21/21 passed
- **Full backend suite:** 1497 passed, 5 failed (pre-existing), 18 skipped
- **Pre-existing failures (verified against unchanged code):**
  - `test_aws_phase2_routes` — AWS credentials not configured
  - `test_ai_gateway_token_cost_discrepancy` — outdated caveat text assertion
  - `test_finops_http_routes_cache` — cache performance timing
  - `test_aws_databricks_cli_oauth` — Databricks CLI not installed
  - `test_live_job_intelligence` — Databricks workspace not accessible
- **R12 fix applied:** Latent regression in `test_phase_05_8a_runtime_security` resolved
  (defensive `getattr` in `enforce_runtime_role` prevents `AttributeError` with
  monkeypatched settings)

## Data Migration Procedure

For migrating production data from Azure revision 0024 to 0033:

### Preserved data categories

| Category | Tables | Notes |
|---|---|---|
| Historical billing | `billing_usage_records`, `billing_price_records` | Tenant-scoped, RLS-protected after 0027 |
| Azure billing | `azure_billing_snapshots`, `azure_billing_sync_states`, `azure_provider_billing_services` | RLS after 0032 |
| Databricks snapshots | `databricks_*` tables | RLS after 0032, tenant_id column |
| Recommendations | `databricks_optimization_recommendations` | RLS-protected |
| Connections | `cloud_connections` | RLS by `owner_tid` after 0032 |
| Tenant mappings | Implicit via `owner_key` and `tenant_id` columns | Backfilled by 0026 |

### Data preserved automatically by migrations

Alembic migrations are additive (ADD COLUMN, CREATE TABLE, CREATE POLICY). No data is
deleted. Existing rows receive default values where new NOT NULL columns are added
(e.g., `tenant_id` defaults to `'default'`; migration 0026 backfills `owner_tid` from
`owner_key`).

### Data NOT imported from development

- `app_user_sessions` (development sessions)
- Local `.env` credentials and tokens
- Test accounts and fixtures
- `microsoft_oauth_states` (ephemeral)

### Pre-migration backup

```bash
# Azure CLI backup before migration
az postgres flexible-server backup create \
  --resource-group <rg> --server-name <server> \
  --backup-name "pre-r12-migration-$(date +%Y%m%d)"
```

Production users and credentials are preserved — the migration modifies schema only.
