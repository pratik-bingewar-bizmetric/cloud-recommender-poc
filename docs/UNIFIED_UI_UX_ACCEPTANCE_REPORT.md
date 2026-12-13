# Unified UI/UX Acceptance Report

System Chrome + Playwright against the real app (frontend :3000, backend :8000, persisted AWS evidence). No paid or external calls were made.

| Subphase | Suite | Result |
|---|---|---|
| T1.3 | `e2e/aws-token-economics.acceptance.mjs` | 35/35 PASS (re-run after U6.2) |
| U6.1 | `e2e/u61-navigation.acceptance.mjs` | 17/17 PASS |
| U6.1B + U6.2 | `e2e/u62-foundations.acceptance.mjs` | 59/59 PASS |
| Frontend unit tests | `npm test` | 22/22 suites PASS (adds `u62-availability-contract`: 16 tests, `u62-configuration-and-guards`: 11 tests) |
| Type / lint / build | `tsc --noEmit`, `next lint`, `next build` (`NEXT_DIST_DIR=.next_verify`) | clean / clean / passes |

## What the U6.2 suite proves
- **NULL contract (component level, mock data):** actual value, confirmed zero (`$0.00`), missing -> NULL, access denied hides the value, partial (value + 40%), estimated, stale (with observation date), loading skeleton (never NULL/0), trend only with comparable evidence, empty chart is NULL, partial chart carries a coverage pill.
- **Filters:** financial vs operational option sets, inventory snapshot note instead of a range, cache key changes with provider and interval.
- **Loading:** stage loader renders only supplied states; error state offers Retry; a hung request ends in a timeout with Retry; AI workflow idle (all five stages pending), indeterminate without fake completed stages, staged only from reported state; reduced-motion disables the shimmer.
- **Stale responses (mock transport):** AWS (slow) then Azure (fast): the Azure result is shown and the slower AWS result never overwrites it.
- **Real Configuration page:** discovery KPI is never a premature zero; after discovery it shows the real value (49 resources, composition security 23 / storage 23 / networking 3, region eu-north-1, 1/1 data source); nine-field summary; no read-only/IAM over-claim; Continue to Monitoring; no simulated top-bar percentage.
- **Session restore (new):** a reload on `?view=configuration` and on `?view=monitoring&tab=tokens` keeps the selected connection instead of returning to the landing page.
- **Responsive (1920x1080, 1440x900, 1280x800, 768x1024, 390x844):** no horizontal overflow on the catalog, connection management (4 / 3 / 3 / 2 / 1 columns) and Configuration; sticky action bar never covers the last section; mobile navigation drawer opens (no Home); sidebar collapses.
- **Safety:** zero requests to sync/recover/metrics-retrieve/recommendation-generate/Groq/ingestion during all navigation and filter changes; no page errors or 5xx.

## Screenshots (`frontend/e2e/artifacts/`, git-ignored)
`u62_connections_{1920x1080,1440x900,1280x800,768x1024,390x844}.png`, `u62_configuration_{...}.png` (1440 is full-page), `u62_mobile_navigation_390x844.png`, `u62_ui_kit_{1440x900,390x844}.png`, plus U6.1 `u61_*.png`.

**Before/after:** pre-redesign screenshots of Configuration and Connection Management were not kept (the U6.1 images were overwritten by re-runs). The "before" state is reproducible from commit `6c189f8`. This is a gap in the required before/after evidence.

## Comparison with the approved references (visual inspection of the actual screenshots)
- **Design 01 (connections):** real provider logos from the approved SVG registry, compact cards, state indicators, teal selected border, consistent heights and action placement. Differences: no health dot colouring per card beyond the state text, and the header logo is smaller than in the reference; cards show only real fields (auth method, id, tenant, last verified), so heights vary slightly with optional rows.
- **Design 02 (configuration):** compact header, summary grid, four KPI cards, composition donut, Databricks table, sticky bar. Differences by design: figures come from the backend (49, not 10,842), "Billing" is NULL/"Not queried" instead of "Available", no "Read-Only Enforced" badge (that is application-level, not an IAM verification), the resource-composition legend is categories actually returned by AWS discovery, the scope tabs sit below the KPIs, and the bottom bar is inside the content column.
- **Designs 03 and 04:** not implemented yet (U6.3 / U6.4). No fidelity claim is made.

## Not verified
Tablet and 1920 renderings of Monitoring pages; keyboard/focus order and contrast audits were not run; Azure and GCP Configuration were exercised only through unit logic (their data-dependent states were not browser-tested against live accounts); error/timeout/loading acceptance uses the mock-transport catalog, not induced failures of the real page.

## U6.3 — Resources & Hierarchy Explorer, Cost & Waste correction
`e2e/u63-hierarchy-cost.acceptance.mjs`: **46/46 PASS in REPLAY mode** (recorded live AWS discovery run through the real backend code; the AWS SSO session expired during the run, so this is not a live browser verification). Covers: Configuration vs Explorer count reconciliation, every unique resource reachable through pagination, tree counts (root = sum of regions), global resources without a default region, node selection + breadcrumb, total/matching/shown counts, search/filter/empty state, Healthy NULL (no assumed health), estimated cost NULL (no USD 115.00), drawer sections and Escape, tree keyboard navigation, Cost & Waste AWS label without "Azure" and the evidence badge, MOCKED slow (skeleton), empty, duplicate-id (reconciliation warning) and 502 (error) overview, five viewports (no horizontal overflow; desktop tree ≈ 25–30% width; mobile hierarchy drawer), no chargeable/Groq/ingestion request.
Defect found and fixed by this suite: absolutely positioned `sr-only` header labels escaped the table's overflow clipping and caused page-level horizontal overflow at ≤1280px.
Design 03 comparison: two-panel layout, KPI cards, searchable tree with counts, breadcrumb, filterable/sortable/paginated table, right-hand drawer, mobile hierarchy drawer. Intentional differences: real values (48 resources, health NULL, cost NULL), no utilization/findings columns (no evidence), no fabricated provider hierarchy levels. Not verified: Azure/GCP explorer data, contrast and focus-ring audit.  
**U6.3F Update (2026-12-04):** Frontend `tsc --noEmit`, `next lint`, and `24/24` unit suites passed after U6.3F backend simulated-data removal; live AWS browser re-run remains gated on `aws login --profile finops-dev`.
