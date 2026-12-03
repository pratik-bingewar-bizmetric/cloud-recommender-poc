# Phase T1.2A — AWS End-to-End Acceptance and Phase Freeze Report

**Date:** 2026-12-04  
**Account:** `435305479688` (Connection `061000b0-3641-4fb7-a3e7-5b26cb9fcdae`, Profile `finops-dev`)  
**Period Audited:** `2026-09-01` (inclusive) to `2026-10-01` (exclusive)

---

## 1. Authorized Cost Explorer Execution & Cost

- **API Calls Executed:** `2` Cost Explorer requests (`ce:GetDimensionValues` `$0.00` + `ce:GetCostAndUsage` `pages_retrieved=1`, `is_partial=false`, `$0.01`) — total **$0.01 USD** (within approved `$0.02` / `2` request / `1` retry-attempt budget).
- **Discovered AI Services (7/7):**
  `Claude Haiku 4.5 (Amazon Bedrock Edition)`, `Claude Opus 5 (Amazon Bedrock Edition)`, `Claude Sonnet 4 (Amazon Bedrock Edition)`, `Claude Sonnet 4.5 (Amazon Bedrock Edition)`, `Claude Sonnet 4.6 (Amazon Bedrock Edition)`, `Claude Sonnet 5 (Amazon Bedrock Edition)`, `OpenAI GPT-6 Astra (Amazon Bedrock Edition)`.

## 2. Historical Billing Reconciliation

- **Raw Cost Explorer Sum:** `$67.95674245` (`26` rows, `0` skipped placeholders, `Estimated=false`)
- **Persisted PostgreSQL Sum (`NUMERIC(18,6)`):** `$67.956745` (`$0.00000255` cumulative 6-decimal rounding delta across 26 rows)
- **Normalized Token Total:** **`55,619,819`** tokens (`Unit="1M tokens"`, `0` unverified-unit rows)

| Model Service | Persisted Spend (USD) | Pricing Coverage |
| :--- | :---: | :--- |
| `Claude Opus 5` | `48.416254` | Unpriced in static catalog (`0/7` billed models) |
| `OpenAI GPT-6 Astra` | `19.539047` | Unpriced in static catalog |
| `Claude Sonnet 4.5` | `0.000808` | Unpriced in static catalog |
| `Claude Haiku 4.5` | `0.000215` | Unpriced in static catalog |
| `Claude Sonnet 4.6` | `0.000164` | Unpriced in static catalog |
| `Claude Sonnet 4` | `0.000156` | Unpriced in static catalog |
| `Claude Sonnet 5` | `0.000101` | Unpriced in static catalog |

- **By Token Category:** `cache_read = $32.509142`, `cache_write = $18.507363`, `output = $16.444789`, `uncached_input = $0.495451`.
- **By Streaming Mode:** `Unspecified = $67.956745` (Cost Explorer `GroupBy=[SERVICE, USAGE_TYPE]` does not include `OPERATION`).

## 3. Persistence & Backend Restart Verification

- **Alembic Head:** `2026_12_04_0017 (head)` (`aws_ai_billing_snapshots` + `aws_bedrock_invocation_records`).
- **Pre-Restart & Post-Restart Read (`refresh=false`):** Identical output (`data_source="persisted_cache"`, `observed_billed_spend_usd="67.956745"`, `total_billed_tokens=55619819`, `items_count=26`, `recs_count=3`) with zero additional AWS API calls.

## 4. Controlled Inference Verification (Blocked — Separate Workload Identity Unavailable)

- **Profile & Identity Check (`aws configure list-profiles`):** Only `finops-dev` (read-only FinOps monitoring identity) is configured on the host; no separate authorized workload identity/profile exists.
- **Inference Profile Check (`eu-north-1`):** `eu.amazon.nova-micro-v1:0` verified `ACTIVE` (`SYSTEM_DEFINED`).
- **Execution Decision:** **STOPPED without execution** per least-privilege rule (never reuse `finops-dev` or create new credentials/permissions).
- **CloudWatch & Invocation Log Status:** Direct inference response = `NOT_EXECUTED`; CloudWatch `AWS/Bedrock` metrics = `no_data_observed` (`0` descriptors); Invocation log delivery (`/aws/bedrock/finops-telemetry` in `eu-north-1`) = `no_data_observed` (`0` genuine invocations).

## 5. Browser UI, Security & Regression

- **Security:** `approved=false` returns `HTTP 403`; `operation_validator.py` blocks `bedrock:InvokeModel`, `bedrock:InvokeModelWithResponseStream`, `bedrock:Converse`, `bedrock:ConverseStream`; `48/48` backend tests, `ruff`, `mypy`, and `19/19` frontend suites + `next build` passed.
- **Browser Acceptance (Playwright `1.65.2` + Permitted System Chrome):** **PASSED** on `http://localhost:3000` (`0` page errors, `0` HTTP 5xx API errors, `0` mobile horizontal overflow). Verified `Bizmetric AWS (435305479688)` selection, `Token Economics` navigation, all 7 date presets, custom `2026-09-01`–`2026-10-01` range (`$67.9567`, `55,619,819` tokens, `Claude Opus 5`, `OpenAI GPT-6 Astra`, `0/7 billed model(s)`, `historical_billing: available`), `Live Operational Telemetry` (`Unavailable` + `eu.amazon.nova-micro-v1:0`), and `Optimization Scenarios` (`3` scenario cards). Note: also fixed `SectionCentralizedMonitoring.tsx` -> `SectionTokenEconomics.tsx` to pass `connectionId={currentConnection?.id}` so `AwsAiTokenFinopsPanel` mounts when `scopeId` is a 12-digit AWS Account ID.

## 6. Separate GO / HOLD Decisions

- **Historical AI Billing Intelligence (Phase T1.1/T1.2):** **GO** (Live Cost Explorer sync, PostgreSQL persistence, restart durability, reconciliation, billing-based optimization scenarios, and Playwright UI acceptance verified).
- **Live Operational Token Telemetry:** **HOLD** (Blocked on separate authorized workload IAM profile for 1-request `eu.amazon.nova-micro-v1:0` `Converse` test).
- **Full AWS Freeze / Azure T2 / GCP T3 Expansion:** **HOLD** until controlled operational telemetry is either verified with a separate workload identity or explicitly waived by the user.

