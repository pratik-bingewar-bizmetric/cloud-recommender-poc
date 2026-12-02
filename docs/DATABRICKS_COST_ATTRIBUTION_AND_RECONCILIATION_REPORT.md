# Databricks Cost Attribution and Reconciliation Methodology Report

> **Date:** 1 December 2026  
> **Implementation Module:** `backend/src/cloud_recommender/services/databricks/compute_cost_service.py`

---

## 1. 4-Tier Attribution Hierarchy

1. **Priority 1 (`P1_DIRECT_BILLING_ID`):** Usage records carrying direct `job_id` / `run_id` in `usage_metadata`.
2. **Priority 2 (`P2_COMPUTE_TIME_CORRELATION`):** Usage records without `job_id` matched by `cluster_id` to a single overlapping job run execution interval.
3. **Priority 3 (`P3_SHARED_COMPUTE_ALLOCATED`):** Usage records on shared `cluster_id` with multiple overlapping runs are allocated proportionally by `overlap_seconds / sum(overlap_seconds)`, assigning any sub-cent rounding remainder to the final slice so `sum(allocated) == row_cost` exactly.
4. **Priority 4 (`P4_UNATTRIBUTED`):** Residual usage (interactive/warehouse/unmatched) preserved in a dedicated unattributed bucket.

---

## 2. Financial Separation & Precision Guarantees

- All quantities and prices use `decimal.Decimal` (`Numeric(24,10)` and `Numeric(18,6)` in PostgreSQL).
- `RETRACTION` records (negative `usage_quantity`) and `RESTATEMENT` records are processed losslessly without overwriting original audit history.
- Catalog list-price estimates (`LIST_PRICE_ESTIMATE`) are never labeled as actual invoiced expenditure (`AZURE_INVOICED` / AWS Marketplace invoice).
- Missing catalog prices produce `CostValueStatus.UNAVAILABLE` (`null` cost) rather than `$0`.
- `CostReconciliationSummary` asserts `total_catalog_estimated_cost_usd - (total_attributed_cost_usd + total_unattributed_cost_usd) == Decimal("0")`, verified by unit tests (`test_phase_d5_compute_cost.py`).

