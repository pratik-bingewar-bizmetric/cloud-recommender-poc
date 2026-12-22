# Phase 05.8-H.1: approved decisions, runtime RLS and final closure

17 Dec 2026 · branch `feat/databricks-integration` · HEAD `23b611e` (all work uncommitted; no commit, push or freeze).

## Results

| Check | Result |
|---|---|
| Backend: one normal pytest process, `-o timeout=300` | **1,421 passed, 0 failed, 13 skipped** (5 m 32 s). Skips: 9 need an isolated TEST_DATABASE_URL/TEST_POSTGRES_URL, 3 are opt-in live tests, 1 needs a local PAT row. Log: `docs/evidence/05_8h1/final_backend_regression_single_process.txt` |
| Backend live-only (`RUN_LIVE_DATABRICKS_TESTS=1 RUN_LIVE_DB_TESTS=1`) | 2 run, 2 failed: D4 job count and D5 system-table grant changed in the real workspace (baseline drift, assertions kept) |
| Runtime RLS isolation (`test_phase_05_8h1_runtime_rls.py`, isolated DB) | 7/7 passed |
| Browser acceptance (isolated DB, real API, worker and frontend, fake providers) | 42/43 checks passed. The failure is a viewer's manual refresh getting 403 (policy decision D3). |
| Frontend | 28 suites, lint, typecheck, production build passed |

Evidence: `docs/evidence/05_8h1/` (route inventory, authorization decisions, live-test prerequisites, browser results, screenshots).

## Git

`23b611e` is a direct child of `e563505`, committed 16 Dec 23:38 by the user and in sync with `origin/feat/databricks-integration`. Nothing is staged. All 05.8-D through H.1 work is in the working tree (tracked modifications plus untracked migrations, tests and docs).

## Decision 1: route authorization

- **Inventory:** 242 operations classified in `backend/tests/route_authorization_classification.py`.
  - Tenant-scoped resource: 145
  - Customer administrator: 45
  - Credential management: 25
  - Authenticated application: 15
  - Health: 5
  - Public catalog: 3
  - Public auth initiation: 3
  - OAuth callback: 1
- **Deny by default:** any route missing from the classification fails the test suite.
- **Unauthenticated routes:** `POST /auth/connect` and `POST /auth/login` are login endpoints. They stay public and rate-limited. The Microsoft callback is public by protocol.
- **OAuth fix:** state, PKCE, nonce, tenant and redirect validation were already correct. One gap was fixed: the OAuth state is now bound to the browser that started the flow (HttpOnly, SameSite=Lax cookie). This prevents cross-account token injection.
- **Other fixes:**
  - Session, logout, users and bootstrap now go through the route policy.
  - `/auth/users` creates accounts in the admin's own organization; it was hard-coded to `bizmetric`.
  - Presence heartbeat and logout are now open to every authenticated user, not only admins.
- **Tests:** 12 new negative and cross-tenant tests in `test_phase_05_8h1_authorization.py`.
- **Open decisions** (`authorization_decisions.md`):
  - **D1:** any Azure tenant's service principal can log in through `/auth/connect` as FinOpsAdmin. A tenant allow-list is recommended.
  - **D2:** FinOps, billing, CSV export, `/configuration/{id}` and `/ingestion/{id}` accept a client-supplied `connection_id` without an owner check. The runtime RLS below mitigates this for RLS tables once enforcement is on.
  - **D3–D6:** role levels for manual refresh, notifications and credential rotation.

## Decision 2: token pricing

- **Seam:** an optional versioned `token_pricing` provider (`services/monitoring/token_pricing.py`). The default resolves nothing, so cost is `None`; there are no production prices in code.
- **Rules:**
  - Decimal at full precision, ROUND_HALF_UP at presentation only.
  - Confirmed free usage = 0.
  - Unknown price or unknown token split = `None`.
  - Partial coverage or mixed currencies withhold the total.
- **Tests:**
  - The 2 outdated tests now expect `None` and keep their token-count and double-counting assertions.
  - 10 new tests use a synthetic versioned catalog fixture.
- FOCUS mapping is unchanged.
- **Follow-up:** add a structured coverage field to `schemas/token_economics.py`.

## Decision 3: environment-dependent tests

See `docs/evidence/05_8h1/live_test_prerequisites.md`.

- **Fixed defects:**
  - The workspace exclusion list ignored the service's injected settings.
  - Explicit AWS service-principal credentials now select OAuth M2M instead of the developer CLI profile. Ambient `.env` service-principal credentials are no longer passed for AWS workspaces (`sql_client.py`).
- **Fixture isolation:** `_env_file=None` settings and pinned periods replace the clock and `.env` dependencies.
- **Live-only:** the D4 and D5 live tests now require `RUN_LIVE_DATABRICKS_TESTS=1` and `RUN_LIVE_DB_TESTS=1`.
- **Order dependence fixed:** the 05.8-C test leaked the class-level Databricks workspace registry, and `get_engine` failed when tests stubbed the settings object.

