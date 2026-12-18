# Phase 05.8-H.1 Decision 4: isolated browser acceptance of G.1 active-session refresh

17 Dec 2026. The final run (run 3) passed 42 of 43 checks in 375 s. Raw results are in `p58h1_results.json` and `p58h1_spec_run3.log`. Worker ticks are in `worker_events.jsonl`, and screenshots are `01`–`05_*.png`.

## Environment (live, isolated)
- **Database:** the temporary PostgreSQL database `finops_h1_e2e_077ef972` on localhost:5432, migrated with `alembic upgrade head` to `2026_12_17_0031`. That database was the only one touched. The app and worker connected as a temporary `NOBYPASSRLS` login role, so forced tenant RLS was really enforced. Both the database and the role were dropped after the run.
- **Processes:** real FastAPI (uvicorn :8131), a real Next.js dev server (:3131, dist `.next-h1e2e`, rewrites to :8131), headless system Chrome, and an independent worker process (`scratch/e2e_h1/worker_runner.py`). The worker ran the real `FinopsWorkerDaemon` (`schedule_due_streams` + `run_once`) with the env-gated fake provider `services/testing/fake_provider.py`. That module is off by default and refuses `APP_ENV=production`.
- **Isolation:**
  - Processes started with an explicit environment and `APP_ENV=testing`, so `default_env_files()` loads no `.env`.
  - No real credentials were used. `NEXT_PUBLIC_API_URL=/api/v1` overrode `frontend/.env.local`, which points at the developer API.
  - `HTTP(S)_PROXY=http://127.0.0.1:9` with `NO_PROXY=localhost,127.0.0.1` blocked outbound traffic. AWS, Azure and Databricks config paths pointed to empty locations.
  - The browser made 0 requests outside the isolated origin. The API log shows no outbound provider attempts.
- **Identities:** synthetic app-session users. `h1-tenant-a` had alice, adam (FinOpsAdmin) and vera (FinOpsViewer); `h1-tenant-b` had bob. Each tenant had one synthetic Databricks connection with no secret.
- **Tuned settings (set through the API):** heartbeat 10 s, presence timeout 30 s, hidden grace 10 s. Per-connection interval was 20 s for A and 45 s for B. Worker poll 2 s, lease 20 s.

## Results (run 3)
| Scenario | Result | Observation |
|---|---|---|
| Two tenants, independent schedules | PASS | A made 5 calls in 95 s (gaps 20–21 s). B made 2 calls (gap 47 s). Every call used the tenant's own connection. |
| Heartbeats | PASS | Visible tab sent 9 heartbeats at 10 s gaps, all 200. The lease stayed live. |
| Multiple users and tabs | PASS | 3 leases for A (alice ×2 tabs, adam). Still 2 calls in 45 s, i.e. one per due scope. |
| Manual page refresh | PASS | `/refresh/trigger` returned 200. Two MANUAL_PAGE rows, no provider job, cadence unchanged. |
| Live UI without reload | PASS* | Worker publications reached the DOM in 0.4–4.9 s via the version poll. Another user's tab saw the manual publication only after 10.7 s, which misses the 5 s target. |
| SSE / fallback | PASS (honest) | API-process events arrive over SSE. 0 of 5 worker publications arrived over SSE: the broadcast is in-memory in the worker process. The 5 s `/refresh/version` poll delivered all of them. SSE reconnected 11 s after an API restart, and the version reconciled to the DB value. |
| Cross-tenant | PASS | B received only its own frames. B's version did not move on A's refresh. |
| Logout / revocation | PASS* | Heartbeats after sign-out returned 401, and a replayed revoked cookie returned 401. Explicit `/presence/logout` removed the lease in 441 ms. However, UI sign-out does not call it, so the lease lasted until expiry (22 s). The remaining user kept A refreshing. |
| Last tab closed | PASS | A's presence ended ≤10.1 s after the last close. 0 provider calls for 60 s after that. |
| Hidden tab | PASS | Lease expired 9.8 s after hide, followed by 0 calls. The tab sent one `hidden` heartbeat, then no visible heartbeats and no polls. On return, B made one catch-up call after 1.3 s. |
| Previously queued jobs | PASS | Injected QUEUED jobs stayed QUEUED with attempts=1 while inactive. |
| Login catch-up | PASS | alice and adam logged in together. Result: one provider call 7.1 s after login, 3 LOGIN rows (one per source), no duplicate job row. |
| No duplicates | PASS | 0 duplicate job rows. 20 calls, each a unique job generation. |
| Worker restart | PASS | Hard-killed the worker and left a stale RUNNING lease. The new worker reclaimed it after expiry and parked it as QUEUED (not executed) while inactive, with 0 calls. On return it ran once. |
| Viewer authorization | FAIL | FinOpsViewer heartbeat was 200 (`core/auth.py` was changed concurrently by another agent), but `/refresh/trigger` returned 403. |

