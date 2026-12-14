# Frontend IT Handover — Bizmetric Unified Cloud FinOps Platform

## 1. Single Deployment Branch Policy

- **Repository:** `cloud-recommender-poc`
- **Production Deployment Branch:** `main` (**single deployment branch for both frontend and backend**)
- **Historical Release Checkpoint:** `release/phase-1-v1.0.0` (preserved as historical checkpoint)
- **Frontend Directory:** `frontend/`
- **Deployment Target:** Bizmetric Central Platform
- **Deployment Owner:** IT Department

## 2. Runtime & Build Configuration

- **Runtime:** Node.js 20+ (Linux)
- **Next.js Output Mode:** `output: "standalone"` (verified in `frontend/next.config.mjs`)

```bash
git checkout main
git pull origin main
cd frontend
npm ci
npm run build
# Standalone entrypoint:
node .next/standalone/server.js
```
*(Copy `.next/static` and `public/` into `.next/standalone/.next/static` and `.next/standalone/public` if deploying the standalone directory directly.)*

## 3. Same-Origin API Proxy Architecture

`frontend/next.config.mjs` proxies browser requests on the frontend origin to the backend Web App using `INTERNAL_BACKEND_URL`:
- `/api/:path*` -> `${INTERNAL_BACKEND_URL}/api/:path*`
- `/health` & `/health/:path*` -> `${INTERNAL_BACKEND_URL}/health...`
- `/docs` & `/openapi.json` -> `${INTERNAL_BACKEND_URL}/...`

## 4. Required Frontend Environment Variables

| Variable | Value |
| :--- | :--- |
| `NODE_ENV` | `production` |
| `INTERNAL_BACKEND_URL` | `https://wa-unified-cloud-finops-h8dkabdpabbdasam.centralindia-01.azurewebsites.net` |
| `PORT` | `3000` (or `WEBSITES_PORT=3000`) |

## 5. Coordinated Deployment & Audit Record

1. Deploy `frontend/` and `backend/` from the same approved `main` commit SHA.
2. Record the deployed Git commit SHA, application version (`1.0.0-phase1`), deployment timestamp (UTC), and build artifact checksum.
3. Add the assigned production frontend HTTPS origin (`https://<PRODUCTION_FRONTEND_HOST>`) to backend `CORS_ORIGINS`.
