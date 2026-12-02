# Groq Live Inference Approval Plan

> **Date:** 1 December 2026  
> **Status:** **PENDING HUMAN APPROVAL** (Live Groq inference disabled by default: `DATABRICKS_LLM_ENABLED=false`, `DATABRICKS_SOURCE_AI_ENABLED=false`)

---

## 1. Purpose

Define bounded scope, cost/token controls, and security guardrails before enabling live Groq LLM inference on Databricks optimization evidence.

---

## 2. Proposed Bounded Live Validation Scope

- **Workspace:** `databricks-finops-dev` (`2250283018608626`, AWS Databricks FinOps)
- **Analysis Mode:** **Mode A (`metadata_only`)** only; **Mode B (`source_assisted`) remains disabled** (`DATABRICKS_SOURCE_AI_ENABLED=false`).
- **Model:** `openai/gpt-oss-120b` (fallback option: `openai/gpt-oss-20b`), `GROQ_REASONING_EFFORT=medium`.
- **Hard Bounds:**
  - `DATABRICKS_LLM_MAX_TOKENS=2048`
  - `DATABRICKS_LLM_TIMEOUT_SECONDS=30`
  - `DATABRICKS_LLM_MAX_RETRIES=2`
  - Single bounded invocation per workspace evidence snapshot; subsequent identical requests hit PostgreSQL cache (`databricks_optimization_recommendations.cache_key`).
- **Required Runtime Prerequisites:**
  1. Set `GROQ_API_KEY` in backend `.env` (never committed to Git, never exposed to frontend).
  2. Set `DATABRICKS_LLM_ENABLED=true`.
## 3. Bounded Synthetic Live Inference Test (Ready for Approval)

- **Backend `.env` Verified:** `C:\Users\pratik.bingewar\OneDrive - bizmetric.com\Desktop\Workspace\cloud-recommender-poc\backend\.env` (Git-ignored via `.gitignore:16:.env\tbackend/.env`).
- **Pre-Flight Readiness:** `GROQ_API_KEY` present (`56` chars, `SecretStr`), `DATABRICKS_LLM_PROVIDER=groq`, `GROQ_MODEL=openai/gpt-oss-120b`, `GROQ_BASE_URL=https://api.groq.com/openai/v1`, `GROQ_REASONING_EFFORT=medium`, `DATABRICKS_LLM_ENABLED=false`, `DATABRICKS_SOURCE_AI_ENABLED=false`.
- **Synthetic Payload:** 1 synthetic job (`synth-job-001`, fixed-size classic cluster, 0 proprietary source lines, `billing_available=false`) sent in **Mode A (`metadata_only`)** via `GroqOptimizationProvider.enrich_recommendations(...)`.
- **Measured Metrics on Approval:** Structured JSON schema compliance (`GroqStructuredEnrichmentPayload`), `prompt_tokens`, `completion_tokens`, `total_tokens`, `latency_ms`, PostgreSQL persistence (`databricks_ai_invocation_records`), and UI recommendation rendering.
- **To Approve & Execute:** Set `DATABRICKS_LLM_ENABLED=true` (keeping `DATABRICKS_SOURCE_AI_ENABLED=false`) and authorize running the single synthetic live Groq test.

