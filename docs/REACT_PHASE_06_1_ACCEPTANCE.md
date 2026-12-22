# Phase 06.1 — React + Vite foundation: acceptance

18 Dec 2026 · branch `feat/react-vite-migration` · baseline `0edc381`. Foundation only — no business
modules migrated, Next.js not removed, backend/PostgreSQL/financials/refresh untouched. No git
commit/push.

## Installed versions (Node v24.21.0, npm 11.19.0)

Vite **7.3.8** · @vitejs/plugin-react **5.2.0** · Vitest **3.2.7** · React/React-DOM **18.3.1** ·
react-router-dom **7.18.8** · TypeScript **5.6.3** (strict) · Tailwind CSS **3.4.19** · PostCSS 8 +
autoprefixer · ESLint **9.39.5** (flat) + typescript-eslint + react-hooks/react-refresh ·
@testing-library/react **16.3.3** · jsdom **25.0.1** · @playwright/test **1.66.1**. 355 packages.
Vite 7 chosen (not 5) because Node 24 satisfies Vite 7's engine and it is the latest stable; Vite 5
is not the right target here. No unnecessary libraries (no TanStack Query / Redux / axios).

## Permanent conventions enforced (this phase onward)

1. **No CSS at-import** anywhere in first-party source — local `@font-face` + Tailwind 3 `@tailwind`
   directives + ES-module stylesheet imports only.
2. **No internal path aliases** (`@/…`, `~/…`) — relative imports only; no alias config in
   `tsconfig.json` / `vite.config.ts` / `vitest.config.ts`.

Enforcement: ESLint `no-restricted-imports` (patterns for the alias forms) + a shared scanner
`scripts/conventions-core.mjs` run by `npm run check:conventions` (CLI gate) and by a Vitest
regression test `src/test/conventions.test.ts`. Dependencies and build artifacts are excluded.

## Files created (`frontend-vite/`)

Config: `package.json`, `vite.config.ts`, `tsconfig.json`, `vitest.config.ts`, `tailwind.config.ts`,
`postcss.config.js`, `eslint.config.js`, `playwright.config.ts`, `index.html`, `.env.example`,
`.gitignore`. Scripts: `scripts/conventions-core.mjs`, `check-conventions.mjs`,
`check-bundle-secrets.mjs`. Source: `src/main.tsx`, `App.tsx`, `app/providers.tsx`,
`layouts/RootLayout.tsx`, `routes/AppRoutes.tsx`, `pages/{Home,UiKit,NotFound}Page.tsx`,
`components/{ErrorBoundary,LoadingState,ErrorState}.tsx`, `services/apiClient.ts`, `lib/env.ts`,
`styles/globals.css` (Geist `@font-face` + Bizmetric tokens), `types/env.d.ts`, `test/{setup.ts,
conventions.test.ts,foundation.test.tsx}`, `assets/fonts/Geist*VF.woff`, `public/*` (carried over).
Folder skeleton present: `app assets components features hooks layouts lib pages routes services
styles types utils`. `frontend/` preserved unchanged as the frozen reference.

## Verification results

| Check | Result |
|---|---|
| Dependency install | 355 packages; esbuild postinstall approved (`npm rebuild esbuild`) |
| Typecheck (`tsc --noEmit`, strict) | **pass** (exit 0) |
| Lint (`eslint .`) | **0 errors, 0 warnings** (`public/` excluded) |
| Unit tests (Vitest + RTL + jsdom) | **4 passed** (conventions 2, foundation 2) |
| Production build (`vite build`) | **pass** — 50 modules, `index.js` 185 KB (gzip 61 KB), css 11 KB, fonts emitted |
| Conventions check | **OK** — no CSS at-import, no alias imports in `src/` |
| Bundle secret check (`dist/`) | **OK** — no secret-shaped strings |
| Dev server (`vite`, 5173) | ready in ~0.46 s; SPA root **200** (title + `#root`) |
| API proxy (same-origin) | `/api/v1/health` **200**, `/health` **200**, `/api/v1/connections` (no cookie) **401** — proxy reaches the real backend; cookie/CSRF path intact |
| Coexistence | Vite dev **5173** / preview **4173**; frozen Next dev **3000**; backend **8000** — distinct ports |

## API & security

Same-origin `/api` + `/health` via `vite.config.ts` `server.proxy` → `INTERNAL_BACKEND_URL`
(server-side only, never a `VITE_*`). `apiClient` uses `credentials:"include"`, no bearer token, no
client secret. Only non-secret public config is exposed via `VITE_*`. No hardcoded customer IDs,
accounts, hosts or credentials. Production requires the same reverse proxy fronting `/api` and
serving the static `dist/` (documented in `REACT_TARGET_ARCHITECTURE.md`).

## Frozen-frontend convention status (reported separately; NOT modified)

`frontend/src`: **0** CSS at-import; **94** files use internal `@/` aliases (as built under Next.js).
Left unchanged — the frozen app is the reference until cutover and will be retired; the new
conventions bind `frontend-vite/` only.

## Remaining issues / notes

- Authenticated browser login against `frontend-vite/` is a **06.2** exit criterion (the foundation
  has no login UI yet); API-layer auth path verified (401 without a session).
- OAuth callback compatibility is preserved by the same-origin proxy; exercised during 06.2.
- Carry-over `public/sw-notifications.js` is excluded from lint (static asset).

## Phase 06.2 readiness

Ready. Foundation is green end-to-end; the one contract to keep is the same-origin `/api` proxy,
already verified. Next: port `lib/` + shell + `LoginPage` (swap `next/image`→`<img>`), then modules.
