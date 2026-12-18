# Phase 05.8-H.2 Agent 1: authorization decisions, connection authorization, remaining RLS

18 December 2026 · branch `feat/databricks-integration` · uncommitted working tree.

## Decisions

| # | Status | Resolution |
|---|---|---|
| D1 | Resolved | `POST /auth/connect` accepts only service principals listed in `SERVICE_PRINCIPAL_LOGIN_IDENTITIES_JSON` (tenant + client → organization + roles). Unknown SPs get 403 `SERVICE_PRINCIPAL_NOT_PROVISIONED` before any Entra/ARM call. Roles come only from the record; `FinOpsAdmin` is never granted to a machine identity (allowed: `FinOpsAnalyst`, none = viewer). The session tenant is the provisioned organization, not the cloud tenant; a session without one is 401 `SESSION_NOT_PROVISIONED`. Implicit `["FinOpsAdmin"]` defaults removed from `AppSession`, `create_session`, `/auth/session` and the connect response. AWS credentials have no session-minting path (asserted by a source-scan test). Password and Entra logins unchanged. |
| D1 (H.1 AWS SP precedence) | Reviewed, tightened | Explicit SP args on AWS hosts select OAuth M2M and never the CLI profile. Incomplete or placeholder explicit SP credentials now raise instead of silently using the developer CLI profile. `sql_client` never passes ambient SP credentials to AWS workspaces. |
| D2 | Resolved (see coverage) | `services/connections/authorization.py`: `resolve_authorized_connection(user, connection_id, permission)` → `AuthorizedConnection(tenant_id, owner_key, connection_id, shared, source, …)`; 404 `CONNECTION_NOT_FOUND` for foreign or missing, 403 for missing tenant or role. Organization-shared persistent connections: `integration_config.organization_shared = true`. Deployment Databricks workspaces need an explicit `ORGANIZATION_CONNECTION_TENANTS_JSON` binding. The development identity (development/testing only) maps to tenant `dev`. There is no `default` tenant for real users. |
| D3 | Resolved | `refresh_kind`: `persisted_data` (any member, no provider work) / `provider_ingestion` (FinOpsAnalyst/FinOpsAdmin, else 403 `INSUFFICIENT_ROLE_FOR_PROVIDER_REFRESH`). Provider ingestion requires `connection_id` (422 `CONNECTION_SCOPE_REQUIRED`), authorizes it with OPERATE and enqueues with `sql_approved=False`. Paid-SQL sources are returned in `approval_required_sources`. |
| D4 | Unresolved | No approved policy. Notification per-user operations still require FinOpsAdmin. |
| D5 | Unresolved | No approved policy. Rotate and renew still require admin. |
| D6 | Resolved | `POST /connections/migrate-demo-ownership` returns 404 `ROUTE_DISABLED_OUTSIDE_DEVELOPMENT` unless `APP_ENV=development` on a non-hosted runtime. |

## Connection authorization coverage

| Surface | Mechanism |
|---|---|
| FinOps analytics, cost explorer, KPI drill-downs, forecast, AI analysis, optimization, anomalies, CSV export (`/finops/*`) | Router-level `authorize_route_connection` (path, query or declared default `connection_id`), runs before warm-up and handler. Cache keys = authorized tenant + connection. |
| Databricks discovery, health, jobs, cost, optimization (`/databricks/connections/{id}/*`) | Router-level dependency. Listing is filtered to authorized ids. Saving onto an existing registry entry needs MANAGE. |
| Configuration and ingestion (`/configuration/*`, `/ingestion/{id}/*`) | Router-level dependency. `POST /configuration` checks the body's `connection_id` before writing. |
| Live Azure, historical billing, CSV/XLSX import (`/azure/connections/{id}/*`) | Router-level dependency (session or persistent owner) plus the existing owner-bound session store. |
| Refresh history and trigger | Query is checked by the router dependency; the body `connection_id` is checked in the handler (READ / OPERATE). |
| Version, SSE, presence, settings | Tenant comes from the token (`_require_tid`); no connection parameter. |
| Background enqueue (provider_ingestion) | Authorized context plus OPERATE role, `sql_approved=False`. |
| AWS, GCP, `/connections/*` | Pre-existing owner-bound `ConnectionManager._owned` (404). Organization sharing is not supported there. |
| `/finops/billing/*`, ingestion status (no `connection_id`) | Tenant RLS only. Data under tenant `default` is blocker 1 and is not owned by this agent. |

## Remaining six tables (migration `2026_12_17_0033`)

The tenant is the `owner_key` prefix. All six tables have ENABLE + FORCE RLS with a fail-closed `tenant_isolation_policy`.

| Table | Class | Pre-auth / cross-tenant path |
|---|---|---|
| app_user_sessions | user-scoped, pre-auth lookup | `finops_app_session_lookup(token_hash)` returns one active session's minimal columns. Login inserts under the user's organization. |
| microsoft_oauth_states | user-scoped, pre-auth consume | `finops_consume_oauth_state(state)` consumes atomically and returns ok / replay / expired. The callback then runs under the owner's tenant (this also fixes callback writes to the RLS'd `microsoft_account_connections`). |
| notification_events | user-scoped outbox | `finops_claim_notification_outbox(n)` returns event and tenant ids. Delivery runs under per-tenant context in the same transaction. |
| notification_device_subscriptions | user-scoped | `finops_revoke_push_endpoint_elsewhere(hash, owner)` only disables rows, and only for the caller's own tenant-bound owner key. |
| notification_preferences | user-scoped | RLS only. |
| access_requests | tenant-scoped | RLS only. Approval is an authenticated same-tenant flow. The `"default"` tenant fallback was removed. |

## SECURITY DEFINER review

Finding: FORCE RLS also applies to the table owner. With the production unprivileged owner (`finops_migrator`, NOBYPASSRLS), 0032's `finops_schedulable_tenants()` would return no rows. It only worked in tests because they migrate as a superuser.

Fix in 0033: a `definer_owner_access` policy that is true only when `current_user` is the table's owner role, on the six definer-touched tables (including `customer_refresh_settings` and `finops_ingestion_jobs`). The runtime role is never the owner, so it gains nothing.

Every definer function:
- sets `search_path = pg_catalog, public, pg_temp`;
- uses schema-qualified tables;
- has `REVOKE ALL FROM PUBLIC` and `EXECUTE` granted only to `finops_app_runtime`;
- returns minimal columns.

All of this is verified on an isolated database, including after ownership is moved to a NOLOGIN NOBYPASSRLS owner.

## Other fixes

`notifications` routes used the nonexistent `user.tenant_id` and `user.account_id`; they now use the RLS tenant and the oid.

## Configuration needed per deployment

- `ORGANIZATION_CONNECTION_TENANTS_JSON='{"databricks-azure-dev":"<org>","databricks-finops-dev":"<org>"}'`. Without it, real users see no deployment Databricks workspaces.
- `SERVICE_PRINCIPAL_LOGIN_IDENTITIES_JSON` (optional; empty = no machine login).
