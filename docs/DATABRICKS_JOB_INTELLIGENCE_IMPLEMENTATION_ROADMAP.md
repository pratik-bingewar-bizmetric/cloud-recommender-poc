# Databricks Job Intelligence Implementation Roadmap (Authoritative D0–D8 Architecture)

> **Document Status:** Authoritative Master Architecture & Implementation Roadmap  
> **Repository:** `cloud-recommender-poc`  
> **Branch:** `feature/unified-multicloud-platform`  
> **Target Cloud Platforms:** AWS Databricks (`2250283018608626`) and Azure Databricks Workspaces  
> **Target MVP Delivery Date:** 4 December 2026 (Initial Job Optimization Recommendations)

---

## 1. Architectural Mission & Phase Numbering (D0–D8)

The Databricks Job Intelligence platform is designed to provide comprehensive multi-cloud observability, source code analysis, execution telemetry, cost attribution, and AI-driven optimization without ever mutating cloud infrastructure or executing unapproved workloads.

```mermaid
flowchart LR
    D0["D0: CLI Auth"] --> D1["D1: Feasibility"]
    D1 --> D2["D2: Backend Auth"]
    D2 --> D3["D3: Job & Task Run Telemetry"]
    D3 --> D4["D4: Source Code Intelligence"]
    D4 --> D5["D5: Compute & Cost Intelligence"]
    D5 --> D6["D6: AI Optimization & Complexity"]
    D6 --> D7["D7: Financial Benefits & Roadmap"]
    D7 --> D8["D8: Unified UI & Acceptance"]
```

---

## 2. Authoritative Phase Breakdown

### Phase D0: CLI Authentication (COMPLETED)
- Verified direct Databricks CLI operations on local developer workstations.
- Tested OAuth User-to-Machine (U2M) login with profile `aws-databricks-finops`.
- Verified CLI v1.28.0 binary at `~/tools/databricks/databricks.exe`.

### Phase D1: Technical Feasibility & Root Cause Investigation (COMPLETED)
- Verified API connectivity for Job and Task Discovery, Dependency DAG mapping, and run history.
- Tested notebook export via `/api/2.0/workspace/export` (`/Shared/Petro_Framework_dbx/nb_load_silver`, 22,119 bytes).
- Diagnosed Azure SP ambient environment collision causing `invalid_client` on AWS Databricks.
- Documented user notebook access limitations and defensive non-fatal error handling.

### Phase D2: Permanent Backend Authentication & Environment Isolation (COMPLETED)
- Deterministic CLI discovery (`find_databricks_cli_executable`) prioritizing configured paths, PATH, and approved installation directories (`tools/databricks`), excluding arbitrary Downloads folders.
- Strict workspace-specific credential separation: AWS Databricks workspace dynamically resolves profile (`aws-databricks-finops`) and uses `auth_type="databricks-cli"`.
- Production precedence: When `APP_ENV=production` or `auth_type="oauth-m2m"`, Service Principal authentication is strictly enforced across all clouds, failing closed without interactive fallback.
- Enforced parsed HTTPS hostnames and trusted domain validation (`*.azuredatabricks.net`, `*.cloud.databricks.com`, `*.gcp.databricks.com`).
- Discovered 171 resources and 9 live jobs on workspace `2250283018608626`.

### Phase D3: Job, Task and Execution Intelligence (COMPLETED — Conditionally Accepted)
- **Scope:**
  - Automated job inventory ingestion across all authorized visible jobs.
  - Granular task inventory and dependency DAG reconstruction (`depends_on`).
  - Historical run execution ingestion via `WorkspaceClient.jobs.list_runs()`.
  - Task execution duration tracking (`run_duration` vs `execution_duration`, setup/cleanup duration).
  - Failure patterns, retry frequency, and sanitized error extraction (`jobs.runs.get_output`).
  - Performance variance analytics (P50/P90/P99 duration, success rate, skew).
  - PostgreSQL persistence schema for durable historical analytics.
  - Job details, run history, and task drill-down APIs.
  - Frontend integration: Searchable job inventory, task DAG viewer, execution history timeline.

