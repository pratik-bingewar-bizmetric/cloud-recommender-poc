# DBX-FINOPS | Claude Code project handoff

17 December 2026 · cloud-recommender-poc · Windows / PowerShell 5.1

## Start here

**Current phase: 06.3 React/Vite view migration + 06.4-C/D demo connectivity & refresh hotfixes (21 Dec 2026) on `feat/react-vite-migration`.** All 12 placeholder routes in `frontend-vite/` replaced with real page wrappers mounting migrated business components: `DashboardView`, `ArchitectPage` (full 5-step wizard), `SectionCloudScopeInventory`, `SectionCentralizedMonitoring`, `SectionMultiCloudCompare`, `ConfigurationView`, `DatabricksWorkspaceDetailView`, `FinOpsCommandCenterView`, `ConnectCloudView`, `AwsResourceDiscoveryView`, `AccessRequestCenterView`, `SettingsView`. Cross-view navigation wired; ESLint 0 warnings. Phase 06.4-C resolved Next.js demo blockers & backend Databricks auth: same-origin `/api/v1` proxy & SSE (`{ withCredentials: true }`), auth-gated presence heartbeat & fallback-only 5s version polling, in-flight GET deduplication + timeouts, 401/403/404 retry circuit breakers, direct REST PAT validation (`GET /api/2.0/preview/scim/v2/Me`) bypassing 300s SDK metadata discovery, and `_databricks_record` lookup before deployment fallback in `authorization.py` (restoring visibility and live `success=true` PAT auth for both AWS `2250283018608626` and Azure `642006393507276`). See `docs/REACT_PHASE_06_3_ACCEPTANCE.md`. Next: Phase 06.4 test migration (Vitest + RTL + Playwright); do not remove Next.js. 05.9 freeze shipped earlier: commit `0edc381` on `feat/databricks-integration` (pushed), tag `v05.9-freeze-rc1`; migrations 0032/0033 + the default→bizmetric tenant migration applied to the developer DB and verified.

**PERMANENT frontend conventions (enforced in `frontend-vite/`, apply to all future frontend work):**
1. **No CSS at-import** in any first-party source — use local `@font-face`, Tailwind 3 `@tailwind` directives, and ES-module stylesheet imports only (never `@import`, incl. Google Fonts/Tailwind-v4 style).
2. **No internal path aliases** (`@/…`, `~/…`) — relative imports only (`./`, `../`); compute the real relative path per file; never configure alias `paths` in `tsconfig`/`vite.config`/`vitest.config`. Third-party package imports are unaffected.
Enforced by ESLint `no-restricted-imports` + `frontend-vite/scripts/conventions-core.mjs` (run as `npm run check:conventions` and a Vitest test). The frozen `frontend/` is exempt (reference only; 0 at-imports, 94 `@/` alias files — left as-is). Read `docs/FINOPS_PHASE_05_8H2_ACCEPTANCE.md` first, then H.1 acceptance, `docs/FINOPS_RUNTIME_DB_SECURITY.md`, `docs/WORKER_DEPLOYMENT.md`, `docs/TENANT_DATA_MIGRATION_RUNBOOK.md` and `docs/FINOPS_H2_DEPLOYMENT_COMMAND_SHEET.md`. Branch `feat/databricks-integration`, HEAD `23b611e` (child of `e563505`, pushed). All 05.8-D through H.2 work is uncommitted. Do not commit, push, freeze or start the React/Vite migration without explicit direction.

**Code is ready. What remains before freeze is operational:**
1. Decide the tenant for AWS workspace `2250283018608626` (two connections claim it; both resolve to the bizmetric org — recommend `bizmetric`), then apply the reviewed tenant migration to the live DB — dry-run only so far; live data untouched (`docs/TENANT_DATA_MIGRATION_RUNBOOK.md`).
2. Apply migrations `0032` + `0033` to the developer/live DB (not yet applied; needs backup).
3. Set `ORGANIZATION_CONNECTION_TENANTS_JSON` (else real users see no Databricks data) and `SERVICE_PRINCIPAL_LOGIN_IDENTITIES_JSON` (see `.env.example`).
4. Keep paid-SQL approval explicit (no standing authorization for unattended paid SQL; `ACTIVE_SESSION_ONLY` preserved). Verify the production DB identity/roles from a hosted runtime.

