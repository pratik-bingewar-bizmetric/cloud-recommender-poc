# AWS Token Optimization Evidence Matrix

**Phase:** T1.1  
**Account:** `435305479688`

---

## 1. Evidence-Gated Optimization Rules

| Optimization Lever | Required Telemetry Evidence | Output When Evidence Is Absent | Output When Evidence Is Present |
| :--- | :--- | :--- | :--- |
| **Prompt Caching (`CacheReadInputTokenCount` / `CachedTokens`)** | `input_tokens + cache_read_tokens > 0` via `calculate_cache_hit_ratio()` | `savings=null` (`Insufficient live invocation volume`) | Quantified cache hit ratio & deterministic Decimal savings estimate |
| **Model Right-Sizing (e.g., Nova Micro / Haiku)** | Observed `inputTokens`, `outputTokens`, and `model_id` | `estimated_savings_usd=null`; catalog pricing reference only | Exact per-1K/1M Decimal rate delta on observed volume |
| **Output Token Capping (`maxTokens`)** | Observed `output_tokens` distribution | Guidance only; `estimated_savings_usd=null` | Deterministic output token reduction simulation |
| **Observability & Cost Attribution Hygiene** | Bedrock invocation logging inspection (`/aws/bedrock/finops-telemetry`) | `cost_allocation` baseline recommendation (`savings=null`) | Model-level & application-level attribution tracking |

## 2. Cache Efficiency Formula

`calculate_cache_hit_ratio(input_tokens, cache_read_tokens)` computes:

$$\text{cache\_hit\_ratio} = \frac{\text{cache\_read\_tokens}}{\text{input\_tokens} + \text{cache\_read\_tokens}}$$

Returns `None` when the denominator is `<= 0`. Never approximates cache hit ratio from `cache_read_cost / cache_write_cost`.

## 3. Historical Billing-Based Optimization Scenarios (Phase T1.1A)

When `billing_summary.has_billing_data` is `True` and `invocations` is empty, `build_token_optimizations()` generates scenario-only opportunities (`estimated_savings_usd=None`):
- `t11a-hist-model-concentration`: Top billed model spend concentration & offline quality-gated routing evaluation.
- `t11a-hist-cache-economics`: Aggregate billing-derived cache spend share (explicitly labeled as distinct from request-level cache hit rate).
- `t11a-hist-output-capping`: Explicit scenario assumption (15% output reduction) labeled as hypothetical, never realized savings.

## 4. Phase T1.3 Quantified Scenarios and Evidence Classes (supersedes the `savings=null` wording above for billing-derived scenarios)

Deterministic engine `token_pricing_savings.py` (Decimal, no LLM). Values are **hypothetical scenario outcomes at an explicit assumption, never realized savings**. Real September 2026 persisted data (VERIFIED), 15% assumed reduction:

| Category | Evidence it rests on | Baseline USD | Hypothetical savings USD | What aggregate billing can NOT prove |
|---|---|---:|---:|---|
| Output tokens | billed output cost | 16.444789 | 2.46671835 | whether output is actually verbose |
| Cache read | billed cache-read cost | 32.509142 | 4.87637130 | inefficiency (high cache spend can be healthy discounted reuse) |
| Cache write | billed cache-write cost | 18.507363 | 2.77610445 | TTL misalignment / invalidation |
| Uncached input | billed input cost | 0.495451 | 0.07431765 | prompt length or duplication |
| Model concentration | top model share (Claude Opus 5 = 71.2% of spend) | n/a | not quantified | routing quality/compatibility |
| Model substitution | observed effective $/M for both models | per pair | `unavailable` unless target has every consumed category rate | quality; tokenizer differences |
| Cost anomaly detection | needs >= 3 billing periods | n/a | not available (1 period persisted) | - |
| Pricing coverage gap | official coverage 0/7 models | n/a | n/a | current list prices |

Every Groq-narrated recommendation copies these numbers from the engine; Groq-authored `$` amounts that do not match evidence are rejected. Duplicate requests, long prompts, cache invalidation and batch-vs-online suitability remain **hypotheses requiring request-level telemetry** (not available: no operational evidence).