## Defects fixed during this run
1. `refresh_orchestrator.py`: `session.refresh()` after `commit()` ran without tenant context. With a non-bypass role, heartbeat, settings, reset and pause returned 503 (`InvalidRequestError`). Fix: re-bind the tenant context before refreshing.
2. `worker_daemon.py`: the inactivity park used up a job attempt on every tick, so queued jobs reached `max_attempts` and could never catch up. Fix: give the attempt back.
3. `refresh.py`: the presence lease key ignored the app-session id for cookie users. Fix: fall back to `user.session_id`.
4. `refresh.py`: the SSE stream was gzip-buffered by the Next.js proxy, so no frames reached the browser. Fix: added `Cache-Control: no-cache, no-transform` and `X-Accel-Buffering: no`.
5. `refreshCoordinator.tsx`:
   - SSE used named-event listeners, but the API sends unnamed frames, so nothing was handled. Now uses `onmessage`.
   - A stream rejected before sign-in was never reopened. Now reconnects after 5 s.
   - On `connected`, reconcile the version.
   - The 30 s heartbeat was hard-coded. Now uses the tenant's heartbeat setting, retries in 5 s after a rejection, and reloads settings on first acceptance.
   - Added a hidden test probe element.

## Open (outside this agent's files)
- `core/auth.py`: add `refresh.trigger_scoped_refresh` to `USER_NON_GET_ENDPOINTS` if viewers should be able to refresh manually (policy decision).
- `app/page.tsx` `handleSignOut`: call `logoutPresence()` before `/auth/logout`.
- An event bridge from worker to API is still needed (for example PostgreSQL LISTEN/NOTIFY). Today, worker publications reach clients only through the 5 s poll.
- Worker CLI: `_run_cli` only polls tenant `"default"`, never calls `schedule_due_streams`, and has no job handler. The acceptance run used `worker_runner.py` instead.
- `workspace_service.py` hard-codes two development Databricks workspaces (IDs and URLs, no secrets). They are listed for every tenant, including the synthetic ones (see screenshots).
- Each tab holds one SSE connection. Over HTTP/1.1 (6 connections per host), many tabs can stall API calls, so production should serve over HTTP/2.
- `trigger_scoped_refresh` writes history and bumps the version only. Manual and login refreshes do not enqueue provider jobs: provider catch-up comes from the worker's next tick.
- Not verified: real provider data rendering (no synthetic dataset), behavior under a controlled clock, and a production `next build` (only the dev server was used).

## Reproduce
```
backend/.venv/Scripts/python.exe scratch/e2e_h1/setup_db.py create
backend/.venv/Scripts/python.exe scratch/e2e_h1/services.py start api
backend/.venv/Scripts/python.exe scratch/e2e_h1/services.py start web
cd frontend && E2E_BASE_URL=http://127.0.0.1:3131 node e2e/p58h1-active-session.acceptance.mjs
backend/.venv/Scripts/python.exe scratch/e2e_h1/services.py stop all
backend/.venv/Scripts/python.exe scratch/e2e_h1/setup_db.py drop
```
