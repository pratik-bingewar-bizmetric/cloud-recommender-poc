# Phase 06.6 — Performance, Security & API Optimization

**Date:** 21 Dec 2026  
**Scope:** `frontend-vite/` (`AppRoutes.tsx`, `vite.config.ts`, `api.ts`, `refreshCoordinator.tsx`, `useDatabricksConnection.ts`)

## 1. Bundle & Code-Splitting Measurements
Implemented route-level `React.lazy` + `Suspense` across all 13 page routes in `frontend-vite/src/routes/AppRoutes.tsx` and vendor `manualChunks` in `frontend-vite/vite.config.ts` (`vendor-react`, `vendor-icons`, `vendor-cytoscape`, `vendor-mermaid`, `vendor-charts`, `vendor-export`).

| Metric | Before | After | Improvement |
|---|---:|---:|---:|
| Initial Entry JS (`index-*.js`) | 1,527.85 kB (347.50 kB gz) | 116.52 kB (29.17 kB gz) | **-92.4% raw / -91.6% gz** |
| Route Chunks | Bundled in entry | 0.54 kB – 334.65 kB (lazy) | Loaded on demand |

## 2. Request Lifecycle & Refresh Architecture
- **In-flight GET deduplication:** `appFetch` shares identical concurrent `GET` requests via `inFlightGets` + `res.clone()`, respecting per-caller `AbortSignal`s and `30s` (`25s` test-connection) timeouts.
- **Auth & 401/403/404 circuit breakers:** Heartbeats wait for authenticated session (`finops:auth-changed` / `finops_csrf`), never retry 401/403, and `useDatabricksConnection` halts polling on 401/403/404.
- **SSE + Fallback Polling:** `EventSource` uses same-origin `/api/v1/refresh/events` with `{ withCredentials: true }`; 5s `/refresh/version` fallback polling runs only when SSE has not confirmed live frame delivery (`sseFrameReceivedRef`) and is paused when hidden.
- **Cross-tab coalescing:** `BroadcastChannel("finops-publication-version")` shares observed versions across tabs within the same tenant.

## 3. Security Verification
- Zero credentials in `localStorage`/`sessionStorage`; HttpOnly `finops_session` + `X-CSRF-Token` enforced.
- `vite.config.ts` reads `INTERNAL_BACKEND_URL` server-side only (never embedded in `VITE_*` bundle).
- PostgreSQL forced RLS (Alembic `0033`) and `resolve_authorized_connection` cross-tenant 404 isolation preserved.
