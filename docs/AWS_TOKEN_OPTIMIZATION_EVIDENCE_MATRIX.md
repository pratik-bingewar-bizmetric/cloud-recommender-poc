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
