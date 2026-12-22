# R12: Azure PostgreSQL Runtime Compatibility

**Date:** 2026-12-22
**Branch:** `fix/azure-postgres-runtime-compatibility`
**Base:** `main` at `148c818`
**Status:** Ready for review and deployment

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
| `DB_IDENTITY_MODE` | `runtime_role` (default) | SET ROLE to NOLOGIN group; requires `finops_app_runtime` |
| `DB_IDENTITY_MODE` | `direct_restricted` | Login identity used directly; no role-switching |

Both modes enforce:
- NOSUPERUSER, NOBYPASSRLS, NOCREATEROLE validation at startup
- Rejection of `pg_read_all_data`, `pg_write_all_data`, `pg_execute_server_program` membership
- Tenant isolation via `app.current_tenant_id` RLS policies
- Fail-closed: startup aborts if any check fails

### direct_restricted mode details

- `enforce_runtime_role()` becomes a no-op (no `SET LOCAL ROLE`)
- `runtime_role_enforced` property returns `False`
- Startup validates the login identity directly
- RLS tenant context via `set_config('app.current_tenant_id', ...)` works unchanged

### Known limitation: table-owning login

In `direct_restricted` mode with `unifiedcloudfinops_rw` as both table owner and API
runtime user, the `definer_owner_access` RLS policies (migration 0033) allow the
owner to bypass tenant RLS on 6 operational tables:

- `app_user_sessions`
- `microsoft_oauth_states`
- `notification_events`
- `notification_device_subscriptions`
- `customer_refresh_settings`
- `finops_ingestion_jobs`

Business data tables (billing records, usage data, inventory) are unaffected — their
RLS policies do not include owner-bypass clauses. This limitation is acceptable for
single-tenant Azure deployment and is fully resolved by provisioning the enterprise
role model (switching to `runtime_role` mode).

## Changed Files

| File | Change |
|---|---|
| `backend/src/cloud_recommender/core/config.py` | Added `db_identity_mode` field, updated `runtime_role_enforced` |
| `backend/src/cloud_recommender/db/session.py` | Mode dispatch in validation, `_validate_direct_restricted_identity()`, mode-aware `enforce_runtime_role()` |
| `backend/src/cloud_recommender/main.py` | Startup validates both modes with structured logging |
| `backend/src/cloud_recommender/workers/finops_worker.py` | `identity_mode` in health info |
| `backend/tests/test_db_identity_mode.py` | 20 tests covering config, validation, enforcement, tenant context |

## Azure Deployment

### Required environment variable

Add to Azure App Service Configuration (or Key Vault):

```
DB_IDENTITY_MODE=direct_restricted
```

No other environment changes required. `DATABASE_URL` and all other settings remain
unchanged.

### Deployment steps

1. Add `DB_IDENTITY_MODE=direct_restricted` to App Service Configuration
2. Deploy the backend ZIP via Deployment Center or `az webapp deploy`
3. Monitor startup logs for `database_identity_validated` with `identity_mode=direct_restricted`
4. Verify the application serves `/api/v1/health` successfully

### Rollback

Remove `DB_IDENTITY_MODE` from configuration. The default is `runtime_role`, which
restores the previous behavior (and the previous startup failure, until the DBA provisions
the enterprise role model).

## Migration Path to Enterprise Mode

When a DBA is available to provision the full role model:

1. Run the role provisioning SQL (see `docs/deployment/FINOPS_R11_DEPLOYMENT_CONTEXT_8326.md`)
2. Change `DB_IDENTITY_MODE=runtime_role` (or remove the setting)
3. Restart the application
4. Verify startup logs show `identity_mode=runtime_role`

## Test Results

- **Identity mode tests:** 20/20 passed
- **Full backend suite:** 1495 passed, 6 failed (pre-existing, unrelated), 18 skipped
- **Pre-existing failures:** AWS credentials (no live profile), Databricks auth (no workspace), runtime role (no local DBA roles) — all pre-date this change
