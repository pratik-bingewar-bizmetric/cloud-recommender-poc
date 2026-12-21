# Phase 06.0 — Feature parity matrix (must reach 100% before cutover)

18 Dec 2026. Every existing module must be preserved. "Port effort" is the Next.js coupling only.

**06.3 status (21 Dec 2026):** all 12 placeholder routes replaced with real page wrappers mounting
the actual migrated components. **All 25 parity rows are now routed to real components.** Cross-view
navigation wired: Configuration↔Monitoring/Databricks, Connections↔Config/FinOps,
Databricks↔FinOps, Dashboard→Architect/Inventory/Monitoring/Compare, Settings→Monitoring.
Context providers (`ActiveCloudContext`, `useDatabricksConnection`) shared via `ProtectedRoute`.
ESLint 0 warnings (resolved all 14 `react-refresh` warnings via `allowExportNames`).
**06.5–07 status (21 Dec 2026):** All 25 parity rows are routed, live-validated (`http://localhost:5173`), and covered by `30/30` Vitest suites (`216/216` tests passing, 28 migrated from `frontend/test/`). Authenticated live validation passed: `/auth/me` 200, `/refresh/events` SSE 200, AWS & Azure Databricks live PAT auth `success=true`, PostgreSQL billing baseline reconciled (`80,475` rows, `0` drift), and all 5 FinOps dashboards verified.

| # | Module | Primary files (`frontend/src/`) | Port effort | Notes |
|---|---|---|---|---|
| 1 | Authentication + session | `components/LoginPage.tsx`, `lib/api.ts`, `lib/authErrors.ts` | Low | `next/image` in LoginPage → `<img>`. Cookie session via same-origin `/api` proxy (critical). |
| 2 | RBAC (viewer/analyst/admin, D3/D4/D5) | `lib/api.ts` (`/auth/me` roles), gated UI across views | None | Backend-enforced; UI reads roles. No change. |
| 3 | Customer onboarding | `components/CustomerOnboardingWizard.tsx`, `ArchitectStepper.tsx` | None | Framework-agnostic. |
| 4 | Connection management | `ConnectCloudView.tsx`, `DatabricksConnectionModal.tsx`, `lib/connectionState.ts`, `lib/useDatabricksConnection.ts` | None | Lifecycle (D5) backend-enforced. |
| 5 | Native Azure | `AzureHistoricalBillingPanel.tsx`, `AzureTokenEconomicsPanel.tsx` | None | fetch `credentials:include`. |
| 6 | Native AWS | `AwsConnectionWizard.tsx`, `AwsResourceDiscoveryView.tsx` | None | — |
| 7 | Azure + AWS Databricks | `DatabricksWorkspaceDetailView.tsx`, `DatabricksJobDetailsModal.tsx`, `DatabricksAiOptimizationSection.tsx`, `DatabricksOptimizationRoadmapSection.tsx` | None | — |
| 8 | Monitoring + resource discovery | `components/monitoring/*` (5), `SectionCentralizedMonitoring.tsx`, `ResourceHierarchyExplorer.tsx`, `lib/resourceHierarchy.ts` | Low | cytoscape/mermaid diagrams — verify fcose under Vite. |
| 9 | Historical billing | `AzureHistoricalBillingPanel.tsx`, `lib/billing.ts`, `lib/financials.ts`, `lib/currency.ts` | None | Decimal/precision is backend-computed; UI formats only. |
| 10 | AI spend analysis + Groq | `DatabricksAiOptimizationSection.tsx`, `SectionTokenEconomics.tsx`, `FoundryConfigAlert.tsx` | None | Approval gate backend-side. |
| 11 | Token economics | `AzureTokenEconomicsPanel.tsx`, `TokenConsumptionChart.tsx`, `components/finops/AiTokenIntelligenceScreen.tsx` | Low | Custom SVG chart — portable. |
| 12 | FinOps dashboard 1 — Executive cost | `components/finops/ExecutiveCostScreen.tsx` | None | — |
| 13 | FinOps dashboard 2 — Cost/DBU | `components/finops/CostDbuIntelligenceScreen.tsx` | None | — |
| 14 | FinOps dashboard 3 — AI/tokens | `components/finops/AiTokenIntelligenceScreen.tsx` | None | — |
| 15 | FinOps dashboard 4 — Optimization | `components/finops/OptimizationAdvisorScreen.tsx` | None | — |
| 16 | FinOps dashboard 5 — Anomalies | `components/finops/AnomaliesAlertsScreen.tsx` | None | — |
| 17 | Optimization + anomalies detail | `DatabricksOptimizationRoadmapSection.tsx`, `SectionSavingsReview.tsx`, `SectionCostWaste.tsx` | None | — |
| 18 | Notifications | `components/notifications/*` (8), `lib/notifications/*` | None | D4 owner-scoped; Web Push client. |
| 19 | Settings | `SettingsView.tsx`, `SettingsModal.tsx` | None | — |
| 20 | Manual + automatic refresh | `lib/refreshCoordinator.tsx`, `refreshScheduler.ts`, `components/shared/RefreshControls.tsx` | None | ACTIVE_SESSION_ONLY, login catch-up, per-tenant versions, BroadcastChannel — all portable; verify SSE/visibility after cutover. |
| 21 | Session presence | `lib/refreshCoordinator.tsx` (heartbeats) | None | — |
| 22 | CSV / XLSX / PDF / diagram export | `lib/csvGenerator.ts`, `excelExport.ts`, `pdfGenerator.ts`, `diagramExport.ts` | None | Client generators; backend FOCUS/CSV/XLSX endpoints unchanged. |
| 23 | Navigation / shell | `Sidebar.tsx`, `TopNav.tsx`, `Header.tsx`, `lib/navigationRegistry.ts` | Low | `next/image` in Sidebar → `<img>`; routing via React Router. |
| 24 | Shared UI kit | `components/shared/*` (35), `src/app/ui-kit/page.tsx` | Low | `next/navigation notFound()` → route guard; dev-gated by `VITE_UI_KIT`. |
| 25 | Design system / branding | `globals.css`, Tailwind config, Geist fonts | Low | `@font-face` instead of `next/font`; verified by `test/branding.test.ts`. |

**Mandatory preservation (unchanged by this migration):** FastAPI contracts, PostgreSQL schema + RLS,
financial precision (backend), tenant/connection isolation, ACTIVE_SESSION_ONLY, login catch-up,
manual refresh, permissions/auth, Bizmetric design, responsive layouts, no hardcoded customer config,
no secrets in `VITE_*`.

**Test parity:** 28 unit suites (`test/*.test.ts`) → Vitest; `e2e/*.mjs` Playwright acceptance
(p58h1/p58h2 active-session, u61/u62/u63, aws-token-economics) re-pointed to the Vite server.