## Decision 4: browser acceptance

See `docs/evidence/05_8h1/browser/P58H1_BROWSER_ACCEPTANCE.md`.

- **Setup:** a temporary database, a restricted login that cannot bypass RLS, and outbound traffic sent to a dead proxy. 0 requests left the app's own origin and there were 0 provider attempts. Everything was cleaned up afterwards.
- **Passed:**
  - Two tenants on independent schedules
  - Three tabs with one fetch per due scope
  - Last-tab closure, hidden-tab expiry, logout and replayed-cookie rejection
  - Zero calls while inactive
  - One login catch-up for concurrent logins
  - No duplicate jobs and no cross-tenant events
  - Worker restart recovery
- **Defects fixed:**
  - Refresh endpoints returned 503 under RLS.
  - Holding a job while the tenant was inactive used up retry attempts.
  - Lease keys now include the cookie session.
  - The proxy buffered SSE.
  - The frontend did not handle SSE events.
  - Sign-out did not end presence (fixed in `app/page.tsx`).
- **Limitations:**
  - Worker-to-browser updates arrive through the 5 s version poll, not SSE, because the SSE broadcast lives in the worker's process memory. A cross-process bridge such as PostgreSQL LISTEN/NOTIFY is needed.
  - A manual refresh took 10.7 s to appear in another user's tab.
  - Many tabs need HTTP/2.

## P0: runtime database security

See `docs/FINOPS_RUNTIME_DB_SECURITY.md` for provisioning and configuration.

- **Roles:** `finops_app_runtime` stays NOLOGIN. The API and worker use dedicated restricted LOGIN roles that are members of it. Migrations use `MIGRATION_DATABASE_URL` (Alembic `env.py`).
- **Enforcement:** on by default in staging and production (`Settings.runtime_role_enforced`; cannot be set false there).
  - `SET SESSION ROLE` is committed on every new pooled connection.
  - At the start of every transaction, the effective role is verified and the tenant context is re-applied: explicit context survives commit and rollback, and the request-bound tenant comes from `get_current_user`.
- **Startup refusal:** in staging and production the app won't start if the login, or any role it can reach, is SUPERUSER, BYPASSRLS, CREATEROLE or a `pg_*_all_data` member; if it isn't a member of the runtime role; if the runtime role is unsafe; or if the effective role is wrong.
- **Migration `2026_12_17_0032`:** forced fail-closed tenant RLS on 33 previously unprotected tenant-owned tables, including `cloud_connections`, AWS inventory, Azure billing, Databricks and workload tables. It also adds the SECURITY DEFINER `finops_schedulable_tenants()`, which returns tenant IDs only, executable by the runtime role alone.
- **Verified on an isolated database with two synthetic tenants** (7 tests):
  - Each tenant reads only its own rows across 4 tables.
  - With no tenant context, 0 rows are visible.
  - Cross-tenant INSERT and tenant-moving UPDATE are refused by WITH CHECK. Cross-tenant UPDATE and DELETE affect 0 rows, confirmed by admin re-count.
  - With a pool of size 1, context survives commit and rollback and does not leak to the next session.
  - API and worker connections run as the restricted logins (confirmed in `pg_stat_activity`).
  - The superuser login is rejected.
  - The worker discovers tenants and processes only the active tenant's job.
  - A real request binds its tenant with no explicit context.

## Remaining blockers and limitations

1. **Databricks tenant binding (P0).** All Databricks financial data is stored under `tenant_id='default'`: 80,475 billing rows and 3,832 rollups. FinOps routes fall back to `default` when a user has no tenant. With enforcement on, real customer tenants will not see this data until ingestion stamps the owning tenant and existing rows are backfilled. That needs an authorized data migration.
2. **Six tenant-owned tables are still not tenant-RLS protected:**
   - `app_user_sessions` and `microsoft_oauth_states` are read before login.
   - `notification_events`, `notification_device_subscriptions` and `notification_preferences` are read by the cross-tenant outbox worker.
   - `access_requests` has an email approval-link flow.
   Each needs a narrow SECURITY DEFINER path first.
3. **No deployable worker entrypoint in `src`.**
   - The isolated test used `scratch/e2e_h1/worker_runner.py`.
   - Production needs an entrypoint that combines `list_schedulable_tenant_ids` with a real job handler.
4. **Migration 0032 not applied to the developer database.** The production identity and roles could not be inspected from this machine.
5. **Authorization decisions D1–D6 and the AWS explicit-SP auth precedence** need owner review.
6. **Live D4/D5 tests** need re-baselining by the workspace owner.

## Branch freeze readiness

Not ready to freeze. Blockers 1–3 and decisions D1/D2 affect multitenant production correctness. Single-tenant and development use is functionally green.
