# AWS Historical Data Coverage & Bounded Recovery Plan (T1.3)

Account `435305479688` · connection `061000b0-3641-4fb7-a3e7-5b26cb9fcdae` · generated 2026-12-04. **No AWS request was made to produce this report**; it reads PostgreSQL and the application's deterministic plan builders.

## 1. Persisted coverage (VERIFIED)
| Period | Grain | Rows | Spend USD | Verified tokens | Estimated | Complete |
|---|---|---:|---:|---:|---|---|
| 2026-09-01 → 2026-10-01 | MONTHLY | 26 | 67.956745 | 55,619,819 | No | Yes |

Earliest = latest-complete = September 2026. October, November and December 2026 are **not persisted**; Last 24h/7d/30d/90d and Current/Previous Month return `no_records_in_interval` (never September data). 7 services, 7 models, region `us-east-1` only in billed usage types.

## 2. Source inspection
| Source | Status | Evidence |
|---|---|---|
| Cost Explorer (SERVICE + USAGE_TYPE, filtered to discovered AI services) | Used; 1 month persisted | T1.2A live sync, 2 requests, $0.01 |
| AI billing dimensions / usage groups | Used (`UsageQuantity`, `UnblendedCost`, `BlendedCost`) | T1.2 |
| CUR / CUR 2.0 exports | **None created or read.** Not inspected: no authorization to list S3/CUR definitions in this scope. Not created per instruction | — |
| Authorized billing datasets (Databricks `system.billing`) | Separate system; not AWS Bedrock | — |
| CloudWatch AWS/Bedrock, AWS/BedrockMantle | Descriptors only previously; datapoint retrieval **implemented, not executed** | `bedrock_metrics.py` |
| Invocation-log metadata | 0 records; eu-north-1 logging configured, delivery unverified | T1.2A |

Maximum retrievable date coverage was **not probed** (would require a Cost Explorer call). Cost Explorer retains ~13 months of monthly data (≈14 days of resource-level), so the 12-month plan is the practical maximum; actual earliest AI spend date is unknown until approved.

## 3. Approval plans (not executed) — computed, mapped to `POST /api/v1/aws/ai/billing/sync`
Each sync call = 1 `GetDimensionValues` + ≤ `max_pages` `GetCostAndUsage`; budgeted at $0.01/request (conservative), single attempt, no retries.

| Plan | Parameters | Max requests | Pages | Retries | Est. max cost |
|---|---|---:|---:|---:|---:|
| `t13-hist-monthly-12m` — covers **Oct, Nov, current Dec, and 12 months** in one query | `start_date=2025-12-01 end_date=2026-12-04 granularity=MONTHLY max_pages=3 approved=true` | 4 | 3 | 0 | $0.04 |
| `t13-hist-daily-90d` — last 90 days daily | `start_date=2026-09-05 end_date=2026-12-04 granularity=DAILY max_pages=5 approved=true` | 6 | 5 | 0 | $0.06 |
| **Total** | | **10** | | **0** | **≤ $0.10** |

Compatible periods are combined: one monthly request replaces separate Oct/Nov/Dec calls. Existing September is idempotently re-confirmed (upsert key now includes period end and region). Daily rows that fully cover a month supersede that month's aggregate; incomplete daily coverage keeps the monthly aggregate authoritative (no double counting). If pagination is exhausted the sync marks `is_partial` and rows record `source_complete=false`; coverage then shows `incomplete_coverage`. After approval, all later date ranges read from PostgreSQL with no further AWS calls.

## 4. CloudWatch retrieval plan (not executed) — `GET /api/v1/aws/ai/metrics/plan`, `POST /ai/metrics/retrieve`
Regions `eu-north-1`, `us-east-1`; namespaces `AWS/Bedrock` (6 unfiltered queries) + `AWS/BedrockMantle` (3). Per window: 18 metrics, **12 max requests** (2 regions × 2 namespaces × 3 pages), 0 retries, **≤ $0.00054** at $0.01/1,000 metrics. Period chosen by retention: 60 s ≤15 d (window ≤1 d), 300 s ≤63 d, 3600 s ≤455 d. Queries are unfiltered (no `ModelId`), which AWS documents as the complete total including requests that failed before model resolution; per-model queries need ModelId values discovered first (deferred). Billed model display names are not Bedrock `ModelId`s and are not used as dimensions.
