# Phase D5 — Databricks Compute and Cost Intelligence Report

> **Date:** 1 December 2026  
> **Status:** Compute Metadata, PostgreSQL Persistence, Attribution Engine & Guarded APIs Complete; Live SQL Billing & Node Utilization Blocked Pending System Table Permissions & Warehouse Approval  
> **Repository:** `cloud-recommender-poc`  
> **Branch:** `feature/unified-multicloud-platform` (Baseline: `3460fda`)

---

## 1. Executive Summary

Phase D5 delivers the canonical **Databricks Compute and Cost Intelligence** layer across backend schemas, PostgreSQL persistence, deterministic Decimal-based billing/pricing/attribution, non-chargeable compute metadata discovery, guarded APIs, and the unified frontend **Compute Performance** and **Cost Analysis** sections.

### Status Breakdown
| Component | Implementation | Automated Tests | Local PostgreSQL | Live API | Browser |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Compute Inventory & Classification | Complete | Verified | Verified (`21` snapshots) | Verified (read-only REST) | Build/Types Verified; Manual Pending |
| System Tables Access Assessment | Complete | Verified | N/A (live UC REST) | Verified (`9/9` `PERMISSION_DENIED` on `USE SCHEMA`) | Build Verified |
| DBU Usage, Retractions & Pricing Engine | Complete | Verified (fixtures) | Schema Applied | Blocked (`system.billing.*` permissions + stopped warehouse) | Build Verified |
| 4-Tier Cost Attribution & Reconciliation | Complete | Verified (exact `0.00` discrepancy) | Schema Applied | Blocked (no live billing rows) | Build Verified |
| Node-Level CPU/Memory Telemetry | Complete | Verified | Verified (`UNAVAILABLE` / `UNSUPPORTED_SERVERLESS`) | Blocked (`system.compute.node_timeline` permissions / Serverless) | Build Verified |

---

## 2. Live Workspace Compute Findings (`2250283018608626`)

Queried dynamically via read-only Databricks REST APIs (zero SQL executed, zero warehouses started):
- **Serverless Compute:** `rsmigration` (`58151609162413`, 3 tasks, `env_key=Default`, `SpotPolicy.NOT_APPLICABLE`).
- **Automated Job Compute with `SPOT_WITH_FALLBACK`:** `dev_spaceflight_pandas` (`25596827026299`) and the 3 MLOps `model-training` jobs (`441723498229389`, `891993169827019`, `322842797505474`), each configured with `i3.xlarge`, 3 fixed workers.
- **Automated Job Compute (Batch Inference):** 3 MLOps `batch-inference` jobs (`new_cluster=True`).
- **SQL Warehouses:** `1` warehouse (`49b83e4b7b4b75f2`, `Serverless Starter Warehouse`, state: **`STOPPED`**).
- **Standing All-Purpose Clusters / Instance Pools:** `0` active resources found.

---

## 3. Modified & Created Files

| File | Purpose |
| :--- | :--- |
| `backend/src/cloud_recommender/schemas/databricks_compute_cost.py` | D5 Pydantic contracts (`ComputeResourceSnapshot`, `ComputeUtilizationObservation`, `DbuUsageRecord`, `SkuPricingRecord`, `CostAttributionRecord`, `CostReconciliationSummary`) |
| `backend/src/cloud_recommender/db/models.py` | Added 5 D5 SQLAlchemy ORM models |
| `backend/alembic/versions/2026_12_01_0007_databricks_compute_cost_intelligence.py` | Alembic migration `2026_12_01_0007` |
| `backend/src/cloud_recommender/services/databricks/compute_cost_service.py` | Compute metadata discovery, UC system table check, Decimal attribution & reconciliation, PostgreSQL persistence |
| `backend/src/cloud_recommender/services/databricks/workspace_service.py` | Persisted `GET` and guarded `refresh` methods |
| `backend/src/cloud_recommender/api/routes/databricks.py` | `/compute-performance`, `/compute-performance/refresh`, `/cost-analysis`, `/cost-analysis/refresh` |
| `frontend/src/types/navigation.ts`, `frontend/src/types/index.ts`, `frontend/src/lib/api.ts` | D5 TypeScript contracts & API client |
| `frontend/src/components/DatabricksWorkspaceDetailView.tsx` | Added **Compute Performance** & **Cost Analysis** modules |
| `backend/tests/test_phase_d5_compute_cost.py` | 3 unit, reconciliation, and live metadata/HTTP tests |

---

## 4. Operational Guardrails Preserved

- **Zero SQL Executed / Zero Warehouse Startup:** Warehouse `49b83e4b7b4b75f2` remained `STOPPED`. `POST /cost-analysis/refresh` enforces `APPROVAL_REQUIRED`.
- **No Fabricated Numbers:** `total_dbu_quantity` and `total_catalog_estimated_cost_usd` return `null` (`Unavailable`) when billing permissions are absent.
- **Rollback Note:** `alembic downgrade 2026_12_01_0006` drops D5 tables and deletes collected D5 data (do not execute destructive rollback without approval).

