# Bizmetric FinOps Design System (U6.1 / U6.1B / U6.2)

Single theme source: `frontend/tailwind.config.ts` (Tailwind) + `frontend/src/app/globals.css`. No second component library or chart library was added (the application has none; the one chart added is a dependency-free SVG donut).

## 1. Colour tokens
| Token | Value | Use |
|---|---|---|
| `bm-orange` | `#F06828` (sampled from `public/bizmetric-logo.png`) | brand mark, orange accents |
| `bm-teal` | `#00A888` (logo) | brand mark, selected-connection border, header icon tint |
| `bm-deep` | `#005A60` | dark brand surfaces |
| `brand-600` | `#2563EB` | ordinary operational interaction |
| `accent-purple` | `#7C3AED` | AI functionality only |
| `navy-900 / 500`, `background`, `slate-200` | `#0F172A / #64748B / #F8FAFC / #E2E8F0` | text, secondary text, page, borders |
| `accent-emerald / amber / rose` | `#16A34A / #D97706 / #DC2626` | success / warning / critical |

Logo colours were measured in Chrome by sampling the PNG (8-level quantisation, so ±7 per channel).

Scale: page heading 24-30px, KPI value 24-30px, card title 13-15px, body 13-14px, metadata 11-13px, card radius 16px (`rounded-2xl`), gap 16px.

## 2. Component inventory
**Existing and reused/extended:** `FinOpsSkeletons` (`KpiCardSkeleton`, `ChartSkeleton`, `TableSkeleton`), `GlobalLoadingIndicator`, `loadingManager`, `ConnectionStatusIndicator`, `ResourceDetailDrawer`, `cloudIcons` provider SVG registry, `financials.ts` (`toFiniteNumber`, null-safe formatters), `TopLoadingProgressBar` (rewritten: now indeterminate).

**New (all in `frontend/src/components/shared/` unless noted):**
`MetricCard`, `MetricValue`, `MetricTrend`, `DataAvailabilityIndicator`, `DataFreshnessIndicator`, `ChartCard`, `ChartEmptyState`, `DonutChart`, `DashboardGrid`, `PageHeader`, `FilterToolbar`, `DateRangeSelector`, `DashboardSkeleton` (+ `MetricCardSkeleton`), `AnimatedDataLoader`, `CloudProviderIcon`, `ResourceStatusIndicator`, `EvidenceAccordion`, `AIAnalysisWorkflow`; `components/ConfigurationSummary.tsx`; libs `availability.ts`, `dateRanges.ts`, `dashboardFilters.ts`, `requestGuard.ts`, `useGuardedRequest.ts`, `configurationSummary.ts`.

**Not built yet:** `ResourceHierarchyTree`, `ResourceInventoryTable`, a drawer redesign, `AIRecommendationCard`, `FinancialImpactSummary`, `CostApprovalDialog` (later subphases).

`/ui-kit` (development/test only; 404 in production unless `NEXT_PUBLIC_UI_KIT=1`) renders every state with labelled sample values and mock transport. It is the browser-acceptance harness and never calls a provider.

## 3. Canonical data-availability contract (`lib/availability.ts`)
States: `available, verified_zero, no_data_observed, no_datapoints, not_queried, partial_data, estimated, stale, approval_required, authentication_required, access_denied, compute_unavailable, unsupported, provider_error, network_error, loading`. Backend aliases (`permission_denied`, `no_data`, `warehouse_unavailable`, ...) are normalised.

| Input | Display |
|---|---|
| finite value, `available` | formatted value |
| `0` / `verified_zero` | the real zero (`$0.00`, `0%`) |
| `null`, `undefined`, `""`, `NaN`, non-numeric | `NULL` + reason tooltip |
| `partial_data`, `estimated` | value + qualifier pill (coverage %) |
| `stale` | value + "Stale · <observation date>"; NULL if no observation time |
| `approval_required`, `access_denied`, `authentication_required`, `compute_unavailable`, `unsupported`, `provider_error`, `network_error`, `no_datapoints`, `not_queried` | NULL (any value ignored) + reason |
| `loading` | shimmer skeleton, never NULL or 0 |

Helpers never invent zeros: `sumKnown` returns null when nothing is known, `ratioPercent`/`trendPercent` return null without a positive comparable denominator, `toChartSeries` keeps null gaps. Backend unavailable numbers must be JSON `null` (no backend contract was changed in U6.2; existing T1.3 responses already follow this).

## 4. Filter contract (`lib/dashboardFilters.ts`, `lib/dateRanges.ts`)
`DashboardFilters` = provider, internal connection UUID (separate from provider scope id), scope id, resource scope, region, service, resource type, model, range id, UTC start (inclusive), UTC end (exclusive), granularity. `filterKey()` makes any change of provider/connection/scope/interval produce a different cache/dedupe key. Ranges are half-open `[start, end)` UTC. Financial pages offer *latest billing period, current/previous month, 30/90 days, 12 months, custom*; operational pages offer *1h, 24h, 7d, 30d, 90d, custom*; inventory pages are snapshots and get no range selector, only the observation time. `FILTER_CHANGE_TRIGGERS_PAID_CALLS = false`: filter changes read persisted data only.

## 5. Loading architecture
- Page/widget: `DashboardSkeleton`, `MetricCardSkeleton`, `ChartSkeleton`, `TableSkeleton` (shimmer; same footprint as the final cards).
- Process: `AnimatedDataLoader` shows only stages the caller reports; without stages it is indeterminate; it has timeout and retry states. No percentage is ever shown or simulated (the previous top bar simulated progress and `ConfigurationView` passed a fixed `50%`; both were removed).
- AI: `AIAnalysisWorkflow` starts idle and has no timers; it advances only from reported state and is indeterminate when only a pending request is known.
- Reliability: `RequestGuard` / `useGuardedRequest` abort the previous request, ignore superseded responses, share identical in-flight requests, clear data from another key, and end in a timeout error instead of loading forever.
- `prefers-reduced-motion` replaces shimmer and the indeterminate bar with static fills.

## 6. Configuration redesign (Design 02)
Compact active-account header (provider logo, name, id, auth method, real connection state, Switch Account, Refresh Discovery); nine-field summary grid; four discovery KPI cards (skeletons while discovering, NULL when not queried/failed); resource-composition donut only with real category evidence; structured Databricks workspace table (checkbox, workspace + id + console link, authentication, monitoring, billing [NULL, "not queried"], required action; Select All / Clear All kept); sticky action bar inside the content column (does not cover the sidebar or the last section, leaves room for the floating notification button).

## 7. Known legacy components and remaining false-zero patterns
Pages that still use their own loading/NULL handling and are **not** migrated to the shared components: `SectionTokenEconomics` (Azure OpenAI view: `?? 0` token and `"0.0000"` cost defaults remain), `AwsAiTokenFinopsPanel` (skeleton + stale guard added, KPI cards not migrated; U6.4), `SectionCostWaste`, `FinOpsCommandCenterView` (Databricks; DBU/trend false zeros fixed, KPI cards not migrated), `SectionCentralizedMonitoring` (skeleton + two NULL fixes only), `TokenConsumptionChart`, `AwsNetworkObservabilityPanel` (`bytesIn: p.value ?? 0`), `AwsGlueIntelligencePanel` (`max_capacity ?? 0.0625` default), Hierarchy/Health/Alerts/Log Explorer views, `AnomalyDetailDrawer`, `FinancialKpiDrawer`.
