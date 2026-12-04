# U6.3 — Resource Hierarchy and Provider-Specific Financial Correctness

Evidence classes: **LIVE** = real backend/provider response observed 2026-12-04 before the AWS SSO session for profile `finops-dev` expired (~06:15 UTC); **REPLAY** = the recorded live discovery re-run through the real backend code and served to the browser (used because the session expired; not live); **MOCKED** = browser/transport mock; **UNIT** = test without a provider.

## 1. Hierarchy Explorer — exact root cause (LIVE + CODE)
The explorer showed "49 resources" and an expanded group with no rows:
1. **Group membership was guessed in the browser.** `SectionCentralizedMonitoring.tsx` (hierarchy tab) rebuilt each group's rows with `health_records.filter(h => h.resource_id.includes(rg.group_name))`. The backend group name for AWS came from `monitoring_service._build_group_summaries`: `r.resource_group or r.project_id or "general"` — AWS resources have neither, so every resource went to the group **"general"**. No ARN contains the string "general", so the filter returned **zero rows** for a group that reported 49.
2. **49 vs 48 healthy:** the same function mapped health by `resource_id`; two rows shared one id (below), so the map held 48 ids.
3. **The duplicate row:** `aws/connectivity_service.discover_resources` collected route tables with `re.findall(r"<routeTableId>…")`. EC2 repeats the id inside each `<associationSet><item>`, so a route table with an association was emitted twice (`rtb-0d94f2729e7961763`). Real inventory: **49 rows, 48 unique resources** (LIVE).
4. Not causes: wrong endpoint/connection id, pagination, CSS, virtualization, permissions.

Fixes: `_group_key` is the single source of group membership (id, name, region, category) used by both the records and the summaries; records now carry `group_id`, region, category, tags, cost, pricing status, health evidence and snapshot time (additive, nullable); route tables are de-duplicated (`extract_unique_route_table_ids`); the browser no longer re-derives membership.

## 2. Inventory reconciliation
| | Rows | Unique | Notes |
|---|---:|---:|---|
| Before (LIVE) | 49 | 48 | duplicate route table |
| After (LIVE, backend) | **48** | **48** | IAM roles 23 + S3 buckets 23 (global) + VPC 1 + route table 1 (eu-north-1) |
| Tree | 48 | | Global 46 (Security 23, Storage 23) + eu-north-1 2 (Networking 2) |
The reference "49" was a duplicate-inflated count, not a permanent truth. The UI shows total inventory, matching count and shown range separately, and raises a reconciliation warning (tree vs records vs group totals vs health distribution vs KPI) instead of merging duplicates silently. Global resources get no default region.

## 3. USD 115.00 — root cause (CODE + LIVE)
`services/inventory/aws_inventory._to_discovered_resource` hard-coded a monthly cost per resource *type*: **S3 bucket = $5.00**, EC2 instance $72.50, RDS $68.00, Lambda $4.50, and EBS volumes priced from a **default of 100 GB** when no size was discovered. The account has 23 S3 buckets: **23 × $5.00 = $115.00 exactly**. Nothing in discovery supports it (bucket size, storage class and requests were never retrieved). Classification of the hypotheses: **C** (hardcoded fallback) and **E** (unsupported by evidence) are true; **A** (wrong label) is also true — `lib/financials.ts` and `SectionCostWaste.tsx` labelled every non-GCP provider "Azure Retail Prices", and `data_provenance` was hard-coded `verified_pricing_catalog`; **B/D** (Azure pricing used for AWS, cross-provider cache) are **not** the cause: the AWS value never touched an Azure catalog, only its label did. The "730 hours" text was a generic assumption string and played no role in 115.00.
Also found: `aws/pricing_service._fetch_live_pricing` queries Price List with **MaxResults=1 filtered by location only** and defaults the rate to `0.05`/h, i.e. an arbitrary first product; its static fallback gives every unknown type $7.30/month. That service is not on the Cost & Waste path, was **not** changed, and is listed as a blocker.

