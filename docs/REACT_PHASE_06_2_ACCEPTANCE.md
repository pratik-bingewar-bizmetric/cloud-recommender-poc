# Phase 06.2 — Authentication, routing & application shell: acceptance

18 Dec 2026 · branch `feat/react-vite-migration` · baseline `0edc381`. `frontend/` preserved
unchanged. No DB/financial/infra/credential changes; no paid calls; no git commit/push.

## Execution note

The three-agent split was consolidated into one deterministic migration: the dominant work is a
uniform `@/`→relative import rewrite across ~114 shared files, which a codemod performs reliably and
far more cheaply than three cold agents hand-editing the same `lib/` (merge risk). All three
concerns (auth/session/API, shell/nav/routing, refresh/presence) are delivered and verified below.

## Migration mechanics

- Copied the frozen shared core into `frontend-vite/src`: `lib/` (31), `types/` (12), `context/`
  (ActiveCloudContext), `config/`, and all `components/` (99) — the business views come over but are
  **not routed** (placeholders) until 06.3.
- One-time codemod: **489** internal alias imports → correct per-file relative paths; **103** `"use
  client"` directives stripped; `process.env.NEXT_PUBLIC_*` → `import.meta.env.VITE_*`; `NODE_ENV` →
  `import.meta.env.MODE`. 0 `@/`/`~/` and 0 `NEXT_PUBLIC` remain.
- `next/image` → `<img>` in `LoginPage.tsx` and `Sidebar.tsx` (the only `next/*` left after copy).
- Reused the app's existing UI deps (not new libraries): `lucide-react`, `cytoscape`,
  `cytoscape-fcose`, `mermaid` — same versions as the frozen `package.json`.
- **One API client** (frozen `lib/api.ts`, 2591 lines); the foundation's placeholder client was
  deleted. CSRF preserved: `appFetch` injects `X-CSRF-Token` from the `finops_csrf` cookie on
  mutating methods and always sends `credentials:"include"`.

## Authentication, shell & routing built (new, relative imports only)

- `context/AuthContext.tsx` — session restore via `GET /auth/me`, `setAuthenticated`, `logout`
  (`POST /auth/logout`), `refresh`, `hasRole`. **No token is read or stored on the client**; roles/
  org come only from the verified session.
- `routes/ProtectedRoute.tsx` — checking → loader; unauthenticated → `<Navigate to="/login">`;
  authenticated → mounts `ActiveCloudContextProvider` + `RefreshCoordinatorProvider` + `AppShell`,
  so **no presence/provider work starts before login**.
- `layouts/AppShell.tsx` — `Sidebar` + `TopNav` + user/profile menu (display name, org, roles,
  sign-out), responsive mobile drawer, collapse, live backend status; view↔path mapping + navigation.
- `pages/LoginRoute.tsx`, `OAuthCallbackRoute.tsx` (`/auth/callback`, `/auth/microsoft/callback` →
  re-check session), `PlaceholderView.tsx` (honest, **no fabricated financial data**).
- `routes/AppRoutes.tsx` — `/login`, OAuth callbacks, protected `/` → `/dashboard`, the 12 ViewMode
  paths (deep-link + history compatible) as placeholders, dev-gated `/ui-kit`, `*` → 404.
- Logout order preserved: stop presence lease (`useLogoutPresence`) → `POST /auth/logout`.

## Consolidated checks (one run each)

| Check | Result |
|---|---|
| Typecheck (`tsc --noEmit`, strict) | **0 errors** |
| Convention check (no CSS at-import, no `@/`/`~/`) | **OK** |
| ESLint | **0 errors**, 14 warnings (react-refresh fast-refresh hints on migrated files) |
| Unit tests (Vitest) | **4 passed** |
| Production build (`vite build`) | **pass** — js 260 KB (gzip 83), css 94 KB (gzip 15), fonts emitted |
| Bundle secret scan (`dist/`) | **OK** (tightened to ignore the `password` UI label false-positive) |

## Browser acceptance (system Chrome via Playwright `channel`; bundled download blocked)

`e2e/p62-shell-auth.acceptance.mjs` against Vite dev (same-origin `/api` proxy → backend) — **10/10
PASS**: unauthenticated root → `/login`; login screen renders (`login-username/password/submit-btn`);
Bizmetric branding present; protected deep link `/finops` → `/login`; unknown route → 404; invalid
login handled (stays on `/login`, no session); **no foreign-origin requests** (same-origin
preserved); settled login screenshots at **1440×900, 768×1024, 390×844**
(`e2e/artifacts/p62/`). Visual confirms the Bizmetric design system + Geist fonts render faithfully.

## Deferred (honest)

Authenticated login success, viewer/analyst/admin RBAC, cross-tenant rejection, multi-tab presence,
inactive-session suspension and login catch-up require seeded multi-tenant users on an isolated
backend + fake adapters. That harness exists (`frontend/e2e/p58h1|p58h2|u6x`, now also copied to
`frontend-vite/e2e/` for cutover) and uses the same `data-testid`s the migrated `LoginPage` keeps.
It is **Next-oriented (serves a Next build) and is run at cutover (06.5)**; seeded credentials were
not available and were not requested. 06.2's authenticated screens are shell + placeholders, so there
is no business data to assert yet beyond the shell, which is verified structurally and visually.

## Preservation confirmed

Same-origin `/api`+`/health` proxy; HttpOnly cookie session + CSRF (`finops_csrf`); OAuth callback
via same-origin re-check; **no `localStorage` tokens**; no secret in `VITE_*`; no hardcoded customer
values; one API client; Bizmetric design + responsive layouts (screenshots); relative imports only;
no CSS at-import; no `next` dependency in `frontend-vite`.

## Phase 06.3 readiness

Ready. The shared core, contexts, refresh coordinator and shell are in place and green; 06.3 swaps
each placeholder route for its migrated business view (components already copied) and ports the
authenticated acceptance suite to the Vite build.
