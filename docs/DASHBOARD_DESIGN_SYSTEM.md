# Bizmetric FinOps Dashboard Design System (Phase 07)

**Scope:** Reusable design system for the five FinOps dashboards (`ExecutiveCostScreen`, `CostDbuIntelligenceScreen`, `AiTokenIntelligenceScreen`, `OptimizationAdvisorScreen`, `AnomaliesAlertsScreen`) in `frontend-vite/src/components/finops/`.

## 1. Brand & Theme Tokens
- **Bizmetric Orange:** `#F06828` (`bm-orange`) — primary brand mark & warning accents
- **Bizmetric Teal:** `#00A888` (`bm-teal`) — active workspace/connection highlight & positive savings
- **Bizmetric Deep:** `#005A60` (`bm-deep`) — dark brand surfaces
- **Brand Blue:** `#2563EB` (`brand-600`) — primary interactive actions & links
- **Accent Purple:** `#7C3AED` (`accent-purple`) — AI token & optimization intelligence accents
- **Typography:** Geist Sans (`GeistVF.woff`) & Geist Mono (`GeistMonoVF.woff`) via local `@font-face` (`tabular-nums` for all financial figures).

## 2. Layout & Interaction Rules
1. **Maximum 5 Primary KPI Cards per Screen:** Responsive `grid-cols-1 sm:grid-cols-2 xl:grid-cols-5` (or `xl:grid-cols-4`).
2. **Actionable KPIs:** Every primary KPI card is a keyboard-accessible `<button type="button">` that opens `KpiDetailDrawer` (`onSelectKpi`) with calculation provenance, coverage, and freshness metadata.
3. **Honest Availability Contract (`lib/availability.ts`):** Unavailable metrics render `NULL` + `DataAvailabilityIndicator` tooltip (never fabricated zeros). Confirmed zeros render `$0.00` / `0%` with `verified_zero`.
4. **Freshness & Refresh:** `DataFreshnessIndicator`, `ProvenanceBanner`, and scoped `RefreshButton` (`ACTIVE_SESSION_ONLY`, manual refresh, automatic publication updates).
5. **Exports & Filtering:** Global date/workspace/cloud filters, searchable tables, and CSV / XLSX / PDF export controls.
