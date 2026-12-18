# Customer-Configurable Automatic Refresh Cycle (Phase 05.8-G)

## 1. Configuration Architecture & Precedence

Each tenant has an independent PostgreSQL record in `customer_refresh_settings` (Migration `2026_12_17_0030`, protected by PostgreSQL Row-Level Security for `finops_app_runtime`).

Resolution precedence (`RefreshOrchestratorService.resolve_effective_interval`):

```
Connection/Source Override
  > Provider/Source Override
    > Customer Source Setting
      > Customer Default Interval
        > Deployment Default
```

Supported intervals: `300s` (5m), `600s` (10m), `900s` (15m), `1800s` (30m), `3600s` (1h), `7200s` (2h), `14400s` (4h), `21600s` (6h), `43200s` (12h), `86400s` (24h), `0` (Manual only).

## 2. Backend Refresh & Worker Orchestration

- **Settings API**: `GET/PUT /api/v1/refresh/settings`, `POST /api/v1/refresh/settings/reset`, `POST /api/v1/refresh/pause`, `POST /api/v1/refresh/resume`.
- **Scoped Manual Trigger**: `POST /api/v1/refresh/trigger` with `trigger_type` (`MANUAL_PAGE`, `MANUAL_TAB`, `LOGIN`, `INITIAL_BACKFILL`, `SCHEDULED`, `RETRY`, `RECONCILIATION`).
- **Coalescing & Guards**: Rapid duplicate requests within the active coalescing window are merged; disabled connections return `DISABLED` without dispatching provider calls.
- **Worker Integration**: `FinopsWorkerDaemon.schedule_due_streams` reads per-tenant `CustomerRefreshSettingsModel`, skips disabled/paused tenants, and honors per-source effective intervals. Upon job completion, `_execute_claimed` records `FinopsRefreshHistoryModel`, increments `data_publication_version`, and broadcasts a `data_published` event via SSE.

## 3. Frontend Automatic Synchronization

- `RefreshCoordinatorProvider` (`frontend/src/lib/refreshCoordinator.tsx`) subscribes to `/api/v1/refresh/events` (SSE) with a 5-second visibility-aware `/api/v1/refresh/version` poll fallback.
- `useRefreshManager` re-fetches active views automatically when `data_publication_version` advances (without `window.location.reload()`), preserving active filters, dates, scroll position, and unsaved forms. Inactive tabs mark themselves dirty and refresh immediately upon activation.

## 4. Active Session-Based Refresh Mode (Phase 05.8-G.1)

- **Default Mode (`ACTIVE_SESSION_ONLY`)**: Scheduled cloud ingestion runs only while at least one authorized user session for the tenant has an active presence lease (`customer_active_sessions`, Migration `2026_12_17_0031` with RLS).
- **Presence & Visibility**: `RefreshCoordinatorProvider` sends `/api/v1/refresh/presence/heartbeat` every `30s` while visible (`presence_timeout_seconds = 90`, `hidden_grace_seconds = 90`), sends `"hidden"` and pauses polling when hidden, sends `"closing"` on `pagehide`, and calls `/api/v1/refresh/presence/logout` on sign-out.
- **Login & Return Catch-Up**: When the first active session appears for an inactive tenant (`refresh_on_login = true`), `record_heartbeat` immediately triggers incremental `LOGIN` catch-up from checkpoints.
- **Double-Check Before Execution**: Both `FinopsWorkerDaemon.schedule_due_streams` and `_execute_claimed` verify `has_active_session` before calling any provider handler; queued jobs for inactive tenants pause as `PAUSED_INACTIVE` without provider calls.
