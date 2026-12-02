# Responsive Requirements Traceability Matrix (Phase R1 / R1.1)

> **Date:** 2 December 2026  
> **Scope:** Requirement-level traceability across Phase R1 & R1.1.

| # | Requirement Area | Affected Routes / Components | Implementation Status | Automated Verification | Actual Browser Verification | Remaining Defects / Gaps | Required Corrective Action |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | Viewport & `100dvh` + `env(safe-area-inset-*)` | `layout.tsx`, `globals.css` | Implemented | `typecheck`, `lint`, `build` PASS | Verified at 12 viewports (`320px–2560px`) | None on onboarding | None |
| 2 | Reduced motion (`prefers-reduced-motion`) | `globals.css`, `ScrollToTopButton.tsx` | Implemented | `typecheck`, `lint` PASS | Not interactively toggled | None | Optional media-emulation test |
| 3 | Responsive TopNav & Hamburger (`44×44px`) | `TopNav.tsx`, `page.tsx` | Implemented | `typecheck`, `lint`, `branding.test.ts` PASS | Onboarding header verified at `320px–2560px` | Authenticated TopNav awaits active session | Run authenticated CDP flow |
| 4 | Mobile Sidebar Drawer (scroll lock, Escape, auto-close) | `Sidebar.tsx`, `page.tsx` | Implemented | `typecheck`, `lint` PASS | Awaits authenticated workspace session | None known | Test drawer in active session |
| 5 | Cloud Onboarding & Auth Forms (`320px+`) | `ConnectCloudView.tsx`, `page.tsx` | Implemented | `connection-form.test.ts` (8/8), `azure-hierarchy.test.ts` (5/5) PASS | Verified at `320×568` & `390×844` (modal bottom sheet) | None | None |
| 6 | Mobile Card Lists Replacing Wide Tables | `DatabricksWorkspaceDetailView.tsx`, `AwsResourceDiscoveryView.tsx` | Implemented | `typecheck`, `lint` PASS | Awaits authenticated workspace session | Other secondary tables use `overflow-x-auto` | Test mobile cards in active session |
| 7 | Developer JSON / API Card Cleanup | `AwsResourceDiscoveryView.tsx` | Implemented (`<details>` collapse) | `typecheck`, `lint` PASS | Awaits authenticated workspace session | None | None |
| 8 | Responsive Modals & Drawers (`100dvh`, bottom sheets) | `DatabricksJobDetailsModal.tsx`, `SettingsModal.tsx`, `FinancialKpiDrawer.tsx` | Implemented | `typecheck`, `lint` PASS | `ConnectCloudView` modal verified (`390×776`) | Job modal & KPI drawer await active session | Test modals in active session |
| 9 | Global `ScrollToTopButton` (`>= 420px`, container-aware, non-overlapping) | `ScrollToTopButton.tsx`, `page.tsx` | Implemented | `typecheck`, `lint` PASS | Onboarding `scrollHeight <= 844px`; needs long page | None | Test on long FinOps/Databricks page |
| 10 | Responsive Notification Bell & Bottom Sheet | `FloatingNotificationButton.tsx`, `NotificationSimulatorPanel.tsx`, `NotificationSettingsPanel.tsx`, `SpendingAlertDetailModal.tsx` | Implemented | `notification-simulator.test.ts` (23/23), `test_phase_n1_web_push.py` (2/2) PASS | Awaits authenticated workspace session | Windows OS toast display requires desktop session | Verify in desktop Chrome/Edge |
| 11 | Same-Origin `/api/v1` Proxy | `next.config.mjs`, `api.ts` | Implemented | `billing-contract.test.ts`, `auth-errors.test.ts` PASS | `/api/v1/notifications/push/config` -> `200 OK` | None | None |
| 12 | Frontend Regression Resolution | `frontend/test/resource-selection.test.ts` | Fixed | **19/19 suites PASS** | N/A | None | None |
| 13 | Cross-Device Viewport Matrix (`320px–2560px` + Landscape) | Application-wide | Implemented | Build + tests PASS | **12/12 viewports `overflowX: false`**, 0 console errors | Authenticated routes pending active session | Attach session cookie/connection for full route crawl |
| 14 | Physical Mobile Devices (Android / iOS PWA) | `manifest.webmanifest`, `sw-notifications.js` | Staged | Served `200 OK` | **Blocked externally** (Zscaler blocks ngrok) | No public HTTPS tunnel | IT-approved HTTPS origin |
| 15 | Phase D9 Access Request Modal & Centralized Approval Portal | `AccessRequestModal.tsx`, `AccessRequestCenterView.tsx`, `DatabricksJobDetailsModal.tsx` | Implemented | `typecheck`, `lint`, `build`, `19/19` frontend suites PASS | Awaits authenticated workspace session | None known | Test modal & portal in active session |

