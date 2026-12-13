# Existing AI Model & Recommendation Architecture Audit

> **Date:** 1 December 2026  
> **Scope:** Phase A & Multi-Cloud AI Provider Audit prior to Phase D6 Groq Integration  
> **Status:** Complete (Read-Only Codebase Audit)

---

## 1. Existing AI Provider Inventory

1. **Configuration (`backend/src/cloud_recommender/core/config.py`):**
   - `llm_provider`: `Literal["mock", "azure_openai", "openai", "gemini", "anthropic"]` (default: `"mock"`).
   - `llm_temperature` (default `0.1`), `llm_max_tokens` (default `4096`), `llm_request_timeout_seconds` (default `45`).
   - `azure_ai_foundry_endpoint`, `azure_ai_foundry_api_key`, `azure_ai_foundry_deployment_name`, `azure_ai_foundry_api_version`, `azure_ai_foundry_auth_type` (`api_key` | `bearer_token`).
2. **Azure AI Foundry Provider (`backend/src/cloud_recommender/services/ai/foundry_provider.py`):**
   - Implements `AzureAIFoundryProvider` using `httpx.AsyncClient` against OpenAI-compatible `/chat/completions` endpoints (`response_format={"type": "json_object"}`).
   - Uses structured exception hierarchy in `services/ai/exceptions.py`: `AzureAIFoundryNotConfiguredError`, `AzureAIFoundryAuthError`, `AzureAIFoundryRateLimitError`, `AzureAIFoundryTimeoutError`, `AzureAIFoundryResponseError`.
   - Scrubs API keys from error outputs via `_scrub_sensitive()`.
   - Strictly adheres to single-provider isolation for Phase A (never silently falls back to mock in live runtime).
3. **Existing FinOps Deterministic Analytics (`services/databricks/finops_analytics_service.py`, `services/inventory/waste_debt_engine.py`):**
   - Deterministic rule-based recommendations and waste/debt scoring with zero external LLM dependency.

---

## 2. Architectural Findings & Phase D6 Design Decisions

- **Preserve Phase A Isolation:** `AzureAIFoundryProvider` and `settings.llm_provider` remain untouched for Phase A and multi-cloud architecture generation.
- **Dedicated Databricks AI Configuration:** Phase D6 introduces independent `databricks_llm_*` and `groq_*` settings (`DATABRICKS_LLM_PROVIDER=groq`, `GROQ_MODEL=openai/gpt-oss-120b`, `GROQ_BASE_URL=https://api.groq.com/openai/v1`, `GROQ_REASONING_EFFORT=medium`, `DATABRICKS_LLM_ENABLED=false`, `DATABRICKS_SOURCE_AI_ENABLED=false`) so Databricks optimization can be enabled or disabled independently of Phase A.
- **Deterministic First, Approval-Gated AI Second:**
  - Deterministic recommendation engine and job complexity scoring run completely offline with zero LLM calls.
  - Groq enrichment uses strict JSON Schema structured outputs (`strict: true`, `additionalProperties: false`), `SecretStr` key handling, prompt-injection sanitization, secret redaction, and backend evidence validation so hallucinated job IDs or fabricated savings percentages are rejected.
- **Token Economics & Caching:**
  - Metadata-only mode (Mode A) is default when AI is enabled; source-assisted mode (Mode B) is disabled by default (`DATABRICKS_SOURCE_AI_ENABLED=false`) and requires source hash verification + redacted bounded snippets.
  - Responses are cached in PostgreSQL keyed by `(tenant_id, connection_id, workspace_id, source_hash, evidence_version, rule_version, prompt_version, model, analysis_mode)` to prevent redundant token spend.