Fix (AWS only, `price_aws_resource`): no-charge types (IAM, VPC, subnet, route table, security group, internet gateway) are a **verified $0.00**; an EBS volume is priced only with a known size (`provisional`); everything else is **unpriced** (`pricing_status="unpriced"`, null cost). Totals: `cost_evidence.estimated_total` is **null while any resource is unpriced**; `priced_subtotal` is reported separately; verification is `unavailable | partially_supported | assumption_based | estimated` and is **never "verified" from arithmetic alone** (the drawer badge "Deterministic Proof Verified" and the hard-coded realized-savings `$0.00` were removed). Live result: estimated total **NULL**, priced subtotal $0.00 (25 resources), 23 S3 buckets unpriced, verification `partially_supported`, savings **NULL** (cannot be evaluated while unpriced).

## 4. Provider-specific pricing matrix
| Provider | Sources used by the corrected path | Never used |
|---|---|---|
| AWS | no-charge resource types; offline EBS regional unit rates (provisional); Cost Explorer for billed spend (T1.3, separate scope) | Azure Retail Prices, GCP Catalog |
| Azure | Azure Retail Prices API (unchanged) | AWS/GCP catalogs |
| GCP | Cloud Billing Catalog (unchanged) | AWS/Azure catalogs |
| Databricks | system.billing tables (U6.5) | — |
AWS AI billing ($67.956745, T1.3) is a subset of AWS spend, not account expenditure; the evidence notes say so. Azure/GCP inventory estimates keep their previous numeric behaviour (unpriced counts are exposed; the "incomplete → null" rule applies to live AWS only) — a **remaining defect** for those providers.

## 5. Health semantics
Live AWS records no longer default to "healthy" with the invented text "Verified operational with active heartbeats": new states `not_applicable` (IAM, S3, VPC, route table, security group, subnet, KMS — no health signal) and `unknown` (signal exists, not observed); telemetry coverage for live AWS = share with **observed** health evidence (0% for a discovery-only inventory, not 100%). The Explorer shows Healthy / At risk / Unhealthy as NULL with a reason when no resource has observed health. **Remaining:** Azure/GCP health heuristics still key off resource-name substrings and fixed narratives ("Intermittent HTTP 504", "82% of 100 connections"), the AWS/Azure/GCP time-series, error-rate and alert generators in `monitoring_service` are simulation-derived, and the 7-day KPI "Error Rate 0.0%" is computed from `max(errors+500, 1000)` operations — **not evidence-based**; none were changed.
Tech Debt: the "missing governance tags" rule fired on 48/48 resources because discovery never fetches IAM/S3/VPC tags; it is now skipped when `tags_evidence = not_retrieved` (48 → 0 on this account).

## 6. Implementation
Backend: `schemas/inventory.CostEvidence`, `schemas/monitoring` (health states, canonical record fields, KPI/group cost fields), `services/inventory/{cost_evidence,aws_inventory,waste_debt_engine}`, `services/monitoring/monitoring_service`, `services/aws/connectivity_service`. Frontend: `lib/resourceHierarchy.ts` (tree, filters, sort, pagination, reconciliation), `ResourceHierarchyExplorer`, `shared/ResourceHierarchyTree` (WAI-ARIA tree, roving tabindex, arrow/Home/End/Enter), `ResourceInventoryTable`, `ResourceInventoryDrawer` (opening it starts no telemetry, paid call or AI), `lib/financials.ts` + `FinancialKpiDrawer` + `SectionCostWaste` (provider-specific label, NULL, evidence badge). Hierarchy: AWS Account → Region/Global → Category → Resource; Azure/GCP: scope → resource group/project (or explicit Unassigned). Databricks hierarchy is not in this view (U6.5).

## 7. Shared-component adoption (migration matrix)
| Page | State |
|---|---|
| Configuration, Connection cards, Hierarchy Explorer | shared contract |
| Cost & Waste | partial: provider label, NULL, evidence badge (KPI cards not migrated) |
| Token Economics (Azure) | NULL/status fixes only |
| Accounts, Resources, Health, Active Alerts, Log Explorer, Monitoring Overview, optimization views, Databricks views | **legacy / not migrated** |

