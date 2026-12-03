# Groq Token Optimization Architecture (T1.3D)

**Status:** IMPLEMENTED + TESTED (mock transport). **NOT LIVE VERIFIED** — no Groq request has ever been made by this feature.

## Pipeline
```
persisted Cost Explorer rows
  -> deterministic analysis (billing_coverage, token_pricing_savings)   # all money math, Decimal
  -> sanitized evidence payload (EvidenceContext)                        # aggregates only, sha256 fingerprint
  -> SharedGroqClient.complete (strict json_schema, primary -> 1 fallback model)
  -> Pydantic schema validation (GroqNarrativeSet, extra=forbid)
  -> evidence validation (validate_narrative)                            # reject unsupported claims
  -> persisted AwsAiRecommendationSetModel (aws_ai_recommendation_sets)
  -> GET /aws/ai/recommendations -> UI (no Groq call on read)
```

## Trust boundaries
- **Groq owns narrative only.** `GroqNarrativeItem` has no financial fields (tested: schema contains no savings/baseline/projected/usd fields; extra fields rejected). `baseline_cost_usd`, `projected_cost_usd`, `estimated_savings_usd`, `estimated_savings_percent` are copied by the backend from the referenced deterministic scenario (`scenario_ref`). Unknown scenario → item rejected; no scenario → financial fields stay `null`.
- **Claim validation.** Reject items with unknown evidence ids, unknown affected-model names, or any `$` amount in prose not equal (at its written precision) to a figure in the evidence payload. Rejections are counted and stored (`rejected_recommendation_count`, `rejection_reasons`).
- **Hypotheses.** Aggregate billing cannot prove long prompts, duplicates, cache invalidation or poor cache use; such items are `is_hypothesis=true`; prompt forbids recommending cache removal merely because cache spend is high.
- **Sent to Groq:** period dates, totals, per-model/category/region cost + share + verified tokens + effective $/M, attribution and pricing coverage %, scenario figures/assumptions, evidence limits. Model names are sanitized (`[A-Za-z0-9 .()/_-]`, ≤ 80 chars) and wrapped in `<untrusted_aws_evidence>`. **Never sent:** account/connection/owner/tenant ids, credentials/tokens (also regex-redacted), raw prompts/responses/invocation logs. Verified by inspecting the outbound request body in tests.
- **No tools / no actions.** The request exposes no function calling; output can only become stored text.

## Configuration (backend-only; shared with Databricks where noted)
| Variable | Used by | Notes |
|---|---|---|
| `GROQ_API_KEY` | shared | `SecretStr`; never logged/returned; redacted from prompts and errors |
| `GROQ_MODEL` | shared | must be in allowlist `openai/gpt-oss-120b`, `openai/gpt-oss-20b` |
| `GROQ_BASE_URL`, `GROQ_REASONING_EFFORT` | shared | HTTPS + TLS verify enforced |
| `GROQ_ENABLED` | **AWS/multi-cloud only** (new, default false) | independent of Databricks |
| `GROQ_FALLBACK_MODEL` | AWS (new) | one attempt after rate-limit/5xx/timeout/schema failure |
| `GROQ_TIMEOUT_SECONDS`, `GROQ_MAX_COMPLETION_TOKENS` | AWS (new) | bounds each call |
| `GROQ_MAX_GENERATIONS_PER_HOUR` | AWS (new, default 3) | per owner+connection; counted from persisted sets |
| `DATABRICKS_LLM_*` | Databricks only | untouched; `GroqOptimizationProvider` unchanged |

`SharedGroqClient` imports the Databricks provider's redaction, strict-schema transform, TLS context, allowlist and typed errors rather than duplicating them. `llm_provider` (global) is unchanged.

## Guardrails on generation (`POST /aws/ai/recommendations/generate`)
`approved=true` required (403 otherwise; the UI also needs an explicit authorization checkbox) → connection ownership check → cache lookup (owner, connection, period, evidence fingerprint, source, prompt version) returns the stored set **without** a call unless `force` → hourly limit (429) → concurrency semaphore (2) → one primary attempt + ≤1 retry, then ≤1 fallback model. Failures return 502/503 with a sanitized message; deterministic recommendations remain available. No automatic generation on page load, date change or GET.

## Persistence & staleness
Stores owner, connection, evidence period, `evidence_fingerprint`, generation source, provider, model, `prompt_version`, `schema_version`, recommendations, rejections, assumptions, calculation provenance, Groq usage (tokens, latency, fallback used), `created_at`. Staleness is derived on read: stored fingerprint ≠ current evidence fingerprint → `stale` (tested by adding a billing row). Groq token usage is stored separately and is never mixed into AWS Bedrock spend.

## Model verification
Groq documentation lists both `openai/gpt-oss-120b` and `openai/gpt-oss-20b` as supporting strict structured outputs (https://console.groq.com/docs/structured-outputs); that page is not fully consistent about `strict` for these models and was **not** live-verified. Confirm on the first approved call; a schema mismatch fails closed (validation error → fallback model → 502).

## Live acceptance (executed 2026-12-04) — ONE generation, no retry, no fallback
- **Authorization:** explicit user approval; request `approved=true`, `single_attempt=true` via `POST /api/v1/aws/ai/recommendations/generate` (FinOpsAdmin role enforced server-side).
- **Availability (live):** Groq `GET /models` (key only, no data) listed `openai/gpt-oss-120b` and `openai/gpt-oss-20b` as `active`, context 131,072.
- **Pre-flight:** evidence payload 5,295 chars ≈ 2,112 estimated input tokens (cap 8,192); payload scanned clean of account id, connection id, owner/tenant ids, key patterns. Evidence period: 2026-09-01 → 2026-10-01 (aggregates only).
- **Result:** HTTP 200 · model `openai/gpt-oss-120b` (no fallback) · provider-reported **input 2,426 / output 2,519 / total 4,945 tokens** · latency 3,750 ms · estimated cost **$0.00259** (conservative published rates $0.33 in / $0.71 out per 1M; Groq docs also show an older $0.15/$0.60 pair, so the true cost is ≤ this estimate) · schema valid · **4 recommendations accepted, 0 rejected** (financial-evidence validation passed).
- **Recommendations:** output-token limits (savings 2.46671835 on 16.444789), uncached-input reduction (0.07431765 on 0.495451), cache-read economics (4.87637130 on 32.509142), cache-write overhead (2.77610445 on 18.507363). Every value was **copied from the deterministic engine** via `scenario_ref`; all are flagged `is_hypothesis`, not realized savings.
- **Persistence/cache:** stored in `aws_ai_recommendation_sets` (1 set); repeated GETs return it (`stale=false`, 2 generations left this hour) with **no further Groq call**. A second POST was deliberately not issued to honour the one-attempt limit; cache-hit-without-call behaviour is covered by mock tests.
- **Usage accounting:** Groq tokens/cost are stored in `usage_json` and shown as "Groq tokens" in the UI, never mixed with AWS Bedrock spend.
