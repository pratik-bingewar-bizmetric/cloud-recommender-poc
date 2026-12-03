# Phase D9.1 — Runtime Restart and Preliminary Functional Acceptance Report

> **Date:** 2 December 2026  
> **Repository:** `cloud-recommender-poc` (`feature/unified-multicloud-platform`)  
> **Runtime Status:** Local FastAPI (`http://127.0.0.1:8000`) and Next.js (`http://localhost:3000`) running persistently.

---

## 1. Infrastructure, Database & Same-Origin Verification

| Check | Result | Evidence |
| :--- | :--- | :--- |
| **PostgreSQL Connectivity** | **Live Verified** | `DB_CONNECTED=True` |
| **Alembic Revision** | **Live Verified** | `2026_12_02_0010` (Phase D9 tables active) |
| **Backend Health (`127.0.0.1:8000/health`)** | **Live Verified (200 OK)** | `{"status": "ok", "service": "cloud-recommender-poc", "environment": "development"}` |
| **Same-Origin Proxy (`/api/v1/health`)** | **Live Verified (200 OK)** | Proxied cleanly through `http://localhost:3000` |
| **Phase N1 Push Config (`/api/v1/notifications/push/config`)** | **Live Verified (200 OK)** | `enabled: true`, `configured: true`, VAPID public key present |

---

## 2. Phase D9 Live API & Synthetic Lifecycle Verification

- **`GET /api/v1/workload-optimization/capabilities`:** **200 OK** (**18** provider/workload capability matrix entries returned).
- **`GET /api/v1/workload-optimization/workloads`:** **200 OK** (`total_persisted_workloads: 0` under `local-dev-user` scope when no workspace connection is synced for `local-dev-user`).
- **Synthetic Isolated Access Request Lifecycle (`POST /api/v1/access-requests` -> `approve` -> `revalidate` -> `cancel`):**
  - Created `AR-20261202-39E6E2` (**201 Created**), `initial_status: AWAITING_APPROVAL`, `email_delivery_status: ACCEPTED_BY_MAIL_SERVICE` (mock outbox).
  - `GET /api/v1/access-requests/{id}`: **200 OK**; `GET .../timeline`: **200 OK** (`3` audit events).
  - `POST .../approve`: **200 OK** -> `APPROVED_PENDING_GRANT`.
  - `POST .../revalidate` (without IAM grant): **200 OK** -> `ACCESS_VERIFICATION_PENDING`, `verified_count: 0` (confirming approval alone does NOT mark cloud access as granted).
  - `POST .../cancel`: **200 OK** (synthetic test record cleanly cancelled).

---

## 3. Browser Acceptance & Issue Caught During Verification

- **Build Error Caught & Resolved:** Initial headless Chrome screenshot (`d9_1_desktop_1366x768_home.png`) exposed a Next.js dev compile error (`listNormalizedWorkloads is defined multiple times` in `frontend/src/lib/api.ts`). Deduplicated `frontend/src/lib/api.ts` so `listNormalizedWorkloads` is defined once at line 1825, and re-verified.
- **Re-Verified Browser Output (`http://localhost:3000/`):**
  - Desktop (`1366×768`): `overflowX: false`, **0 console errors**, `Cloud Connection Management` & `Strictly Read-Only • Zero-Execution Policy` rendered cleanly.
  - Mobile (`390×844`): `home_mobile_no_overflow: true`, **0 console errors**, responsive stacked layout verified via PNG screenshot.

---

## 4. Explicit Status Classification

- **Implemented:** Unified Multi-Cloud Workload Optimization, Capability Matrix, Permission Intelligence, Owner Resolution, 8 PostgreSQL tables (`2026_12_02_0010`), Email Outbox (`mock`/`smtp`/`graph`), Owner Approval Portal, Permission Revalidation, `AccessRequestModal.tsx`, `AccessRequestCenterView.tsx`, and `DatabricksJobDetailsModal.tsx` Permissions card.
- **Automated Verified:** Backend `pytest` (`test_phase_d9_workload_access_requests.py`, `N1`, `D6`, `U3` — **19/19 passed**), frontend `typecheck`, `lint`, `next build`, and **19/19 frontend test suites**.
- **Live API Verified:** `/health`, `/api/v1/health`, `/api/v1/notifications/push/config`, `/api/v1/workload-optimization/capabilities` (18 entries), `/api/v1/workload-optimization/workloads`, and full synthetic `/api/v1/access-requests` lifecycle (`AR-20261202-39E6E2`).
- **Browser Verified:** `http://localhost:3000/` on `1366×768` desktop and `390×844` mobile (`overflowX: false`, 0 console errors) after deduplicating `api.ts`.
- **Not Yet Verified (Interactive Browser Inside Active Workspace):** Interactive browser clicks inside `DatabricksJobDetailsModal` Permissions & Access Availability, `AccessRequestModal`, and `AccessRequestCenterView` (pending selection of an active synced cloud connection in the browser session).
- **Blocked by External Dependencies:** Live organizational SMTP/Graph mail delivery (awaiting approved relay/mailbox credentials), Azure Databricks / Entra SP live workspace credentials, and physical mobile Web Push HTTPS origin (ngrok blocked by Zscaler).

