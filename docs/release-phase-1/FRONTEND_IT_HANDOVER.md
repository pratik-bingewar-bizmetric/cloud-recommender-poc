# Frontend IT Handover — Bizmetric Unified Cloud FinOps Platform

## 1. Source & Build Target

- **Repository Branch:** `release/phase-1-v1.0.0` (commit `b6d95cb263f4e22e20541df80acb06297b1f3859`)
- **Frontend Directory:** `frontend/`
- **Runtime:** Azure App Service Linux, **Node.js 20+**
- **Next.js Output Mode:** `output: "standalone"` (verified in `frontend/next.config.mjs`)

## 2. Same-Origin API Proxy Architecture

`frontend/next.config.mjs` proxies browser requests on the frontend origin directly to the backend Web App over server-side rewrites using `INTERNAL_BACKEND_URL`:
- `/api/:path*` -> `${INTERNAL_BACKEND_URL}/api/:path*`
- `/health` & `/health/:path*` -> `${INTERNAL_BACKEND_URL}/health...`
- `/docs` & `/openapi.json` -> `${INTERNAL_BACKEND_URL}/...`

Because cookies (`SESSION_SECRET` HTTP-only session + CSRF cookie) are issued on the same origin via the Next.js proxy, **no direct browser-to-backend CORS calls are needed** when `INTERNAL_BACKEND_URL` is configured.

## 3. Required Frontend App Settings

| Variable | Value |
| :--- | :--- |
| `NODE_ENV` | `production` |
| `INTERNAL_BACKEND_URL` | `https://wa-unified-cloud-finops-h8dkabdpabbdasam.centralindia-01.azurewebsites.net` |
| `PORT` | `3000` (or `WEBSITES_PORT=3000`) |

## 4. Build & Startup Commands

```bash
cd frontend
npm ci
npm run build
# Standalone server entrypoint:
node .next/standalone/server.js
```
*(Ensure `.next/static` and `public/` are copied into `.next/standalone/.next/static` and `.next/standalone/public` if deploying the standalone folder directly.)*

## 5. Backend CORS Alignment

Once IT assigns the production frontend HTTPS hostname (e.g. `https://finops.bizmetric.com`), add it to the backend Web App `CORS_ORIGINS` setting (comma-separated, `https://` only).
