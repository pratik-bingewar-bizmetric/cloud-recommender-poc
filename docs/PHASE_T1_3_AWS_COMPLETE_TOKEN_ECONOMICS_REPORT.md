# Phase T1.3 — AWS Complete Token Economics (Consolidated Report)

**Date:** 2026-12-04 · **Branch:** `feature/unified-multicloud-platform` · **Status:** implementation complete for all non-chargeable work; live telemetry and live Groq **not verified** (blocked on approval / workload identity).

Evidence classes: **VERIFIED** = executed here against real persisted data or the real browser; **TESTED** = automated tests only (mocked transport / fixtures); **NOT LIVE** = implemented, never run against AWS or Groq; **BLOCKED**; **DEFERRED**.

## 1. Root causes fixed

| # | Defect | Root cause | Fix | Class |
|---|---|---|---|---|
| 1 | Default Last 7d showed no spend, `approval_required` | Window filter returned empty summary; no discovery of persisted periods; state conflated "no sync ever" with "none in range" | `billing_coverage.py` + `_load_billing_view`: default `auto` = latest complete persisted period; explicit coverage object; distinct data states | VERIFIED (real data + browser) |
| 2 | Monthly spend leaking into smaller ranges (latent) | Overlap (`end > start`) filter counted whole-month aggregates | A snapshot counts only if wholly inside the interval; partial overlaps excluded and reported; no proration | TESTED + VERIFIED |
| 3 | Daily + monthly double counting / constraint collision | `uq_aws_ai_bill_snap` keyed on `billing_period_start` only | Migration `0018` adds `billing_period_end` to identity; mixed-grain de-dup (prefer finer grain only if it fully covers the month) | TESTED (DB) |
| 4 | Hardcoded `reconciliation_difference_usd=0`, `attribution_confidence="high"`, UI "100%" | Constants | Reconciliation from raw provider amounts (new `raw_unblended_cost`), else `unavailable`; confidence = weakest measured share (model/region/token-category/unit) | VERIFIED |
| 5 | CloudWatch failures read as zero | `_list_cw_metrics_count` swallowed exceptions → 0 | Removed. `bedrock_metrics.discover_metrics` returns typed states + sanitized evidence | TESTED |
| 6 | Persisted path claimed logging "not configured" | `catalog=[]` | Persisted read reports `not_queried` with `source_state_details` (origin + timestamp); no negative provider claim | TESTED + VERIFIED |
| 7 | Invocation totals not date-scoped | No interval filter | Owner + connection + account + region + `[start,end)` timezone-aware filter | TESTED |
| 8 | Azure guidance, duplicate dashboards, empty portfolio, false zeros in AWS UI | Generic dashboard rendered for AWS alongside AWS panel | `SectionTokenEconomics` is a provider router; AWS renders one panel; zeros → "Unavailable"; time-range/granularity and the architecture "Pricing: not evaluated" pill hidden for AWS | VERIFIED (browser) |

## 2. Files changed (T1.3)
Backend new: `services/aws/{billing_coverage,token_pricing_savings,bedrock_metrics,token_recommendations}.py`, `services/ai/groq_shared.py`, `schemas/aws_ai_recommendations.py`, migrations `2026_12_05_0018/0019`. Backend modified: `token_finops_service.py`, `schemas/ai_token_finops.py`, `api/routes/aws.py`, `db/models.py`, `core/config.py`. Tests new: `test_phase_t1_3{a,b,c,d,e}_*.py`; two existing T1 tests updated (see §10). Frontend: `AwsAiTokenFinopsPanel.tsx` (rewritten), `SectionTokenEconomics.tsx` (router), `SectionCentralizedMonitoring.tsx`, `TopNav.tsx`, `types/awsTokenFinops.ts`, `lib/api.ts`, `test/aws-token-economics-provider.test.ts`, `e2e/aws-token-economics.acceptance.mjs`. `.gitignore`: `frontend/.next_verify/`.

## 3. Actual historical coverage (VERIFIED, real PostgreSQL rows)
1 persisted period (2026-09-01 → 2026-10-01, MONTHLY), 26 rows, 7 services, `$67.956745`, 55,619,819 verified tokens, not estimated. All 26 rows predate raw-amount capture, so reconciliation is **unavailable** (honestly not zero). See `AWS_HISTORICAL_DATA_COVERAGE_REPORT.md`.

## 4. Remaining historical retrieval — approval plan (nothing executed)
Two Cost Explorer plans via the existing approved endpoint; combined **10 requests, ≤ $0.10, 0 retries**. Exact parameters in `AWS_HISTORICAL_DATA_COVERAGE_REPORT.md`. CloudWatch datapoints: 12 max requests, ≤ $0.00054.

## 5. Pricing coverage (VERIFIED)
Official catalog: **0 / 7 models (0.0% of cost)**. Historical effective rate: **100.0% of cost** (7/7 models), observed cost ÷ verified billed tokens × 1e6, Decimal, per model/token-category/region/interval. Effective ≠ list price; both shown separately. Caveat: models with very few billed tokens (e.g. 32–171) have rates derived from integer-rounded token counts and are low-precision.

