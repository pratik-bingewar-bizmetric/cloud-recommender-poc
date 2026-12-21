# Phase 06.0 — Target architecture (React + Vite)

18 Dec 2026 · planning only. Principle: **reuse what already works, add the minimum.** The app is a
client SPA, so the target is a standard Vite React SPA with a dev proxy that preserves the
same-origin cookie session.

## Recommended stack (and why)

| Concern | Recommendation | Notes |
|---|---|---|
| UI runtime | **React 18** (keep `^18`) | No change; defer React 19 to avoid churn during cutover. |
| Bundler/dev server | **Vite 7** (installed 7.3.8) | **Updated at 06.1:** the runtime is Node v24.21, which satisfies Vite 7's engine; Vite 7 is the latest stable and the correct target here. Vite 5 is NOT used. @vitejs/plugin-react 5.2, Vitest 3.2. |
| React plugin | **@vitejs/plugin-react-swc** | Matches the existing `@swc/helpers`; fast. (`plugin-react` with Babel is an acceptable fallback.) |
| Language | **TypeScript 5** (keep `^5`) | Keep `@/*` path alias; add it to `vite.config.ts` `resolve.alias`. |
| Routing | **React Router 6** | Only two routes (`/`, `/ui-kit`). Minimal use; replaces `next/navigation`. |
| Server state | **None now — keep the existing custom layer** | `refreshCoordinator` + `requestGuard` + `useGuardedRequest` already implement caching, dedupe, polling and presence. Adding **TanStack Query is unnecessary** complexity for cutover; reconsider only as a later refactor. |
| Styling | **Tailwind CSS 3 + PostCSS** (keep) | No change; Bizmetric design system preserved verbatim. |
| Icons / diagrams | **lucide-react, cytoscape(+fcose), mermaid** (keep) | All framework-agnostic; verify fcose via `optimizeDeps.include`. |
| Unit tests | **Vitest 2 + @testing-library/react + jsdom** | Replaces the custom `node test/run-all-tests.js`; jsdom env for the 28 suites. |
| E2E | **Playwright** (keep `^1.65`) | Reuse `e2e/*.mjs`; update `baseURL` to the Vite preview/dev port. |
| Lint | **ESLint** (keep) + typescript-eslint | Drop `eslint-config-next`; add `eslint-plugin-react-hooks` + `react-refresh`. |

## Dependency delta

- **Remove**: `next`, `eslint-config-next`.
- **Add (dev)**: `vite`, `@vitejs/plugin-react-swc`, `vitest`, `@testing-library/react`,
  `@testing-library/jest-dom`, `jsdom`, `react-router-dom`, `eslint-plugin-react-hooks`,
  `eslint-plugin-react-refresh`. (No installation in this phase.)
- **Keep**: react, react-dom, @swc/helpers, cytoscape, cytoscape-fcose, mermaid, lucide-react,
  tailwindcss, postcss, typescript, @playwright/test, @types/*.

## Project shape (`frontend-vite/`, parallel to `frontend/`)

```
frontend-vite/
  index.html                 # <title>/<meta> (was layout metadata); font @font-face via globals.css
  vite.config.ts             # react-swc plugin; resolve.alias @->/src; server.proxy /api,/health->INTERNAL_BACKEND_URL
  tsconfig.json              # carried over (paths @/*)
  tailwind.config.ts, postcss.config.js, src/app/globals.css   # copied unchanged
  src/
    main.tsx                 # ReactDOM.createRoot + <BrowserRouter> + providers (was layout.tsx)
    App.tsx                  # routes: "/" -> page, "/ui-kit" -> kit (dev-gated)
    components/ lib/ fonts/   # copied; only next/image & next/font touchpoints edited
  test/ (Vitest)  e2e/ (Playwright)
```

## Cookie / proxy contract (must match today's behavior)

`vite.config.ts`:
```
server: { proxy: { "/api": { target: process.env.INTERNAL_BACKEND_URL ?? "http://127.0.0.1:8000", changeOrigin: false },
                   "/health": { target: ... } } }
```
Same-origin `/api` keeps the HttpOnly session cookie and CSRF intact; `changeOrigin:false` preserves
the Host. Production serves the static build behind the same reverse proxy that fronts `/api`.

## Permanent frontend conventions (binding from Phase 06.1)

1. **No CSS at-import** in any first-party source. Fonts load via local `@font-face`
   (`src/styles/globals.css`); Tailwind via its `@tailwind base/components/utilities` directives;
   stylesheets otherwise via ES-module import (`import "./styles/globals.css"`). Never `@import`
   (including Google Fonts or Tailwind-v4 `@import "tailwindcss"`).
2. **No internal path aliases.** Internal modules use relative imports only (`./`, `../`), with the
   path computed per file. **No** alias `paths` in `tsconfig.json`, `vite.config.ts` or
   `vitest.config.ts`. Third-party package imports (`react`, `react-router-dom`, `@testing-library/*`,
   scoped npm packages) are unaffected.

Enforcement: ESLint `no-restricted-imports` (alias patterns) + `scripts/conventions-core.mjs`
(shared by `npm run check:conventions` and the Vitest regression test). Dependencies and build
artifacts are excluded. The frozen `frontend/` is exempt (reference only).

## Explicitly avoided

TanStack Query, Redux/Zustand/Jotai, axios, SWR, a component library, SSR/Next-compat shims — none
are needed and each would add cutover risk. Revisit only post-parity if measured need arises.
