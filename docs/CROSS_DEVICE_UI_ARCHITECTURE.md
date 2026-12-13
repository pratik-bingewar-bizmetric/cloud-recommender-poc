# Cross-Device UI Architecture (Phase R1)

> **Date:** 2 December 2026  
> **Stack:** Next.js 14 (App Router), React 18, TypeScript, Tailwind CSS  
> **Target Range:** `320px` (compact smartphones) to `2560px+` (ultrawide desktop displays) and installed PWAs.

---

## 1. Breakpoint Strategy

| Breakpoint | Width | Primary Devices | Layout Pattern |
| :--- | :--- | :--- | :--- |
| **Base (`< sm`)** | `320px–639px` | iPhone SE, standard iPhone, Android phones | Single-column stacks, mobile card lists (`md:hidden`), bottom-sheet dialogs (`rounded-t-2xl pb-safe`), full-screen complex modals (`100dvh`), hamburger drawer. |
| **`sm`** | `>= 640px` | Large phones (landscape), compact tablets | 2-column summaries, centered compact modals (`sm:rounded-2xl`), floating `420px` notification popover. |
| **`md`** | `>= 768px` | iPad / Android tablets | Desktop tables (`hidden md:block`), side-by-side modal Task Inspector (`md:static md:max-w-md`), `92vw × 88dvh` modal shell. |
| **`lg` / `xl`** | `>= 1024px` | Laptops, desktops, ultrawide monitors | Persistent collapsible `Sidebar`, multi-column KPI & FinOps grids, status pills in `TopNav`, bounded readable containers (`max-w-7xl`). |

---

## 2. Core Cross-Device Primitives

1. **Viewport & Safe Areas (`layout.tsx`, `globals.css`):**
   - `viewportFit: "cover"` enables edge-to-edge rendering on notched iPhones/iPads and Android gesture-bar devices.
   - `.pb-safe` (`padding-bottom: max(1rem, env(safe-area-inset-bottom, 0px))`) and `.pt-safe` protect bottom sheets, floating buttons, and full-screen modals from home indicators.
   - `min-height: 100dvh` prevents mobile browser URL-bar height jumps.
2. **Global `ScrollToTopButton` (`frontend/src/components/shared/ScrollToTopButton.tsx`):**
   - Appears smoothly when `window.scrollY >= 420`.
   - Positioned at `bottom: calc(5.25rem + env(safe-area-inset-bottom, 0px))`, `right-4 sm:right-6`, `z-40`, guaranteeing zero overlap with the `48×48px` `FloatingNotificationButton` below it.
   - Respects `prefers-reduced-motion: reduce`.
3. **Reusable `ResponsiveTableWrapper` (`frontend/src/components/shared/ResponsiveTableWrapper.tsx`):**
   - Provides accessible horizontal-scroll regions (`role="region"`, `tabIndex={0}`) for dense multi-column comparison tables while list-heavy views (Databricks Jobs, AWS Resources) render dedicated mobile cards (`md:hidden`).
4. **Same-Origin API Proxy (`next.config.mjs`, `api.ts`):**
   - Browser requests target `/api/v1/...` on the same origin; Next.js proxies `/api/:path*`, `/health`, `/docs`, and `/openapi.json` to `INTERNAL_BACKEND_URL` (`http://127.0.0.1:8000`). No hardcoded `localhost:8000` is required in browser code, ensuring compatibility across LAN/HTTPS mobile origins.

