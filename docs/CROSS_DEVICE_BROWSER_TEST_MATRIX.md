# Cross-Device Browser & Verification Matrix (Phase R1)

> **Date:** 2 December 2026  
> **Note on Verification Scope:** Automated TypeScript, ESLint, Next.js production build, backend `pytest`, and live same-origin HTTP endpoint checks were executed directly. Live interactive Chrome DevTools viewport emulation was blocked by missing `DevToolsActivePort` (Chrome remote debugging not running), and physical mobile device testing over external HTTPS tunnel remains blocked by Zscaler policy awaiting IT approval.

---

## 1. Automated Build & Test Matrix

| Check | Command | Result | Notes |
| :--- | :--- | :--- | :--- |
| **Frontend TypeScript** | `npm --prefix frontend run typecheck` | **PASS (Exit 0)** | Zero TypeScript errors after all Phase R1 edits. |
| **Frontend ESLint** | `npm --prefix frontend run lint` | **PASS (Exit 0)** | `No ESLint warnings or errors`. |
| **Frontend Production Build** | `npm --prefix frontend run build` | **PASS (Exit 0)** | Static/SSR build succeeded (`/` bundle `218 kB`, First Load JS `307 kB`). |
| **Frontend Unit Tests** | `npm --prefix frontend test` | **PASS (19/19 suites)** | Resolved outdated assertion in `test/resource-selection.test.ts` (`"Continue to Home"`). All 19 suites passed with 0 failures. |
| **Backend Pytest Suite** | `backend/.venv/Scripts/pytest.exe backend/tests/test_phase_n1_web_push.py backend/tests/test_phase_d6_optimization.py backend/tests/test_phase_u3_scope_authorization.py backend/tests/test_phase_u4_aws_monitoring_integration.py -v` | **PASS (24/24)** | Passed in 32.94s (N1 + D6 + U3 + U4). |

---

## 2. Live HTTP & Same-Origin Proxy Verification

| Endpoint | Status | Notes |
| :--- | :--- | :--- |
| `http://127.0.0.1:8000/health` | **200 OK** | FastAPI backend healthy. |
| `http://localhost:3000/` | **200 OK** | Next.js frontend renders cleanly. |
| `http://localhost:3000/api/v1/notifications/push/config` | **200 OK** | Same-origin `/api/v1` proxy to FastAPI verified. |
| `http://localhost:3000/sw-notifications.js` | **200 OK** | Web Push Service Worker served. |
| `http://localhost:3000/manifest.webmanifest` | **200 OK** | PWA Web App Manifest served. |

---

## 3. Target Viewport Matrix (CSS & Layout Architecture)

| Viewport Class | Dimensions | Layout Expectations | Verification Status |
| :--- | :--- | :--- | :--- |
| **Mobile Small** | `320×568` | Single-column grids (`grid-cols-1`), `grid-cols-2` validation steps, full-width bottom-sheet notification simulator, zero clipped header titles. | Code-verified; live browser emulation pending Chrome remote debugging. |
| **Mobile Standard** | `375×812` | Mobile card lists (`md:hidden`) for Databricks Jobs & AWS Resources, `>= 44×44px` touch targets, `env(safe-area-inset-bottom)` on floating buttons & modals. | Code-verified; live browser emulation pending Chrome remote debugging. |
| **Tablet Portrait** | `768×1024` | Desktop tables (`md:block`), `92vw × 88dvh` `DatabricksJobDetailsModal`, side-by-side Task Inspector. | Code-verified; live browser emulation pending Chrome remote debugging. |
| **Laptop / Desktop / Ultrawide** | `1280×800`, `1920×1080`, `2560×1440` | Persistent collapsible `Sidebar`, `420px` floating notification popover, bounded readable layout containers. | Code-verified; live browser emulation pending Chrome remote debugging. |
| **Physical Mobile Devices** | Android Chrome & iPhone Safari (Home Screen PWA) | Same-origin `/api/v1` proxy + VAPID Web Push over organization-approved HTTPS origin. | **Blocked externally** (ngrok HTTPS tunnel blocked by Zscaler; awaiting IT-approved HTTPS origin). |

