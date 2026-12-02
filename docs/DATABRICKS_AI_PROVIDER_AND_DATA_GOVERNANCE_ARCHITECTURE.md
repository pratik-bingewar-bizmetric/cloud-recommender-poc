# Databricks AI Provider & Data Governance Architecture

> **Date:** 1 December 2026  
> **Phase:** D6  
> **Scope:** Provider Isolation, Redaction, Prompt-Injection Defense, Caching & Zero-Execution Controls

---

## 1. Provider Isolation

- **Phase A & Multi-Cloud Architecture:** Continues to use `AzureAIFoundryProvider` (`settings.llm_provider`). Untouched by Phase D6.
- **Phase D6 Databricks Optimization:** Uses `GroqOptimizationProvider` (`settings.databricks_llm_provider`, `settings.groq_*`, `settings.databricks_llm_enabled`).
- **Deterministic Offline Core:** Complexity scoring (`assess_job_complexity`) and deterministic rule evaluation (`generate_deterministic_recommendations`) run 100% locally in Python + PostgreSQL without any LLM dependency.

---

## 2. Two-Mode Analysis & Data Minimization

- **Mode A (`metadata_only`):** Default AI mode when `DATABRICKS_LLM_ENABLED=true`. Sends only scrubbed job/task/compute metadata and deterministic recommendation summaries—never raw notebook source code.
- **Mode B (`source_assisted`):** Disabled by default (`DATABRICKS_SOURCE_AI_ENABLED=false`). Requires explicit `source_hashes` SHA-256 verification and applies `redact_secrets()` to bounded findings snippets. Standalone validation samples (`is_standalone_validation_sample=true`) are strictly excluded.

---

## 3. Persistence, Caching & Zero-Execution Guarantees

- **PostgreSQL Tables (Migration `2026_12_01_0008`):**
  - `databricks_complexity_assessments`
  - `databricks_optimization_recommendations`
  - `databricks_ai_invocation_records`
  - `databricks_optimization_runs`
- **Cache Key:** `SHA-256(tenant_id | connection_id | workspace_id | source_hash | evidence_version | rule_version | prompt_version | model | analysis_mode)`.
- **Zero-Execution Policy:** Every recommendation sets `requires_human_approval = true`; the backend never modifies Databricks jobs, clusters, warehouses, or source files.

