# Phase 05.8-G Acceptance Report — Customer-Configurable Automatic Refresh & Universal Manual Refresh

**Date:** 2026-12-17  
**Branch:** `feat/databricks-integration`  
**Alembic Head:** `2026_12_17_0030`  

## 1. Delivered Capabilities

1. **PostgreSQL Persistence & RLS (Migration `0030`)**: Added `customer_refresh_settings` and `finops_refresh_history` with tenant-scoped indexes, `ENABLE/FORCE ROW LEVEL SECURITY`, `tenant_isolation_policy`, and `finops_app_runtime` DML grants.
2. **Backend Orchestration & SSE**: Implemented `RefreshOrchestratorService` (`schemas/refresh.py`, `services/refresh_orchestrator.py`, `api/routes/refresh.py`) mounted at `/api/v1/refresh/*` (`/settings`, `/settings/reset`, `/pause`, `/resume`, `/trigger`, `/history`, `/version`, `/events` SSE).
3. **Worker Daemon Integration**: Wired `FinopsWorkerDaemon` (`worker_daemon.py`) to honor per-customer `auto_refresh_enabled`, `paused_until`, and precedence-resolved intervals, record `FinopsRefreshHistoryModel`, increment `data_publication_version`, and broadcast SSE `data_published` events without requiring an open browser.
4. **Frontend Sync & Universal Refresh Controls**: Created `RefreshCoordinatorProvider`, `useRefreshManager`, and `useDataPublicationVersion` (`frontend/src/lib/refreshCoordinator.tsx`), plus reusable `RefreshButton`, `DataFreshnessBadge`, `RefreshStatusIndicator`, `RefreshSettingsPanel`, and `RefreshHistoryTable` (`frontend/src/components/shared/RefreshControls.tsx`). Added `Data Refresh & Sync` in `SettingsView` and wired `<RefreshButton />` + `useRefreshManager` across all data-bearing pages and tabs without `window.location.reload()`.

## 2. Verification Results

- **Backend Phase 05.8-G Suite** (`tests/test_phase_05_8g_refresh.py`): **4/4 PASSED** (customer A 5m vs customer B 30m isolation & precedence; browser-closed worker scheduling, pause, history & SSE broadcast; rapid manual coalescing & disabled connection guard; PostgreSQL RLS enabled on both tables).
- **Backend Lint** (`ruff check` on all Phase 05.8-G files): **All checks passed (0 errors)**.
- **Frontend Test Suite** (`npm test`): **28/28 suites PASSED** (including `p58g-refresh-coverage.test.ts`).
- **Frontend Typecheck, Lint & Production Build**: Verified (`tsc --noEmit`, `next lint`, `next build`).


## G.1 verification record (17 Dec 2026, Phase H)

- Verified present: migration 0031, `/api/v1/refresh/presence/{heartbeat,logout}`, orchestrator presence methods, worker presence gating at schedule and execute time, frontend heartbeat/visibility handling.
- Presence lease key is derived server-side from tenant, user, token `sid`/`uti` and client tab ID (`api/routes/refresh.py`).
- Results: `test_phase_05_8g1_presence.py` + `test_phase_05_8g_refresh.py` 7 passed; frontend 28 suites, typecheck, lint passed.
- Not verified: live multi-tab Playwright, full backend suite count, two-tenant and 5 PM catch-up scenarios against a real database.
