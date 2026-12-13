# Responsive UI/UX Audit Report (Phase R1)

> **Date:** 2 December 2026  
> **Repository:** `cloud-recommender-poc` (`feature/unified-multicloud-platform`)  
> **Scope:** Application-wide audit across all 32 frontend components, Next.js App Router layout, global styles, navigation, modals, drawers, tables, charts, and Web Push notification UI.

---

## 1. Executive Summary

Prior to Phase R1, the Multi-Cloud FinOps application was designed primarily for desktop viewports (`>= 1280px`). While Tailwind responsive prefixes existed in some areas, mobile (`320px–430px`) and tablet (`768px–1024px`) viewports suffered from horizontal overflow, cramped multi-column grids, sub-`44px` touch targets, fixed-height `vh` modals without dynamic viewport (`100dvh`) or safe-area handling, and desktop-only data tables.

---

## 2. Audit Findings by Category

| Category | Pre-R1 Issue | Impacted Files | Resolution in Phase R1 |
| :--- | :--- | :--- | :--- |
| **Viewport & Safe Areas** | Missing `Viewport` export (`viewportFit: "cover"`); `100vh` instead of `100dvh`; no `env(safe-area-inset-*)` helpers; no `prefers-reduced-motion` guard. | `frontend/src/app/layout.tsx`, `frontend/src/app/globals.css` | Added Next.js `Viewport` export (`width: "device-width"`, `initialScale: 1`, `viewportFit: "cover"`), `min-height: 100dvh`, `.pb-safe`, `.pt-safe`, and `prefers-reduced-motion` media query. |
| **Navigation & Header** | Mobile hamburger button below `44×44px` touch target; onboarding header lacked `flex-wrap` and clipped on `< 375px`; mobile drawer lacked Escape key & body scroll lock. | `TopNav.tsx`, `Sidebar.tsx`, `page.tsx` | Upgraded hamburger button to `min-w-[44px] min-h-[44px]`, added `min-w-0` truncation, added scroll lock + Escape dismissal to `Sidebar.tsx`, made onboarding header responsive. |
| **Cloud Onboarding & Forms** | 4-column validation step bar (`grid-cols-4`) and 3-column ecosystem selector (`grid-cols-3`) overflowed on `320px`; Add Connection modal used `max-h-[90vh]` without bottom-sheet mobile ergonomics. | `ConnectCloudView.tsx` | Changed to `grid-cols-2 sm:grid-cols-4` and `grid-cols-1 sm:grid-cols-3`; converted modal to mobile bottom-sheet (`rounded-t-2xl sm:rounded-2xl`, `max-h-[92dvh]`, `pb-safe`, `44×44px` close). |
| **Tables & Raw JSON** | Wide desktop tables (`DatabricksWorkspaceDetailView.tsx`, `AwsResourceDiscoveryView.tsx`) required horizontal scrolling on phones; raw JSON metadata `<pre>` block was exposed inline to normal users. | `DatabricksWorkspaceDetailView.tsx`, `AwsResourceDiscoveryView.tsx`, `ResponsiveTableWrapper.tsx` | Added `md:hidden` mobile card lists (`44px` action buttons) alongside `hidden md:block` desktop tables; wrapped raw AWS metadata JSON in collapsible `<details>`; created reusable `ResponsiveTableWrapper`. |
| **Modals & Drawers** | `DatabricksJobDetailsModal.tsx` used `w-[92vw] h-[88vh]` on all screens and rendered the Task Inspector `<aside>` side-by-side, squeezing mobile content. `SettingsModal.tsx` and `FinancialKpiDrawer.tsx` lacked `100dvh` / `pb-safe` / `44px` close targets. | `DatabricksJobDetailsModal.tsx`, `SettingsModal.tsx`, `FinancialKpiDrawer.tsx` | Made `DatabricksJobDetailsModal` full-screen on mobile (`w-screen h-[100dvh] rounded-none md:w-[92vw] md:max-w-7xl md:h-[88dvh] md:rounded-xl`), converted Task Inspector to full-screen overlay on `< md`, upgraded `SettingsModal` & `FinancialKpiDrawer`. |
| **Floating Controls & Notifications** | No global Scroll-to-Top button; `FloatingNotificationButton` lacked `env(safe-area-inset-bottom)`; `NotificationSimulatorPanel` and `SpendingAlertDetailModal` used desktop-centered popups on mobile. | `ScrollToTopButton.tsx`, `FloatingNotificationButton.tsx`, `NotificationSimulatorPanel.tsx`, `SpendingAlertDetailModal.tsx`, `page.tsx` | Created `ScrollToTopButton` (`>= 420px` scroll trigger, positioned cleanly above notification bell); updated `NotificationSimulatorPanel` to full-width bottom sheet on mobile (`max-h-[88dvh] pb-safe`) with `44px` tabs/buttons; updated `SpendingAlertDetailModal`. |
| **Same-Origin Networking** | Audited `next.config.mjs` and `frontend/src/lib/api.ts`. | `next.config.mjs`, `api.ts` | Verified `/api/:path*` rewrite and `API_BASE_URL = "/api/v1"` same-origin proxying are already active. |

