# U6.3 — Azure Token Economics: Root Cause and Recovery Report

Evidence classes: **CLI-VERIFIED** = independent Azure CLI output supplied 2026-12-04 (taken as given; the raw output was not re-run here). **CODE-VERIFIED** = read in the repository and covered by a test. **UNVERIFIED** = hypothesis. **LIVE** = a real provider call made by this work. No Azure call was made by this work.

## 1. Verified facts (CLI-VERIFIED, 2026-12-04)
| Fact | Detail |
|---|---|
| Identity | Azure CLI authenticated with the organizational user; both subscriptions are in one tenant. |
| Azure subscription 1 | `f718c261-ab85-49fd-907e-99c022cc2aeb` — **Disabled**. |
| Microsoft Azure India | `9636348b-8445-4441-94d2-f6191f131721` — **Enabled**. |
| Inventory | 21 resources / 16 resource types (CLI). The application shows 20. |
| Native AI | `az cognitiveservices account list` and `az resource list` filtered to `Microsoft.CognitiveServices` / `Microsoft.MachineLearningServices` returned **nothing**. No valid AI resource id exists. |
| Other candidates present | Databricks workspace `adb-deaccelerator-dev`, Databricks access connector, an Application Insights resource, `FinopsBackendApp`. Their existence is **not** evidence of token consumption. |
| Cost Management | Query API returned **HTTP 429 twice** (ActualCost, 2026-09-01..11-30, grouped by ServiceName; second attempt with a valid JSON body file). Historical spend and token billing were **not retrieved**. |

## 2. Root cause of the screenshot (Azure India, 90 days, daily)
The screenshot is **expected for the verified provider state**, but the page described it wrongly. Three separate problems:

1. **Primary cause (provider state, CLI-VERIFIED):** there is no eligible AI resource, so there is nothing to query. "Operational tokens NULL" is correct. It is *not* evidence that Azure Monitor token metrics are broken and *not* proof of zero consumption.
2. **Mislabelled state (CODE-VERIFIED, fixed):** `monitoring_service.get_token_economics` mapped "no AI accounts discovered" to `data_status="no_data_available"`, and the UI rendered every `no_data_available`/unknown status as the generic **"Telemetry Instrumentation Required"** and told the user to *deploy* an Azure OpenAI resource. New status `no_eligible_resources` has an accurate message and a distinct badge; no deployment advice.
3. **Unsupported claims (CODE-VERIFIED, fixed):** `SectionTokenEconomics.tsx` hard-coded "Attribution 100% reconciled to retail catalog meters" and "No active model rate meters loaded"; five tiles said "No telemetry available". Replaced by measured attribution (only for live telemetry with tokens) or NULL with a reason.

Additional defects found in the same code path (would have hit a *real* AI resource):
- **Every non-403 failure was reported as "Azure Monitor returned HTTP 200 … zero datapoints"** (400, 404, 429, 5xx, transport errors). Fixed: `provider_error` / `unsupported_metrics` / `unavailable_permission_required` with the real HTTP status and step. Tests: `test_phase_u6_3_azure_token_metrics_status.py`.
- **Unverified metric names in one request** (`InputTokens,OutputTokens,TotalTokens` alongside the documented OpenAI names). Azure Monitor rejects a request that names a metric the resource does not expose (UNVERIFIED for this tenant; documented behaviour). Fixed: read `metricDefinitions` first and query only supported token metrics (`_azure_supported_token_metrics`). **IMPLEMENTED / TEST VERIFIED (mock transport); NOT LIVE VERIFIED** — it adds one definitions call per AI resource, and none is eligible right now.
- **Live telemetry with tokens was priced entirely at the gpt-4o public rate** regardless of model (code comment: "GPT-4o baseline"). **Not fixed** (no model/deployment attribution exists); remains an assumption-based number and is listed as a blocker.
- **Granularity:** the "no datapoints" message now states the actual query granularity (`P1D`) and window; it no longer implies hourly data for a daily query.
- No Cost Management query exists in the token path at all: **historical billed tokens/expenditure are NOT IMPLEMENTED for Azure** (billing-first recovery is the next step, blocked by 429 and approval, section 6).

