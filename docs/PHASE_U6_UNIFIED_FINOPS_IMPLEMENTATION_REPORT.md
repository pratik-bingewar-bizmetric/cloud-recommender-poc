# Phase U6 — Unified FinOps Implementation Report

## U6.0 — T1.3 closure: DONE (commit `fd32b6f`)
35/35 browser checks; backend 1194 passed / 32 failed / 9 skipped, all 32 reproduced at baseline `da54ca9`. Regression is **not** claimed green. Details: `PHASE_T1_3_AWS_COMPLETE_TOKEN_ECONOMICS_REPORT.md` §13. Three unrelated import-reorder edits (`router.py`, `access_request_service.py`, `permission_intelligence_service.py`) are intentionally left uncommitted.

## U6.1 — Navigation, landing cleanup, design foundations: PARTIAL (navigation/landing/tokens done)
**Status:** IMPLEMENTED / BROWSER VERIFIED (17/17, system Chrome, ports 3000/8000) for the items below.
- Home view removed; sidebar has no Home; `?view=home|dashboard|aws` redirect to Configuration; Configuration is the default view; selecting any account opens Configuration; "Continue to Home" -> "Continue to Monitoring".
- View is written to the URL (`?view=`), so refresh/deep links/back-forward keep the user's place; a refresh is not redirected to Configuration.
- Landing: description, policy banner, header policy badge and Settings button, "Account-Level Authorization" badge and the per-card service-integration block removed. Settings stays in the authenticated sidebar. Read-only enforcement is backend-side and unchanged; the sidebar keeps its Zero-Execution indicator.
- Cards: compact, teal selected border; actual auth method and per-integration verified health chips preserved.
- Monitoring header description removed.
- Tokens `bm-orange/teal/deep` added; see `BIZMETRIC_FINOPS_DESIGN_SYSTEM.md`.
- **Files changed:** `app/page.tsx`, `components/Sidebar.tsx`, `ConnectCloudView.tsx`, `ConfigurationView.tsx`, `SectionCentralizedMonitoring.tsx`, `tailwind.config.ts`, `LandingView.tsx` (deleted; no other importers), tests `azure-hierarchy`, `branding`, `resource-selection` (assertions that required the removed UI were rewritten to assert its removal), new `e2e/u61-navigation.acceptance.mjs`.
- **Checks:** tsc and lint clean; 20/20 frontend suites; `next build` passes; 17/17 browser.
- **Not done in U6.1 (remaining):** redesigned Configuration page (summary grid, discovery KPIs, Databricks workspace table, sticky action bar), shared components (`MetricValue`, skeletons, `PageHeader`, etc.), tablet/1920 viewport screenshots, before/after comparison against the four reference designs.
- **Paid operations:** none.
