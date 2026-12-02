# Groq LLM Integration & Structured Output Report

> **Date:** 1 December 2026  
> **Phase:** D6 — Groq-Powered Databricks Optimization  
> **Status:** Implemented & Unit/Integration Verified (Mocked Groq Inference; Live Inference Disabled by Default)

---

## 1. Provider Selection & Model Allowlist

- **Selected Provider:** Groq (`DATABRICKS_LLM_PROVIDER=groq`) via OpenAI-compatible HTTPS API (`https://api.groq.com/openai/v1`).
- **Primary Model:** `openai/gpt-oss-120b` (`GROQ_MODEL=openai/gpt-oss-120b`)
- **Optional Lightweight Model:** `openai/gpt-oss-20b`
- **Reasoning Effort:** `medium` (`GROQ_REASONING_EFFORT=medium`, configurable `low | medium | high`)
- **Feature Flags (Safe-by-Default):**
  - `DATABRICKS_LLM_ENABLED=false`
  - `DATABRICKS_SOURCE_AI_ENABLED=false`

---

## 2. Implementation Architecture

- **Adapter:** `backend/src/cloud_recommender/services/databricks/groq_provider.py` (`GroqOptimizationProvider`)
- **Schemas:** `backend/src/cloud_recommender/schemas/databricks_optimization.py` (`GroqStructuredEnrichmentPayload`, `GroqStructuredEnrichmentItem`, `OptimizationRecommendation`)
- **Strict JSON Schema Mode:** `build_strict_enrichment_schema()` enforces `additionalProperties: false` recursively across all object nodes and passes `response_format={"type": "json_schema", "json_schema": {"strict": True, ...}}`.
- **Pydantic Validation:** Responses are parsed with `GroqStructuredEnrichmentPayload.model_validate_json(content)`.
- **Security Controls:**
  - `GROQ_API_KEY` stored as `pydantic.SecretStr` (never serialized or logged).
  - TLS verification (`verify=True`) and `https://` scheme enforced.
  - `redact_secrets()` strips `gsk_`, `dapi`, `sk-`, `AKIA`, bearer tokens, and `key/secret/password/token` assignments before outbound calls and in error logs.
  - Untrusted metadata/source evidence wrapped in `<untrusted_databricks_evidence>` delimiters with explicit anti-injection instructions.
  - Anti-hallucination validator rejects unknown `recommendation_id`, hallucinated `job_id`, or non-null `estimated_monthly_savings_usd` when `billing_coverage != AVAILABLE`.