## 3. Required state for the verified evidence (derived, not hard-coded)
| Item | State | Source of the state |
|---|---|---|
| Subscription | Microsoft Azure India — Enabled | ARM subscription state (`classify_subscription_state`) |
| Visible inventory | 21 per CLI vs 20 in the app — **unreconciled** | `reconcile_inventories` (needs both id lists, section 5) |
| Native AI accounts | 0 → `no_eligible_resources` | discovery result |
| Operational input / output tokens | NULL — no eligible resource identified | `no_eligible_resources`; **no Monitor query is sent** (tested) |
| Historical billed tokens | NULL — billing evidence not retrieved | no Cost Management result persisted |
| Historical AI expenditure | NULL — Cost Management throttled | `DataAccessState.THROTTLED` |
| Official pricing coverage | NULL — no applicable denominator | no priced AI meters |

## 4. Subscription lifecycle (CODE-VERIFIED)
`services/azure_live/lifecycle.py::classify_subscription_state`: Enabled → everything supported; Warned/PastDue → read access but **no financial sync**; Disabled/Deleted/other → **no live discovery, no financial sync**, historical evidence still inspectable; missing/unknown state is **never assumed Enabled**. Connections are never deleted automatically. Authentication success and subscription availability are separate facts. **Gap:** the Cost Management route does not yet call this classifier (the route has no subscription state at hand) and the Connection Management card does not yet show "Disabled" (the connection API does not carry the ARM subscription state). The Configuration page already refuses to select a Disabled subscription. These two wiring items are **NOT IMPLEMENTED**.

## 5. Resource-count discrepancy (21 vs 20) — UNRESOLVED
The CLI id list was described but not attached, so a real comparison could not be run. `inventory_reconciliation.reconcile_inventories(cli_ids, app_ids, exclusion_reasons, timestamps)` returns matched / missing / additional / excluded-with-reason / duplicates and **never forces the counts to agree**. Candidates named in the request (`FinopsBackendApp`, the SQL `master` database, child resources, resource-group scope, unsupported types, stale snapshot) are **hypotheses**. Code-level observations: the Azure monitoring path drops `Microsoft.Features/*` and CognitiveServices `/projects` children from some counts; no rule in `azure_inventory.py` excludes `master` databases by name. **To close this:** supply `az resource list --query "[].id" -o tsv` and the application's resource ids for the same subscription/time; run the function; show the exclusion reason in the UI if scope-driven.

## 6. Cost Management throttling (HTTP 429)
Findings (CODE-VERIFIED): two code paths query Cost Management. `services/azure_live/data_service.cost` (used by the Azure live routes) mapped 429 to a generic `ERROR` with a message but had **no cooldown, no de-duplication, no cache, no backoff**; the legacy `services/azure/cost_management_service.py` returned `SOURCE_UNAVAILABLE` "HTTP 429" without Retry-After. Neither path polls on a timer; both run per request, so repeated account selection or page loads would repeat a throttled query.

Implemented (**IMPLEMENTED / TEST VERIFIED**, `throttle_guard.py`, `test_phase_u6_3_azure_cli_findings.py`):
- new `DataAccessState.THROTTLED`; a throttled domain has `items=None, count=None` (never `[]`/0), message "Spend is unknown, not zero", `retry_after_seconds`, and keeps the **last valid result** with `stale=true` and `last_success_at`;
- cooldown honours `Retry-After`, floor 30 s, exponential backoff on repeated 429 (cap 15 min), jitter only lengthens the wait;
- **one** network attempt per throttled request (no retry), and **zero** requests while cooling down;
- identical simultaneous requests share one call (only the real caller updates the guard);
- state is scoped per connection + subscription + period (another subscription is unaffected);
- legacy service now reports 429 as throttled with Retry-After.
Not done: persistence of the guard across process restarts (in-memory), frontend rendering of `throttled`, and an operation budget; **no further Cost Management query should be sent until a retry interval and budget are approved.**

