# Runtime database security: roles, RLS and deployment

Written for platform and database administrators deploying DBX-FINOPS to staging or production. Phase 05.8-H.1, 17 Dec 2026. All values below are placeholders.

## Identity model

| Identity | Type | Used by | Privileges |
|---|---|---|---|
| `finops_migrator` | LOGIN | Alembic only (`MIGRATION_DATABASE_URL`) | Owns the schema. Never given to the API or worker. |
| `finops_app_runtime` | NOLOGIN | Assumed by the app via `SET ROLE` | DML on application tables, `EXECUTE` on `finops_schedulable_tenants()`. Subject to forced RLS. |
| `finops_api_login` | LOGIN | FastAPI (`DATABASE_URL`) | No direct privileges. Member of `finops_app_runtime` only. |
| `finops_worker_login` | LOGIN | Ingestion worker (`DATABASE_URL`) | Same as the API login, separate password and audit trail. |

None of the LOGIN roles may be SUPERUSER, BYPASSRLS, CREATEROLE or CREATEDB, or members of `pg_read_all_data`, `pg_write_all_data` or `pg_execute_server_program`.

## Provisioning (run once as the server administrator)

```sql
-- Migration owner (schema owner). Store its password only in the release pipeline's vault.
CREATE ROLE finops_migrator LOGIN PASSWORD '<from-vault>' NOSUPERUSER NOBYPASSRLS NOCREATEROLE;
GRANT ALL ON DATABASE cloud_recommender TO finops_migrator;
GRANT ALL ON SCHEMA public TO finops_migrator;

-- Restricted runtime role (no login, never privileged).
CREATE ROLE finops_app_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB;

-- Dedicated application logins: membership is their only privilege.
CREATE ROLE finops_api_login    LOGIN PASSWORD '<from-vault>' NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB INHERIT IN ROLE finops_app_runtime;
CREATE ROLE finops_worker_login LOGIN PASSWORD '<from-vault>' NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB INHERIT IN ROLE finops_app_runtime;
GRANT CONNECT ON DATABASE cloud_recommender TO finops_api_login, finops_worker_login;
GRANT USAGE ON SCHEMA public TO finops_app_runtime;
```

Then, as `finops_migrator`, run `alembic upgrade head`. The migrations grant the runtime role its DML, enable and force RLS, and create `finops_schedulable_tenants()` with `EXECUTE` granted to the runtime role only. Azure Database for PostgreSQL: the server admin is not a true superuser. Create the roles the same way and keep the admin out of `DATABASE_URL`.

## Application configuration (sanitized)

```dotenv
APP_ENV=production
DATABASE_URL=postgresql+asyncpg://finops_api_login:<from-key-vault>@<host>:5432/cloud_recommender   # worker: finops_worker_login
DB_SSL_MODE=verify-full
DB_RUNTIME_ROLE=finops_app_runtime
# DB_ENFORCE_RUNTIME_ROLE is enforced by default in staging/production and cannot be set to false there.
MIGRATION_DATABASE_URL=<release pipeline only, never in the app's App Settings>
```

## What the application enforces

- **Per connection:** `SET SESSION ROLE finops_app_runtime` runs and commits when each pooled connection is created. The role survives commit, rollback and pool reuse.
- **Per transaction:** every transaction starts with `SELECT current_user, set_config('app.current_tenant_id', <tenant>, true)`. If the effective role is not the runtime role, the transaction fails closed.
  - The tenant comes from an explicit `set_tenant_context`, which is remembered on the session and re-applied after commit or rollback, or from the request-bound tenant.
  - Tenant context is transaction-local, so it cannot leak between pooled uses.
- **At startup:** in staging and production, the app refuses to start unless all of these hold:
  - The login and every role it can reach are free of SUPERUSER, BYPASSRLS, CREATEROLE and the `pg_*_all_data` roles.
  - The login is a member of the runtime role.
  - The runtime role is NOLOGIN and unprivileged.
  - The effective role is the runtime role.
- **Scheduler:** `finops_schedulable_tenants()` is SECURITY DEFINER with a fixed `search_path`. It returns tenant identifiers only, and all further work runs under per-tenant RLS context.

## Verification

`backend/tests/test_phase_05_8h1_runtime_rls.py` creates an isolated database and two restricted logins. It seeds two synthetic tenants, then proves the following through the real session layer, the API and the worker:

- Each tenant reads only its own rows.
- A transaction with no tenant context fails closed.
- Cross-tenant INSERT and UPDATE that would move a row into another tenant are refused, and cross-tenant UPDATE and DELETE affect 0 rows.
- No tenant context leaks through pooled connection reuse.
- The API and the worker run as the restricted logins.
- The scheduler can discover tenants, and the worker still processes jobs.

The test drops everything it creates.
