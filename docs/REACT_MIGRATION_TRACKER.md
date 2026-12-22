# Phase 06 — React + Vite migration tracker

21 Dec 2026 · branch `feat/react-vite-migration` · baseline `0edc381`. Status key: ☐ todo · ◐ in
progress · ☑ done. **06.0 audit ☑, 06.1 foundation ☑, 06.2 auth+shell+routing ☑, 06.3 modules ☑
complete** (all 12 placeholder routes replaced with real migrated business views, 0/12 placeholders
remaining; ESLint 0 warnings; P62 10/10 + P63 17/17 browser acceptance — see
`docs/REACT_PHASE_06_3_ACCEPTANCE.md`). **06.4-C/D ☑, 06.5 ☑, 06.6 ☑, 06.7 ☑, 06.8 ☑, 06.9 ☑, 07 ☑ complete (21 Dec 2026).** Ported hotfixes (`236aa2c`/`92e1ef5`), implemented route-level `React.lazy` + vendor `manualChunks` (`116.52 kB` / `29.17 kB` gzip entry JS, `-92.4%`), created `scripts/start-finops.ps1` / `stop-finops.ps1` / `check-finops-health.ps1` + `docs/REACT_CUTOVER_RUNBOOK.md`, migrated all 28 unit test suites to Vitest (`30/30` files, `216/216` tests green), and verified all 5 FinOps dashboards (`docs/DASHBOARD_PHASE_07_ACCEPTANCE.md`). Proposed RC tag: `v06.9-react-freeze-rc1`.

## Strategy

Build a **parallel `frontend-vite/`** app; keep `frontend/` as the working reference until cutover.
Reuse `components/` and `lib/` verbatim; edit only the 5 Next-coupled files + config/env. Incremental:
scaffold → shell/auth → per-module parity → test parity → cutover → rollback-ready.

## Phase plan

| Phase | Scope | Exit criteria |
|---|---|---|
| 06.0 Audit (done) | This doc set | 4 docs + context updates; owner sign-off to proceed |
| 06.1 Scaffold ☑ | `frontend-vite/` skeleton: `index.html`, `vite.config.ts` (proxy, **no alias**), tsconfig (strict, no paths), tailwind/postcss, `main.tsx`, `App.tsx`, router, error boundary + loading/error states, fonts `@font-face`, `VITE_*` env, Vitest/RTL/Playwright, convention+secret check scripts | **Done.** Vite 7.3.8; typecheck/lint/4 tests/build/convention+secret checks green; `/api` proxy reaches backend (health 200, no-cookie 401); no secret in `VITE_*`; both frontends on distinct ports |
| 06.2 Shell + auth ☑ | Migrated shared core (`lib`/`types`/`context`/`config`/`components` via codemod); `AuthContext`, `ProtectedRoute`, `AppShell`, routing, `next/image`→`<img>`; one API client (CSRF) | **Done.** Typecheck 0, lint 0 err, 4 tests, build, conventions, secret scan green; browser 10/10 + 3-breakpoint screenshots. Authenticated RBAC/cross-tenant/presence run at cutover. |
| 06.3 Modules ☑ | Swap each placeholder route for its migrated business view (components already copied); verify diagrams (cytoscape/fcose, mermaid), refresh coordinator wiring; port authenticated acceptance to the Vite build | **Done.** All 12 routes wired to real components with cross-view nav, context providers, URL params. ESLint 0 warnings. P62 10/10 + P63 17/17. Authenticated render deferred to 06.5. |
| 06.4 Tests | Port 28 unit suites → Vitest + RTL + jsdom; re-point `e2e/*.mjs` Playwright | Unit + E2E green on `frontend-vite/` |
| 06.5 Cutover | Reverse proxy serves the Vite build; `frontend/` retained one release | Parity matrix 100%; smoke (health/login/dashboards/refresh/exports) passes |
| 06.6 Rollback-ready | Keep `frontend/` + tag; documented revert | One-command revert to `frontend/` served build |

## Known defects (fix during migration, tracked separately from migration risk)

- ☐ `next.config.mjs` dev backend default hardcoded → Vite proxy must read `INTERNAL_BACKEND_URL`.
- ☐ `cytoscape-fcose` webpack `false` fallback → replace with Vite `optimizeDeps.include` and verify.

## Cutover checklist (06.5)

☐ Parity matrix 100% ☐ Vitest green ☐ Playwright green ☐ login + 5 dashboards + manual/auto refresh
+ CSV/XLSX/FOCUS export smoke ☐ ACTIVE_SESSION_ONLY verified (heartbeat stop/paused jobs) ☐ no
`VITE_*` secret ☐ Bizmetric branding (`branding.test`) ☐ responsive breakpoints ☐ rollback rehearsed.

## Rollback

`frontend/` (Next.js) stays buildable and is the served app until 06.5 sign-off; reverting is a
proxy/document-root switch back to the Next build. The `v05.9-freeze-rc1` tag is the ultimate restore.

## Pre-start verification (06.0, safe)

Authenticated-login verification against the post-0033 app was performed at the API layer during
05.9 deploy smoke (login endpoint 422 on empty body; auth-gated routes 401 without a session; dev
instance healthy). Full browser login against `frontend-vite/` is an 06.2 exit criterion.
