# Phase 06.7 — React + Vite Cutover Runbook

- **System:** DBX-FINOPS / Cloud Recommender POC
- **Target:** `frontend-vite/` (React 18 + Vite 7 SPA) on port `3000` (with `5173` for side-by-side validation)
- **Backend:** FastAPI (`127.0.0.1:8000`) + Independent FinOps Worker (`cloud_recommender.workers.finops_worker`)
- **Rollback Reference:** `frontend/` (Next.js 14, retained untouched for one-command rollback; git tag `v05.9-freeze-rc1`)

---

## 1. Reverse Proxy Configuration (Production / Staging / Port 3000)

In production and staging, a single reverse proxy (Nginx, Caddy, or IIS/ARR) terminates TLS/HTTP on the public origin and routes `/api` and `/health` to FastAPI while serving the built `frontend-vite/dist/` static bundle with SPA fallback.

### Routing Contract

| Path / Prefix | Target | Notes |
|---|---|---|
| `/api/` | `http://127.0.0.1:8000` | Same-origin proxy preserves `HttpOnly` session cookies and CSRF headers (`X-CSRF-Token`). |
| `/api/v1/refresh/events` | `http://127.0.0.1:8000` | Server-Sent Events (SSE) stream. Disable proxy buffering (`proxy_buffering off`) and chunked-transfer timeouts. |
| `/api/v1/auth/microsoft/callback` | `http://127.0.0.1:8000` | Backend OAuth callback: validates `state` + `finops_ms_oauth_binding` cookie, sets session cookie, and redirects to SPA (`/auth/microsoft/callback` or `/dashboard`). |
| `/health` | `http://127.0.0.1:8000` | FastAPI liveness probe (`{"status":"ok",...}`). |
| `/assets/` | `frontend-vite/dist/assets/` | Content-hashed Vite JS/CSS chunks (`Cache-Control: public, max-age=31536000, immutable`). |
| `/icons/`, `/bizmetric-logo.png`, `/favicon.ico`, `/manifest.webmanifest` | `frontend-vite/dist/` | Static public assets copied from `frontend-vite/public/`. |
| `/sw-notifications.js` | `frontend-vite/dist/sw-notifications.js` | Web Push service worker (`Cache-Control: no-cache` so browsers always revalidate). |
| `/auth/callback`, `/auth/microsoft/callback`, `/dashboard`, `/finops`, `/databricks`, `/aws`, `/connections`, `/configuration`, `/inventory`, `/architect`, `/compare`, `/monitoring`, `/access-requests`, `/settings`, `/login`, `/ui-kit` | `frontend-vite/dist/index.html` | SPA fallback (`try_files $uri $uri/ /index.html;`) for deep-link browser reloads. |

### Reference Nginx Configuration

```nginx
server {
    listen 3000;
    server_name localhost;

    root /path/to/cloud-recommender-poc/frontend-vite/dist;
    index index.html;

    # 1. FastAPI Backend API & OAuth Callback Preservation
    location /api/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;

        # Preserve Host & forwarding headers for same-origin cookies and OAuth redirect_uri
        proxy_set_header Host $http_host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Connection "";

        # Required for SSE (/api/v1/refresh/events)
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 3600s;
    }

    # 2. FastAPI Liveness Probe
    location = /health {
        proxy_pass http://127.0.0.1:8000/health;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
    }

    # 3. Hashed Static Assets (Immutable Cache)
    location /assets/ {
        try_files $uri =404;
        add_header Cache-Control "public, max-age=31536000, immutable";
    }

    # 4. Service Worker & Web Manifest (No-Cache Revalidation)
    location = /sw-notifications.js {
        try_files $uri =404;
        add_header Cache-Control "no-cache, no-store, must-revalidate";
    }

    location = /index.html {
        add_header Cache-Control "no-cache, no-store, must-revalidate";
    }

    # 5. SPA Fallback for Deep-Link Browser Reloads & Client OAuth Routes
    location / {
        try_files $uri $uri/ /index.html;
    }
}
```

> **Important:** In `vite.config.ts` (dev/preview mode), `server.proxy` already forwards `/api` and `/health` to `INTERNAL_BACKEND_URL` (default `http://127.0.0.1:8000`) with `changeOrigin: false` so same-origin `HttpOnly` cookies and CSRF behave identically to production.

---

## 2. Controlled Cutover Procedure (Serving React on Port 3000)

`frontend/` (Next.js) remains untouched on disk as the rollback reference.

### Step 1: Pre-Cutover Verification

Run the `frontend-vite` quality gates before switching traffic:

```powershell
npm --prefix frontend-vite run typecheck
npm --prefix frontend-vite run lint
npm --prefix frontend-vite run test
npm --prefix frontend-vite run build
npm --prefix frontend-vite run check:conventions
npm --prefix frontend-vite run check:secrets
```

Verify Alembic schema compatibility from `backend/`:

```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m alembic current
Pop-Location
```

### Step 2: Side-by-Side Validation (Optional, Port 5173)

If Next.js is still serving on port `3000`, launch React on port `5173` without disturbing port `3000`:

```powershell
.\scripts\start-finops.ps1 -FrontendPort 5173 -NoBrowser
.\scripts\check-finops-health.ps1 -FrontendPort 5173
```

### Step 3: Cutover to Port 3000

1. If Next.js (`frontend/`) is currently bound to port `3000`, stop the Next.js process (for example, `.\startup.bat stop` or stop the Next.js terminal).
2. Start the React + FastAPI + Worker stack on port `3000`:

```powershell
.\scripts\start-finops.ps1 -FrontendPort 3000
```

This script:
- Verifies PostgreSQL reachability (`DATABASE_URL` or `127.0.0.1:5432`).
- Checks `alembic current` in `backend/`.
- Starts or reuses FastAPI (`127.0.0.1:8000`).
- Starts or reuses `cloud_recommender.workers.finops_worker`.
- Starts or reuses React Vite (`frontend-vite`) on port `3000`.
- Records only owned PIDs in `.finops-pids.json` (gitignored).

*(For static production serving behind Nginx/Caddy instead of Vite dev server, point the reverse proxy `root` to `frontend-vite/dist` after running `npm --prefix frontend-vite run build`.)*

### Step 4: Post-Cutover Smoke Verification

```powershell
.\scripts\check-finops-health.ps1 -FrontendPort 3000
```

Confirm in the browser (`http://localhost:3000`):
1. Login succeeds and `GET /api/v1/auth/me` returns `200`.
2. Deep-link reload (e.g., `F5` on `/finops` and `/databricks`) renders without `404`.
3. SSE stream `GET /api/v1/refresh/events` connects (`200`, `text/event-stream`).
4. Microsoft OAuth callback (`/auth/microsoft/callback`) completes and redirects to `/dashboard` when enabled.

---

## 3. One-Command Rollback Procedure

If any issue is detected after cutover, revert to the retained Next.js (`frontend/`) build on port `3000`:

### Local / PowerShell Stack Rollback (One Command)

```powershell
.\scripts\stop-finops.ps1; .\startup.bat start
```

`.\scripts\stop-finops.ps1` stops **only** the owned processes recorded in `.finops-pids.json`, and `.\startup.bat start` brings Next.js (`frontend/`) back on port `3000` (reusing PostgreSQL and FastAPI if already running).

### Reverse Proxy Rollback (Production / Nginx)

Update the Nginx `root` / upstream back to the Next.js server on port `3000` and reload without downtime:

```bash
nginx -t && systemctl reload nginx
```

If a full repository restore is ever required, the pre-migration baseline is preserved at git tag `v05.9-freeze-rc1`.