**Key mechanics added in H/H.1/H.2 (do not rebuild):**
- Runtime RLS enforced by default in staging/production: connection runs as the NOLOGIN runtime role, per-transaction role check + tenant re-apply, request tenant binding in `core/auth.get_current_user`, startup identity check in `main.lifespan`.
- Migrations: `0032` forced RLS on 33 tables + `finops_schedulable_tenants()`; `0033` forced RLS on the last 6 tables (sessions, OAuth state, notification outbox, access requests) via SECURITY DEFINER helpers, and a `definer_owner_access` policy fixing a 0032 bug (FORCE RLS hid rows from the definer's own NOBYPASSRLS owner).
- **Application auth is separate from cloud-connector auth (D1):** cloud credentials never grant an app session/role; only `SERVICE_PRINCIPAL_LOGIN_IDENTITIES_JSON` identities may sign in via `/auth/connect`, never as FinOpsAdmin. See `core/machine_identity.py`.
- **Centralized connection authorization (D2):** `services/connections/authorization.py` `resolve_authorized_connection`; cross-tenant → 404; cache keys bind tenant+connection.
- **Refresh roles (D3):** `refresh_kind` = `persisted_data` (viewer+) vs `provider_ingestion` (FinOpsAnalyst/Admin); role `FinOpsAnalyst` added.
- **Notification ops (D4):** per-user notification preferences/read/read-all/subscribe/delete/own-test are class `U` (owner-scoped by token tenant+subject, test delivery rate-limited); handlers use injected `get_db_session`. Org-wide alerts stay admin-only.
- **Connection lifecycle (D5):** `update`/`delete`/`disconnect`/`renew`/`rotate` enforce `resolve_authorized_connection(MANAGE)`: owner of a personal connection **or** org FinOpsAdmin (admin scoped to MANAGE only, never widens data reads); shared/deployment/ambiguous are admin-only; foreign tenant → 404; store op uses the resolved real owner key.
- **Config isolation:** `core/config.resolve_env_files()` loads `.env` by absolute path (repo root and `backend/` resolve identically) and loads nothing under `APP_ENV=testing`, so tests never ingest a developer `.env`. Run `pytest` from `backend/`.
- **Deployable worker:** `python -m cloud_recommender.workers.finops_worker` (`docs/WORKER_DEPLOYMENT.md`); advisory-lock single scheduler, per-tenant RLS, presence-gated.
- Deny-by-default route classification: `backend/tests/route_authorization_classification.py`.
- Token pricing via injected versioned catalog (`services/monitoring/token_pricing.py`).
- Live tests opt-in: `RUN_LIVE_DATABRICKS_TESTS=1`, `RUN_LIVE_DB_TESTS=1`.
- Fake provider for acceptance: `services/testing/fake_provider.py` (env-gated, refused in production).
- Disposable-DB suites run via `backend/scripts/run_disposable_db_tests.py` (fresh DB each, dropped after).

**Testing:** run `pytest backend/tests` in one process with `-o timeout=300`; it takes about 7 minutes. Per-file runs hide order-dependent failures. Isolated-database tests create and drop their own databases and roles.

**Rules that still apply:** no reset, checkout, stash, rebase or merge. Never apply migrations or role changes to a shared or production database. Keep secrets out of logs and screenshots.

## Product and code map

Multitenant FinOps for native Azure, native AWS, Azure Databricks and AWS Databricks. Login and each provider connection have independent identities. FastAPI, SQLAlchemy, PostgreSQL, Alembic, leased jobs and an independent worker serve a Next.js, TypeScript and Tailwind UI. Preserve Bizmetric styling and all native cloud modules plus the five FinOps screens covering executive spend, cost/DBU, AI/tokens, optimization and anomalies.

| Area | Inspect first |
|---|---|
| Backend under `backend/src/cloud_recommender/` | `services/refresh_orchestrator.py`, `services/databricks/worker_daemon.py`, `services/databricks/ingestion_queue_service.py` |
| Settings, auth and storage | `api/routes/refresh.py`, `schemas/refresh.py`, `db/models.py`, `db/session.py`, `services/connections/connection_manager.py`, `core/config.py` |
| UI under `frontend/src/` | `lib/refreshCoordinator.tsx`, `app/layout.tsx`, `components/shared/RefreshControls.tsx`, `components/SettingsView.tsx` |
| Refresh APIs | Reported prefix `/api/v1/refresh` with settings, reset, pause/resume, trigger, history, version and events. Verify actual routes and authorization. |

Alembic head is now `2026_12_17_0033` (0033 adds RLS on the last 6 tables + SECURITY DEFINER helpers + the definer-owner fix; 0032 completes tenant RLS on 33 tables; 0030 refresh settings/history; 0031 presence). The developer DB is now at `2026_12_17_0033` (0032/0033 applied 18 Dec, plus the default→bizmetric tenant migration, verified). Verify head before any additive migration. Reuse existing tables and services where practical. Never apply migrations to a shared or production database as part of local testing.

## G.1 implementation contract

- **Presence.** Use authenticated server-side, expiring leases shared across API processes and workers. Track each browser tab independently. Bind presence to the signed-in session and authorized scope. Validate membership, revocation and session expiry. Derive tenant server-side. Do not store raw session tokens or accept client timestamps as authority.
- **Visible counts as active.** A customer reading a dashboard without clicking remains active. Suggested configurable heartbeat every 30 seconds with a 90-second expiry after the last visible heartbeat. Stop heartbeats when hidden. On explicit logout invalidate the session's leases immediately. Treat closure notifications as best effort. Avoid stacking grace periods. A valid token, open SSE stream or background version poll alone must never maintain presence.
- **Login and return.** Render stored data immediately with its timestamp. On login, visibility restoration or reconnect, renew presence and immediately check each eligible source for missing data. Coalesce equivalent jobs across tabs and users. Fetch missing windows with overlap for late records and corrections. Never wait for the next timer to start catch-up. Never advance checkpoints just because a job started.
- **Scheduling.** Gate automatic provider work at enqueue and again at execution, including delayed retries, legacy schedulers and queued child jobs. Check presence, authorization, connection enabled, effective schedule, approval, cost and rate limits. Recheck before additional provider work in long jobs. Finish in-flight operations safely. Never publish partial replacement windows. No catch-up burst of every missed timer. Keep internal maintenance independent.
- **Controls.** Preserve per-connection/source > provider/source > customer source > customer default > deployment default. Suggested eligible telemetry every 5 minutes and inventory hourly. Respect source publication latency. Honor explicit pause, manual-only and refresh-on-login settings. Default to login catch-up when enabled. A manual refresh works with auto off, respects authorization and budgets, and leaves the scheduled cadence intact.
- **Frontend.** Keep a scoped Refresh button on every data-bearing page and individual tab. Refresh relevant provider data or latest stored/derived results as appropriate. Preserve filters, dates, scroll, pagination and unsaved forms. Show actual data timestamps, progress, retries, no-change and delayed states. Distinguish manual pause from inactivity. Hide misleading countdowns. Never reload the entire page.
- **Publication.** Commit validated data, rollups, checkpoints and durable version consistently before notifying clients. Invalidate affected caches across processes. Verify independent worker-to-API event delivery. In-memory SSE alone cannot bridge processes. Keep lightweight version reconciliation on reconnect and fallback, pause hidden-tab polling and refetch changed scopes only. Measure visible UI update latency against the five-second target.
- **Offline trade-off.** Anomalies and budget alerts may be delayed until return. Report provider retention gaps and incomplete coverage honestly. Continuous monitoring is out of scope.

## Proof required before closing G.1 (still the H acceptance checklist; none observed live yet)

Use an isolated test database, controlled clocks, instrumented fake adapters and actual browser tests. Compare provider call counts and timestamps, not just status codes.

| Scenario | Required observation |
|---|---|
| Two tenants, 5- and 30-minute schedules | Independent due times, no cross-tenant events or data |
| Two visible tabs or users | One fetch per due scope. Closing one leaves the other active |
| Last tab hidden, crashed, closed or offline | After expiry, zero new scheduled provider calls, including previously queued work |
| Logout, revocation or expired session | Invalid heartbeats rejected. Remaining authorized users unaffected |
| Noon checkpoint, return at 5 PM | Stored data first, one incremental catch-up, no duplicates or missing windows |
| Manual refresh with auto off | Correct page/tab scope, no unrelated calls or cadence change |
| Worker restart, missed SSE, interrupted pages | No stale presence revival, recover versions, preserve valid data and checkpoints |
| Live UI | New committed values visible across authorized tabs without reload. Verify stale tab recovery |

Run affected tests first. Existing entry points include `backend/tests/test_phase_05_8g_refresh.py` and `frontend/test/p58g-refresh-coverage.test.ts`. Add behavioral coverage for the revised rule. Preserve unrelated assertions. Use the project virtual environment and documented test configuration.

~~~powershell
& .\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_phase_05_8g_refresh.py -q
npm --prefix frontend test
npm --prefix frontend run lint
npm --prefix frontend run typecheck
npm --prefix frontend run build
~~~

Verify actual Playwright scripts before running. Keep secrets out of screenshots, logs and traces. Record separate live, simulated, skipped and blocked results. A connection test or token resolution does not prove ingestion.

## Financial, authentication and release constraints

- Use full Decimal precision and ROUND_HALF_UP at final presentation. Historical reference only, never hardcode. AWS 33,507 rows USD 3,562.22 and Azure 46,968 rows USD 7,556.25. Combined 80,475 rows round to USD 11,118.48 from raw values. The one-cent display difference was explained. Compare matching cutoffs and cost bases.
- Keep signed corrections, free vs unpriced, DBU/GB/DSU and currencies separate. Avoid adding telemetry estimates to provider charges. Preserve unavailable data as unknown. Historical Azure serving had 53 requests and 16,338 tokens. The earlier 47,037-row live billing snapshot still needs record-level reconciliation against persisted data.
- Azure uses Service Principal. Native AWS uses an authorized development CLI profile temporarily. Dedicated AWS identity and autonomous AssumeRole await organizational approval. Keep both encrypted Databricks PATs independent. No IAM changes, secret rotation, CLI fallback in production, new paid SQL starts or paid inference without authorization. Never request keys in chat.
- Azure AI HTTP 500 was reportedly fixed. Groq was disabled in the last test. HTTP 200 can mean fallback. Preserve the approval gate. Do not force the global mock provider to Groq.
- G reported four backend tests and 28 frontend suites passing. Last full backend run reported 1,313 passed, 69 failed, 10 skipped. A later estimate of 67 failures followed targeted fixes only. Re-run and compare test IDs in H. Do not suppress failures.

## Finish and hand off

Update the project context, refresh docs, coverage matrix and a concise G.1 acceptance record with changed paths, test commands, measured results and blockers. Keep previous evidence dated. Return under 300 words with the next action. Update this file's current phase when the project advances.

Roadmap after G.1 — 05.8-H integrated acceptance and regression closure, 05.9 freeze after review, 06 React + TypeScript + Vite migration, 07 dashboard completion, 08 full FOCUS standardization. Preserve existing FOCUS exports in the meantime. Stop after the requested phase.