## 7. Other AI consumption sources (Databricks, application, external LLMs)
No evidence was inspected or inferred. Databricks Model Serving / AI Gateway / Foundation Model APIs, `FinopsBackendApp` LLM calls and external providers (Marketplace billing) must stay **separate** from Azure infrastructure spend unless attribution evidence exists. Carried to U6.5–U6.8 (Databricks `system.billing.usage` / serving tables need an approved SQL warehouse; the `databricks_aws_cli_profile` setting defect is also open). No prompt content is read; no inference is run.

## 8. Proposed bounded live retrieval plan (NOT EXECUTED — needs approval)
| Step | Operation | Count | Budget |
|---|---|---:|---|
| 1 | `GET /subscriptions/{id}` (state, Enabled sub only) | 1 | free (ARM read) |
| 2 | `GET …/resources?$filter=resourceType eq 'Microsoft.CognitiveServices/accounts'` | 1 (+paging) | free |
| 3 | `POST …/Microsoft.CostManagement/query` ActualCost, **monthly** granularity, group by ServiceName + MeterCategory, last complete months | **1**, 0 retries, after the Retry-After interval | pricing of the Query API itself was not verified here (Cost Management is generally not charged per call, but it is rate-limited, as the 429 shows); confirm on the official pricing page before running |
| 4 | Monitor metricDefinitions + metrics | only if step 2 finds an AI resource | Azure Monitor metrics API charges per query beyond free tier: confirm on the official pricing page before running |
Stop at the first 429; record `Retry-After`; do not retry in the same run. Required roles: Reader, Cost Management Reader, Monitoring Reader (read-only). The API cost register workbook does not exist in this repository (`docs/FinOps_Cloud_API_Cost_Register.xlsx` was not found), so no register entries were updated; the operations above are the new/changed ones to add in U6.9.

## 9. Test and verification status
Backend (mock transport only): lifecycle 3, reconciliation 3, throttle guard 5, cost throttling/preservation/dedupe/scoping 4, no-eligible-AI 1, token-metric status 5 — all pass. Frontend static guards pass (attribution/rate claims removed). **Browser:** Azure Token Economics states were **not** browser-verified (no Azure connection was exercised; AWS acceptance only). **LIVE:** none.

## 10. Capability classification
| Capability | Status |
|---|---|
| Truthful Azure token status (no-eligible / provider-error / unsupported / permission) | IMPLEMENTED / TEST VERIFIED |
| Metric-definition discovery before queries | IMPLEMENTED / TEST VERIFIED; NOT LIVE VERIFIED |
| Cost Management 429 handling (throttled state, cooldown, dedupe, preserved evidence) | IMPLEMENTED / TEST VERIFIED; NOT LIVE VERIFIED |
| Subscription lifecycle classifier | IMPLEMENTED / TEST VERIFIED; wired into `azure_live` Cost Management route in U6.3F (`409 SUBSCRIPTION_DISABLED`) |
| Inventory reconciliation (21 vs 20) | IMPLEMENTED / TEST VERIFIED; the live comparison is UNRESOLVED |
| Historical Azure AI billing recovery / normalization / attribution / reconciliation | CSV import (`AzureBillingCsvImporter` + `POST .../billing/import-csv`) **IMPLEMENTED / TEST VERIFIED** in U6.3F; live Cost Management query blocked by 429 + approval |
| Azure operational token telemetry | BLOCKED (no eligible AI resource) |
| Databricks / external LLM consumption | NOT IMPLEMENTED (U6.5–U6.8) |