## 8. Automatic outbound operations (audit)
Configuration load (AWS): `getAwsResources` → read-only `ListRoles`, `ListBuckets`, `DescribeVpcs`/`DescribeRouteTables`… per scanned region (~5 s, free per AWS pricing; uncached per page load, repeated on every visit). Hierarchy tab: `POST /monitoring/overview` runs the same discovery again plus pricing/health (a second full discovery per tab load; the 5-minute in-memory overview cache is per process). **Not expanded; no deduplication added** — recommendation: share one persisted discovery snapshot between Configuration and monitoring. No Cost Explorer, CloudWatch metric query, Groq or ingestion request was issued by any navigation or filter change (browser-asserted).

## 9. Test evidence
Backend (isolated DB, `APP_ENV=testing`): affected set 48 passed before and after; new `test_phase_u6_3_inventory_and_cost_integrity` 10, `…_azure_token_metrics_status` 5, `…_azure_cli_findings` 13 — all pass. Full backend suite (isolated DB, `ALLOW_DEMO_FIXTURES=false`): **1219 passed, 35 failed, 9 skipped** versus the known baseline 1194 / 32 / 9. The 32 are the same baseline failures; the **3 extra** (`test_aws_phase2_routes`, `test_aws_inventory_real_account_integrity`, `test_centralized_monitoring_aws_overview_real_account`) fail with `AwsAuthenticationError … profile 'finops-dev' could not be resolved` — the expired SSO session (environment), not U6.3 code. Six existing tests were updated deliberately (4 Azure token mocks now answer `metricDefinitions`, the 429 test expects the new `throttled` state with a cooldown ≥ the provider Retry-After, and two status allow-lists gained the new truthful statuses); no security assertion was changed. mypy clean on the four new modules. Frontend: `tsc`, `next lint` clean; unit suites include `u63-resource-hierarchy` (14), `u63-static-guards` (8). Browser `u63-hierarchy-cost.acceptance.mjs`: **46/46 in REPLAY mode** (not live: the AWS session expired mid-run) covering counts reconciliation, every resource reachable through pagination, tree/breadcrumb/filters/search/empty state/drawer/keyboard, NULL KPIs, no USD 115.00, Cost & Waste label and badge, MOCKED slow/empty/duplicate/error overview, five viewports with no horizontal overflow, mobile hierarchy drawer. Not re-run after the session expired: `u62-foundations` (needs live discovery) and `aws-token-economics` T1.3 live suite (account-selection probe and page load need AWS) — **regression for those two is unconfirmed after U6.3's changes**; the last passing runs (59/59, 35/35) predate U6.3.

## 10. Screenshots (`frontend/e2e/artifacts/`, git-ignored)
`u63_hierarchy_overview_1440x900.png`, `u63_hierarchy_expanded_filtered_1440x900.png`, `u63_resource_drawer_1440x900.png`, `u63_cost_waste_corrected_1440x900.png`, `u63_mobile_hierarchy_390x844.png`, `u63_mobile_inventory_390x844.png` (replay data). No NULL/loading standalone screenshots were taken (covered by assertions).

## 11. API operations and cost exposure
New provider operations: **none** in the AWS work. Azure: `metricDefinitions` (one read per eligible AI resource, only when one exists; none exists now). Estimated charges incurred by this work: **$0** (the AWS discovery calls made for diagnosis are the same free read-only describe/list calls the app makes on page load; no Cost Explorer, CloudWatch or Groq call).

## 12. Blockers
AWS SSO session expired (user must run `aws login --profile finops-dev` for live re-verification); Azure Cost Management 429 and approval for any new query; 21-vs-20 reconciliation needs both id lists; pre-existing 32 backend baseline failures. *(Resolved in U6.3F: simulated `math.sin` series, `max(error_count + 500, 1000)` error rate, `gpt-4o` baseline pricing, Azure/GCP health heuristics, `aws/pricing_service` `MaxResults=1`, and Cost Management subscription-state wiring; see [U6_3F_HISTORICAL_EVIDENCE_AND_DATA_INTEGRITY_REPORT.md](file:///c:/Users/pratik.bingewar/OneDrive%20-%20bizmetric.com/Desktop/Workspace/cloud-recommender-poc/docs/U6_3F_HISTORICAL_EVIDENCE_AND_DATA_INTEGRITY_REPORT.md).)*
