# Phase 06.0 — Frontend architecture audit (Next.js → React + Vite)

18 Dec 2026 · branch `feat/react-vite-migration` · baseline `0edc381` · freeze tag `v05.9-freeze-rc1`.
Audit and planning only — no source, dependency, database or git changes. Reuses H.2/05.9 evidence.

## Headline

The `frontend/` app is already a **client-side SPA on the App Router**: **2 pages, 1 layout, 0 API
routes, 0 server components, no middleware**. 105 files carry `use client`; nothing uses `use
server`/`server-only`. Migration complexity is therefore **LOW** — the Next.js coupling is 5 files
plus config/env, while all 96 components and 27 `lib/` modules are framework-agnostic and reuse as-is.

## Inventory (exact)

| Area | Count / paths |
|---|---|
| `.tsx` / `.ts` under `src/` | 101 / 41 |
| Pages | `src/app/page.tsx` (main SPA), `src/app/ui-kit/page.tsx` (dev-gated kit) |
| Layout | `src/app/layout.tsx` (fonts + metadata + providers) |
| API routes / middleware / server components | **0 / 0 / 0** |
| Components | 96 (`finops` 5, `monitoring` 5, `access` 4, `notifications` 8, `shared` 35, top-level 39) |
| `lib/` modules | 27 (`api.ts`, `refreshCoordinator.tsx`, `refreshScheduler.ts`, `requestGuard.ts`, `loadingManager.ts`, `csvGenerator.ts`, `excelExport.ts`, `pdfGenerator.ts`, `diagramExport.ts`, `financials.ts`, `currency.ts`, `billing.ts`, `navigationRegistry.ts`, …) |
| Unit tests | 28 in `test/*.test.ts`, run by a custom `node test/run-all-tests.js` |
| E2E | `e2e/*.mjs` (custom Node + Playwright acceptance scripts) |

## Next.js-specific coupling → required replacements

| # | Next.js usage | Files | Vite replacement |
|---|---|---|---|
| 1 | `next.config.mjs` `rewrites()` `/api/*` + `/health` → `INTERNAL_BACKEND_URL` | `next.config.mjs` | `vite.config.ts` `server.proxy` (dev) + same-origin reverse proxy (prod). **Critical**: preserves same-origin cookie session + CSRF. |
| 2 | `next/font/local` (Geist `GeistVF.woff`, `GeistMonoVF.woff`) | `src/app/layout.tsx`, `src/app/fonts/` | CSS `@font-face` in `globals.css` (fonts already local). |
| 3 | `next/image` `<Image>` | `src/app/page.tsx`, `components/LoginPage.tsx`, `components/Sidebar.tsx` | plain `<img>` (static assets; no optimization needed). |
| 4 | `next/navigation` `notFound()` | `src/app/ui-kit/page.tsx` | React Router route guard / conditional render. |
| 5 | `next` `Metadata` type + `metadata` export | `src/app/layout.tsx` | `index.html` `<title>`/`<meta>`. |
| 6 | `output: "standalone"`, `distDir`, webpack `cytoscape-fcose` fallback | `next.config.mjs` | drop; Vite handles via `build.outDir` + `optimizeDeps` (fcose hack unneeded). |
| 7 | `@/*` path alias | `tsconfig.json` | keep in `tsconfig.json`; mirror in `vite.config.ts` `resolve.alias`. |
| 8 | `use client` directives | 105 files | harmless no-ops under Vite; leave in place (or strip later). |

## Environment variables

`NEXT_PUBLIC_API_BASE_URL`, `NEXT_PUBLIC_API_URL`, `NEXT_PUBLIC_REFRESH_INTERVAL_MS`,
`NEXT_PUBLIC_METADATA_REFRESH_INTERVAL_MS`, `NEXT_PUBLIC_UI_KIT`, plus `process.env.NODE_ENV`.
→ Rename to `VITE_*` and read via `import.meta.env`; `NODE_ENV` → `import.meta.env.MODE/DEV/PROD`.
**Only non-secret public config** is referenced (base URLs, intervals, a UI-kit flag). No secret is
exposed, and none must be added under `VITE_*` (they are embedded in the client bundle).

## Subsystems

- **Auth / cookies / CSRF**: native `fetch` with `credentials: "include"` in 13 files; the session is
  an HttpOnly PostgreSQL-backed cookie (see backend D1/05.8-H.1). Same-origin `/api` proxy is the one
  behavior that must be reproduced exactly, or cookies/CSRF break. No client token storage.
- **State / data**: no external state library. React context + hooks: `refreshCoordinator.tsx`
  (per-tenant versions, BroadcastChannel, SSE/poll), `refreshScheduler.ts`, `requestGuard.ts`,
  `loadingManager.ts`, `useGuardedRequest.ts`. All framework-agnostic.
- **Refresh / presence**: `refreshCoordinator` drives the 5 s version poll + SSE and presence
  heartbeats; ACTIVE_SESSION_ONLY logic is client-visibility driven — fully portable.
- **Charts / tables / drawers / exports**: custom SVG charts (6 files incl. `TokenConsumptionChart`),
  `cytoscape`+`cytoscape-fcose` and `mermaid` for diagrams, `lucide-react` icons. Exports:
  `csvGenerator`/`excelExport`/`pdfGenerator`/`diagramExport` (client) + backend FOCUS/CSV/XLSX
  endpoints. No `recharts`/`xlsx`/`chart.js` dependency — nothing to re-platform.
- **Static assets / Tailwind / fonts**: Tailwind 3 + PostCSS (reuse unchanged); two local Geist fonts.

## Defects observed (separate from migration risk)

- `next.config.mjs` pins the dev backend to `http://127.0.0.1:8000`; the Vite proxy must read the
  same `INTERNAL_BACKEND_URL` env (do not hardcode).
- The `cytoscape-fcose` webpack `false` fallback is a Next/webpack workaround; verify fcose loads
  under Vite `optimizeDeps` rather than carrying the hack over.

See `docs/REACT_TARGET_ARCHITECTURE.md`, `docs/REACT_FEATURE_PARITY_MATRIX.md`,
`docs/REACT_MIGRATION_TRACKER.md`.