### Phase D4: Source Code Intelligence (COMPLETED — Partial Live Coverage 2/20 Tasks, 1/9 Jobs)
- **Scope:**
  - Dedicated implementation scope for extracting and analyzing job-associated notebook, Python, and SQL source.
  - Authorized workspace export via `/api/2.0/workspace/export` (FORMAT: `SOURCE`).
  - Git repository reference tracking (repo URL, branch, commit SHA, path in repo).
  - Source accessibility classification: `SOURCE_ACCESSIBLE`, `SOURCE_RESTRICTED`, `SOURCE_UNAVAILABLE`.
  - Cryptographic source hashing (SHA-256) for revision and drift tracking without executing code.
  - Static code analysis: Spark anti-patterns (`.collect()`, `.toPandas()`, unpartitioned writes, excessive broadcast joins).
  - Code-level optimization recommendations (vectorized operations, optimal file formats, caching).
  - Strict security guardrails: Zero execution of retrieved source; zero proprietary code transmission to unapproved external AI endpoints.

### Phase D5: Compute and Cost Intelligence (COMPLETED — Non-Chargeable Metadata & Attribution Engine Verified; Live SQL Blocked on Permissions & Warehouse Approval)
- **Scope:**
  - Ingestion of cluster definitions (all-purpose vs automated job clusters).
  - Compute sizing: node instance types (`i3.xlarge`, `r5.xlarge`, etc.), worker counts, autoscale limits, driver sizing.
  - DBU consumption modeling correlated with run durations and provider DBU tier pricing.
  - Financial waste detection: idle cluster uptime, oversized clusters, frequent task retries, failed run expenditure.
  - Spot vs on-demand instance policy analysis.

### Phase D6: AI Optimization & Job Complexity Classification (COMPLETED — Deterministic Engine + Approval-Gated Groq Integration Verified)
- **Scope:**
  - Independent dimensions: Workload Category, Job Complexity (`Small`, `Medium`, `Large`, `Insufficient evidence` under `d6-complexity-v1`), Implementation Effort, and Priority.
  - Deterministic recommendation engine (`d6-rules-v1`) running offline with zero LLM dependency:
    - Excludes standalone validation samples (`nb_load_silver`), never recommends Spot where `SPOT_WITH_FALLBACK` is configured, never recommends classic autoscaling/Spot for `SERVERLESS`, and preserves `null` savings when billing telemetry is unavailable.
  - Approval-gated Groq LLM adapter (`GroqOptimizationProvider`, `openai/gpt-oss-120b` / `openai/gpt-oss-20b`, disabled by default `DATABRICKS_LLM_ENABLED=false`) with strict JSON Schema (`additionalProperties=false`), secret redaction, anti-injection framing, PostgreSQL persistence (`2026_12_01_0008`), and caching.
  - Frontend **AI Optimization** section (`DatabricksAiOptimizationSection.tsx`) with 9-section recommendation detail drawer and redacted before/after code comparison.

### Phase D7: Financial Benefits & Optimization Implementation Roadmap (COMPLETED — `d7-roadmap-v1`)
- **Scope:**
  - Non-fabricated financial benefits summary (`total_estimated_monthly_savings_usd`, `total_estimated_annual_savings_usd` strictly `null` when billing/pricing system tables are unavailable).
  - Deterministic ROI ranking and 3-phase implementation roadmap (`Phase 1 — Quick Wins & Governance`, `Phase 2 — Compute & Reliability Tuning`, `Phase 3 — Code Refactor & Modernization`) exposed via `GET /api/v1/databricks/connections/{connection_id}/optimization-roadmap`.

### Phase D8: Unified Databricks UI and End-to-End Acceptance (IMPLEMENTED — Browser & Azure Live Parity Pending)
- **Scope:**
  - Complete 8-section Databricks architecture within `DatabricksWorkspaceDetailView.tsx` including `AI Optimization` (`DatabricksAiOptimizationSection.tsx`) and `Roadmap` (`DatabricksOptimizationRoadmapSection.tsx`).
  - Multi-cloud E2E backend verification across Databricks (D4–D7), AWS (U4), and Azure.
  - Chrome DevTools automated browser capture and Azure Databricks live workspace (`642006393507276`) remain pending external runtime prerequisites.
