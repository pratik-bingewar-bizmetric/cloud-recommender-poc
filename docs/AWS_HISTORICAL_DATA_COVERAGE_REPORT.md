# AWS Historical Data Coverage Report (T1.3A — live recovery executed)

Account `435305479688` · connection `061000b0-3641-4fb7-a3e7-5b26cb9fcdae` · executed 2026-12-04 (UTC 2026-12-03) through the application's approval-gated APIs. All figures below are **actual provider evidence**, not estimates.

## 1. Provider requests and charges (authorized: ≤ 10 CE requests / ≤ $0.10; ≤ 12 CloudWatch requests / ≤ $0.05; 0 retries)

| Operation | Requests | Billable units | Est. charge | Retries | Notes |
|---|---:|---|---:|---:|---|
| Cost Explorer recovery #1 (`POST /ai/billing/recover`) | 3 (1 discovery + 1 monthly page + 1 daily page) | — | $0.03 | 0 | Both phases complete (no pagination truncation) |
| Cost Explorer recovery #2 (re-run to populate the query-coverage ledger added after #1) | 3 | — | $0.03 | 0 | Idempotent upsert; no duplicates |
| **Cost Explorer cumulative** | **6 of 10** | | **$0.06 of $0.10** | 0 | |
| CloudWatch GetMetricData #1 | 4 (2 regions × 2 namespaces, 1 page each) | 18 metric queries | $0.00018 | 0 | Returned data; not persisted (feature added after) |
| CloudWatch GetMetricData #2 (re-run to persist) | 4 | 18 metric queries | $0.00018 | 0 | Datapoints + query windows persisted |
| **CloudWatch cumulative** | **8 of 12** | **36 metric queries** | **≈ $0.00036 of $0.05** | 0 | Worst case planned: 54 queries / $0.00054 per run. Rate $0.01 per 1,000 metrics requested (AWS CloudWatch pricing); the eu-north-1 regional rate was not separately confirmed, the $0.05 server-side guard bounds any variance |
| Groq `/models` listing | 1 (no data sent) | — | $0 | 0 | Availability check |
| Groq generation | 1 | 2,426 in / 2,519 out tokens | ≈ $0.0026 | 0 | See `GROQ_TOKEN_OPTIMIZATION_ARCHITECTURE.md` |

The shared budget is enforced **server-side across the whole operation** (discovery + every page of every phase share one `AwsBudgetGuard`; settings ceilings override any client value). The 10-request limit was never approached.

## 2. Coverage by month (12-month MONTHLY query, 2025-12-01 → 2026-12-03)

| Month | Provider response | AI spend USD | Verified tokens | Coverage |
|---|---|---:|---:|---|
| 2025-12 … 2026-08 (9 months) | Queried; **no AI billing rows returned** | — | — | complete (full months) |
| **2026-09** | Monthly aggregate, 26 rows, 7 services | **67.956745** | **55,619,819** | complete 30/30, finalized |
| 2026-10 | Queried; no AI billing rows returned | — | — | complete |
| 2026-11 | Queried; no AI billing rows returned | — | — | complete |
| 2026-12 | Queried; no AI billing rows returned | — | — | **partial 2/31 days, estimated** (never compared with complete months) |

"Queried, no AI billing rows returned" is the provider's answer for that period (recorded in `aws_ai_billing_query_periods`), shown distinctly from "never queried". It is not a claim about operational usage.

## 3. Daily recovery (DAILY query, 2026-09-04 → 2026-12-03, 90 daily buckets, complete)
AI billing exists on exactly **two days**:

| Day | Rows | Spend USD | Verified tokens |
|---|---:|---:|---:|
| 2026-09-18 | 4 | 19.539047 | 6,867,995 |
| 2026-09-19 | 22 | 48.417698 | 48,751,824 |
| **Sum** | 26 | **67.956745** | **55,619,819** |

## 4. Reconciliation (provider ↔ database ↔ API)
- Provider monthly total (raw strings) **67.95674245**; provider daily total **67.95674245** (identical) → daily rows reconcile to the monthly aggregate exactly (19.539047 + 48.417698 = 67.956745 at persisted precision).
- Persisted (NUMERIC(12,6)) **67.956745**; rounding difference **−0.00000255** (26-row cumulative 6-dp rounding), recorded per phase. API `billing_summary`: `observed_billed_spend_usd=67.956745`, `reconciliation_status=reconciled`, difference −0.00000255 within the 26 × 0.0000005 tolerance, `reconciliation_completeness=100% of rows` (raw amounts now stored in `raw_unblended_cost`, usage in `raw_usage_quantity`).
- September baseline unchanged by new evidence: 26 rows, 7 model services, 55,619,819 tokens, $67.956745. Newly added rows are the 26 daily rows (a finer-grain view of the same spend); the monthly aggregate is authoritative whenever its whole month is in range, so nothing is double-counted. Total recovered AI expenditure: **$67.956745 / 55,619,819 tokens**.

## 5. CloudWatch datapoints (2026-09-01 → 2026-12-03, 3600 s period)
| Region | Namespace | State | Datapoints | Evidence |
|---|---|---|---:|---|
| us-east-1 | AWS/Bedrock | **available** | 46 | Invocations 624 · InputTokenCount **90,070** · OutputTokenCount **520,694** · CacheRead 46,762,091 · CacheWrite 1,456,508 |
| us-east-1 | AWS/BedrockMantle | no datapoints | 0 | not proof of zero use |
| eu-north-1 | AWS/Bedrock | no datapoints | 0 | not proof of zero use |
| eu-north-1 | AWS/BedrockMantle | no datapoints | 0 | not proof of zero use |

Corroboration: CloudWatch input (90,070) and output (520,694) tokens equal the **billed** uncached-input and output token totals exactly. Cache-read/write in CloudWatch (46.76M / 1.46M) are below the billed totals (52.93M / 2.07M); the shortfall is consistent with usage billed under Marketplace services (e.g. OpenAI GPT-6 Astra) that `AWS/Bedrock` may not publish — **an inference, not verified**. Billed tokens and operational metrics are stored and displayed separately.

**Persistence:** 46 datapoints + 4 query windows stored (`aws_ai_metric_datapoints`, `aws_ai_metric_queries`); date-range switches and restarts read PostgreSQL and issue no CloudWatch request. **Operational acceptance is NOT claimed:** metrics prove past Bedrock activity in us-east-1 but no controlled inference, invocation-log delivery or workload identity has been verified (blocker retained).

## 6. Not retrieved / limits
Cost anomaly detection runs on the 3 comparable complete months (Sep 67.956745, Oct 0, Nov 0; months before the first AI spend are excluded); no anomaly flagged; December is excluded as incomplete. Per-model CloudWatch dimension series (ModelId) were not queried (values need discovery). CUR/CUR 2.0 was neither read nor created.