## 6. Quantified scenarios (VERIFIED, real September data; hypothetical, not realized)
| Scenario (15%) | Baseline USD | Savings USD |
|---|---:|---:|
| Output-token reduction | 16.444789 | **2.46671835** |
| Cache-read reduction | 32.509142 | 4.87637130 |
| Cache-write reduction | 18.507363 | 2.77610445 |
| Uncached-input reduction | 0.495451 | 0.07431765 |

Cache scenarios are labelled hypotheses; high cache spend is not treated as inefficiency. Model substitution is implemented and returns `unavailable` unless the target has observed effective rates for every consumed token category.

## 7. Groq status — IMPLEMENTED/TESTED, **NOT LIVE VERIFIED**
Shared client + grounded pipeline + persistence + UI. Mock-transport tests only; no Groq request has been made. See `GROQ_TOKEN_OPTIMIZATION_ARCHITECTURE.md`. Backend `.env` already defines all eight `GROQ_*` names (key configured, `GROQ_ENABLED` on) — values not inspected or printed.

## 8. Required from you for live Groq
Explicit approval of a bounded usage plan: ≤ 3 generations/hour/connection (configurable), ≤ `GROQ_MAX_COMPLETION_TOKENS` (4096 configured) per call, sanitized aggregates only (≈ 2–3 KB). Then tick the in-UI authorization and click Generate (the API also requires `approved=true`). Model availability on your Groq org should be confirmed on first use (docs list both gpt-oss models with strict structured outputs; not live-checked).

## 9. Security verification
- Zero-execution/read-only preserved: `operation_validator` still wired in `sigv4.py`; `GetMetricData` allowed, `PutMetricData` rejected (TESTED).
- Chargeable endpoints (`/ai/billing/sync`, `/ai/metrics/retrieve`, `/ai/recommendations/generate`) return 403 without `approved=true`; ownership is verified from the authenticated owner key before any work (VERIFIED for generate=403).
- Tenant/connection isolation: owner+connection scoping on billing, invocations, recommendation sets (TESTED, real DB).
- Dev identity: only with `DEV_AUTH_ENABLED` **and** `APP_ENV` development/testing **and** not hosted; config refuses otherwise (`InsecureConfigurationError`, TESTED). Dev owner key is `dev:local-development`, not collidable with `<tenant GUID>:<oid>`. `tenant_id="default"` is a label only; all queries filter on `owner_key` + `connection_id`.
- Groq payload excludes account id, connection id, owner, credentials, prompts/responses, logs (TESTED by inspecting the outbound body). Provider-derived names are sanitized and wrapped as untrusted data; model output has no financial fields and cannot trigger operations.
- Browser run issued **zero** sync / metric-retrieval / Groq requests (VERIFIED).

## 10. Regression results (independently run here)
- Targeted: 55 T1/D6/Groq backend tests pass; T1.3 new: 9+1 (3a), 5 (3b), 6 (3c), 6 (3d), 2 (3e).
- Two existing assertions updated deliberately: reconciliation difference is `None`/`unavailable` (was a fabricated `0`), and out-of-range `previous_month` now reports `no_data_observed` (was `approval_required`); one legacy call used `custom` without dates (now rejected, 422).
- Full backend suite (`pytest backend/tests`): **1047 passed, 119 failed, 49 errors, 9 skipped** in this environment. **~all failures are environmental**: local `.env` sets `ALLOW_DEMO_FIXTURES`, which the production-config guard rejects. With `ALLOW_DEMO_FIXTURES=false` on those 14 files: 310 passed, **15 failed** — stale message-wording assertions in Databricks auth / ingestion tests (modules not touched by T1.3). Not fixed (out of scope); not baselined against the pre-T1.3 commit.
- Repo-wide `ruff check` has pre-existing violations outside T1.3 files; all T1.3 files pass ruff, ruff-format and mypy.
- Frontend: `tsc --noEmit` clean, `next lint` clean, **20/20** test suites, `next build` passes.
- Migrations: `0019` upgrade → downgrade → upgrade verified; baseline rows unchanged after each step (26 / `67.956745`). `0018` downgrade was not exercised (it recreates the narrower constraint and would fail if daily+monthly rows share a start date).

## 11. Browser acceptance (VERIFIED, system Chrome, 25/25)
Reproduce: `E2E_BASE_URL=http://localhost:3000 npm --prefix frontend run test:e2e:aws` (backend must run the T1.3 code). Artifacts in `frontend/e2e/artifacts/`: `t13_historical_default_desktop.png`, `t13_historical_range_switch_7d_desktop.png`, `t13_effective_pricing_desktop.png`, `t13_operational_states_desktop.png`, `t13_scenarios_quantified_desktop.png`, `t13_groq_recommendation_ui_desktop.png`, `t13_historical_default_mobile.png`, `t13_acceptance_results.json`. Run against an isolated backend (:8100) and frontend (:3100) started from the working tree because the instance on :8000 predates these changes — **restart your :8000 backend to pick up T1.3**.

## 12. Remaining blockers / deferred
- **BLOCKED:** operational telemetry live acceptance (needs separate workload identity); Stockholm log delivery unverified; us-east-1 logging `ValidationException` root cause unconfirmed. No IAM or logging changes made.
- **NOT LIVE:** `GetMetricData` retrieval, Groq generation, Cost Explorer recovery syncs (all need approval).
- **DEFERRED:** persisting CloudWatch datapoints and live source-state snapshots (persisted reads currently report `not_queried`, not a stored prior observation); official Bedrock pricing source; per-model CloudWatch dimension discovery; cost-anomaly detection (needs ≥3 periods); mixed-grain behaviour for sub-month requests uses daily rows only when present.
- Freeze assessment: **AWS historical financial intelligence — conditional GO** (real data, correct windows, honest states). **Operational telemetry — HOLD.** Azure T2 / GCP T3 not started.

## 13. T1.3A closure (2026-12-04) — supersedes §§7, 10, 11 and the NOT LIVE / DEFERRED items of §12
- **Live recovery (VERIFIED):** Cost Explorer 6/10 requests, about $0.06, 0 retries. CloudWatch 8/12 requests (36 metric queries), about $0.00036, 0 retries. Details: `AWS_HISTORICAL_DATA_COVERAGE_REPORT.md`.
- **Recovered evidence:** $67.956745 / 55,619,819 verified tokens, all in 2026-09 (daily rows 09-18 and 09-19 reconcile to the monthly aggregate; rounding -0.00000255). Reconciliation status `reconciled`. 46 CloudWatch datapoints persisted (us-east-1 `AWS/Bedrock`; 624 invocations; input 90,070 and output 520,694 equal billed values; cache-read 46,762,091 and cache-write 1,456,508 are below billed totals, cause unverified).
- **Groq (LIVE VERIFIED, 1 call):** `openai/gpt-oss-120b`, 2,426 in / 2,519 out tokens, about $0.0026 (conservative rate; Groq docs show two price pairs), 4 recommendations accepted / 0 rejected, persisted and served from storage without another call. See `GROQ_TOKEN_OPTIMIZATION_ARCHITECTURE.md`.
- **Migrations:** head `0022` (raw usage quantity, query-coverage ledger, CloudWatch persistence); all additive.
- **Browser acceptance:** 35/35 on system Chrome against ports 3000/8000 with real persisted data; no 4xx/5xx page errors, no chargeable or external call issued by the page.
- **Full backend regression (isolated DB, `ALLOW_DEMO_FIXTURES=false` on test processes only):** 1194 passed, 32 failed, 9 skipped. All 32 also fail at the pre-T1.3 baseline `da54ca9` (worktree run on a separate DB); 0 T1.3 regressions.

| Failures | Count | Class | Evidence |
|---|---:|---|---|
| Azure/GCP/monitoring/AWS-U4/waste demo-fixture tests (`test_phase_u4_aws_monitoring_integration`, `test_monitoring_*`, `test_gcp_inventory_*`, `test_waste_*`, `test_azure_inventory`) | 17 | Environment (my `ALLOW_DEMO_FIXTURES=false` override disables the fixtures these tests need) | all pass under `APP_ENV=testing ALLOW_DEMO_FIXTURES=true`, except 2 that belong to the next row |
| `test_route_authorization_policy` (6), `test_security_hardening` (2) | 8 | Stale expectation | frozen route lists reference removed endpoints, e.g. `auth.connect` |
| `test_databricks_workspace::oauth_sp_strategy` | 1 | Pre-existing source defect (not T1.3) | `services/databricks/auth.py:561` reads `settings.databricks_aws_cli_profile`, which `Settings` does not define (AttributeError); carried into U6.5 Databricks investigation |
| `test_databricks_phase2_1d_auth` production fallback | 1 | Pre-existing | same result at baseline; cause not investigated |
| `test_phase_d4_source_intelligence` redaction | 1 | Stale expectation | expects `[REDACTED_DATABRICKS_TOKEN]` marker, code emits `[REDACTED_CREDS]` |
| `test_ingestion_enforcement` (3), `test_milestone_3h_ingestion` (1) | 4 | Pre-existing | same result at baseline (ingestion status `failed`/`skipped`, not T1.3 code); the AWS ingestor and 3h tests fail even with fixtures on |
Regression acceptance is therefore **not claimed as fully green**: 32 unresolved pre-existing failures remain, none introduced by T1.3.
- **Still BLOCKED:** operational telemetry live acceptance (workload identity, log delivery); eu-north-1 CloudWatch rate unconfirmed.
- Freeze assessment unchanged: AWS historical financial intelligence — conditional GO (now closed except the pre-existing failures above); operational telemetry — HOLD.
