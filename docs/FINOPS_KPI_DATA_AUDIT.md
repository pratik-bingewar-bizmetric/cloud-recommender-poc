# FinOps Command Center — Complete KPI Accuracy Audit & Financial Reconciliation

> **Audit Date:** 2026-12-21  
> **Scope:** AWS Databricks (`databricks-finops-dev` / `2250283018608626`) & Azure Databricks (`databricks-azure-dev` / `642006393507276`)  
> **Method:** Live FastAPI `ASGITransport` (`/api/v1/finops/*`) + Read-Only PostgreSQL (`cloud_recommender`) + Frontend Code Audit (`FinOpsCommandCenterView.tsx`, `frontend-vite/src/components/finops/*.tsx`)  
> **Policy Compliance:** Zero-Mutation Read-Only Audit; no live financial records modified; no paid SQL executed.  
> **Companion Workbooks:** [FINOPS_KPI_DATA_AUDIT.xlsx](file:///c:/Users/pratik.bingewar/OneDrive%20-%20bizmetric.com/Desktop/Workspace/cloud-recommender-poc/docs/FINOPS_KPI_DATA_AUDIT.xlsx) | [FINOPS_NULL_METRICS_REGISTER.xlsx](file:///c:/Users/pratik.bingewar/OneDrive%20-%20bizmetric.com/Desktop/Workspace/cloud-recommender-poc/docs/FINOPS_NULL_METRICS_REGISTER.xlsx) | [FINOPS_DATA_SOURCE_MAPPING.md](file:///c:/Users/pratik.bingewar/OneDrive%20-%20bizmetric.com/Desktop/Workspace/cloud-recommender-poc/docs/FINOPS_DATA_SOURCE_MAPPING.md)

---

## 1. Executive Audit Summary

| Audit Metric | Count | Notes |
|---|---:|---|
| **Total KPI / UI Elements Audited** | **104** | 52 AWS Databricks + 52 Azure Databricks across all 10 FinOps subtabs + auxiliary Compute/Network endpoints |
| **Verified Real-Data KPIs (`VERIFIED_REAL_DATA`)** | **32** | 16 AWS + 16 Azure; reconciles 100% with PostgreSQL `billing_usage_records` and `finops_daily_cost_rollups` |
| **NULL KPIs (`NULL_METRICS_REGISTER`)** | **54** | 27 AWS + 27 Azure (includes expected NULLs, SQL-gated metrics, missing integrations, missing permissions) |
| **Incorrect Values (`INCORRECT_VALUE`)** | **6** | 3 AWS + 3 Azure (`/billing/summary` ignores `period`; negative `unmatched_pricing_count`) |
| **Frontend Mapping Defects (`FRONTEND_MAPPING_DEFECT`)** | **16** | 8 AWS + 8 Azure primary defect rows (**58** total rows with `Frontend Mapping Status != OK`) |
| **Missing Backend Integrations** | **18** | 9 AWS + 9 Azure (e.g., `databricks_optimization_recommendations` not queried by `/optimization-advisor`) |
| **SQL Approval Required** | **10** | 5 AWS + 5 Azure (`system.serving.*`, `system.ai_gateway.*`, `system.compute.node_timeline`, `DESCRIBE DETAIL`) |
| **Missing Source Permissions** | **4** | 2 AWS + 2 Azure (Azure `Reader` / `Cost Management Reader`, AWS CUR commercial invoice) |
| **Expected NULLs (`NULL_EXPECTED`)** | **16** | 8 AWS + 8 Azure (unconfigured `FINOPS_MONTHLY_BUDGET_USD`, `<3` forecast cycles, Zero-Execution realized savings) |
| **Pending Enhancements** | **2** | 1 AWS + 1 Azure (`forecast_confidence` interval) |

---

## 2. Financial Reconciliation (PostgreSQL vs FastAPI `/api/v1/finops/overview`)

> **Important Unit Finding:** `billing_usage_records` stores `usage_unit` values of `DBU`, `DSU`, and `GB`. Summing `usage_quantity` filtered to `usage_unit = 'DBU'` matches the historical reference and `/overview` (`dbu_consumption`) to 4 decimal places (`24,108.3500` AWS; `23,680.9989` Azure). `effective_cost` is summed across all units (`$3,562.22` AWS; `$7,556.25` Azure; `$11,118.48` Combined).

| Workspace | Period | DB Rows | DB DBU (`usage_unit='DBU'`) | API `/overview` DBU | DB Effective Cost (USD) | API `/overview` Cost (USD) | Status |
|---|---|---:|---:|---:|---:|---:|---|
| **AWS Databricks (`2250283018608626`)** | `All Time` (`2026-06-15`..`2026-12-15`) | 33,507 | 24,108.3500 | 24,108.35 | \$3,562.22 | \$3,562.22 | **EXACT MATCH** |
| **AWS Databricks (`2250283018608626`)** | `Current Month` (`2026-12-01`..`2026-12-21`) | 3,620 | 1,127.9606 | 1,127.9606 | \$245.20 | \$245.20 | **EXACT MATCH** |
| **AWS Databricks (`2250283018608626`)** | `Last 7 Days` (`2026-12-15`..`2026-12-21`) | 35 | 5.9227 | 5.9227 | \$3.27 | \$3.27 | **EXACT MATCH** |
| **AWS Databricks (`2250283018608626`)** | `Last 30 Days` (`2026-11-22`..`2026-12-21`) | 6,230 | 2,771.6473 | 2,771.6473 | \$450.45 | \$450.45 | **EXACT MATCH** |
| **AWS Databricks (`2250283018608626`)** | `Last 90 Days` (`2026-09-23`..`2026-12-21`) | 24,546 | 15,219.0225 | 15,219.0225 | \$2,580.82 | \$2,580.82 | **EXACT MATCH** |
| **AWS Databricks (`2250283018608626`)** | `Custom` (`2026-11-01`..`2026-11-30`) | 7,547 | 3,384.0856 | 3,384.0856 | \$740.13 | \$740.13 | **EXACT MATCH** |
| **Azure Databricks (`642006393507276`)** | `All Time` (`2025-01-13`..`2026-12-16`) | 46,968 | 23,680.9989 | 23,680.9989 | \$7,556.25 | \$7,556.25 | **EXACT MATCH** |
| **Azure Databricks (`642006393507276`)** | `Current Month` (`2026-12-01`..`2026-12-21`) | 3,514 | 2,486.4635 | 2,486.4635 | \$271.35 | \$271.35 | **EXACT MATCH** |
| **Azure Databricks (`642006393507276`)** | `Last 7 Days` (`2026-12-15`..`2026-12-21`) | 96 | 140.8117 | 140.8117 | \$17.52 | \$17.52 | **EXACT MATCH** |
| **Azure Databricks (`642006393507276`)** | `Last 30 Days` (`2026-11-22`..`2026-12-21`) | 5,998 | 4,339.1041 | 4,339.1041 | \$469.58 | \$469.58 | **EXACT MATCH** |
| **Azure Databricks (`642006393507276`)** | `Last 90 Days` (`2026-09-23`..`2026-12-21`) | 7,177 | 4,508.3619 | 4,508.3619 | \$535.28 | \$535.28 | **EXACT MATCH** |
| **Azure Databricks (`642006393507276`)** | `Custom` (`2026-11-01`..`2026-11-30`) | 3,313 | 1,930.0610 | 1,930.0610 | \$236.09 | \$236.09 | **EXACT MATCH** |
| **Combined (AWS + Azure)** | `All Time` | **80,475** | **47,789.3489** | **47,789.3489** | **\$11,118.48** | **\$11,118.48** | **EXACT MATCH** |

---

## 3. Critical Defects Found (P0 / P1)

1. **P0 — Negative `unmatched_pricing_count` in `/api/v1/finops/billing/summary`**:
   - AWS returns `matched_pricing_count = 29,499` and `unmatched_pricing_count = -8,284` (DB truth: `4,008` unmatched).
   - Azure returns `matched_pricing_count = 45,663` and `unmatched_pricing_count = -11,562` (DB truth: `1,305` unmatched).
   - Cause: `BillingIngestionService.get_summary()` subtracts all matched rows (including `DSU` and `GB`) from DBU-only row count instead of total row count. `ExecutiveCostScreen.tsx` renders this negative count directly.
2. **P0 — `/api/v1/finops/billing/summary` Ignores `period` Parameter**:
   - Returns identical `All Time` totals (`$3,562.22` AWS, `$7,556.25` Azure) for `month`, `7d`, `30d`, `90d`, and `custom`.
   - `ExecutiveCostScreen` (`Provider-Reported Cost`) and `CostDbuIntelligenceScreen` (`Net DBU Consumption`, `DBU-Specific Cost`) use `/billing/summary` as their primary source, causing KPI cards to freeze at `All Time` when users change the global period filter.
3. **P0 — `AnomaliesAlertsScreen.tsx` KPI Key Mismatch (`potential_exposure` renders as `NULL`)**:
   - Backend `/anomaly-detection` returns `kpis.potential_exposure` (`$514.08` AWS, `$916.90` Azure), but `AnomaliesAlertsScreen.tsx` checks `kpis.estimated_impact ?? kpis.financial_impact`, causing the UI card to display `NULL`.
4. **P1 — 5 of 10 FinOps Subtabs Have No Dedicated UI View (`FinOpsCommandCenterView.tsx`)**:
   - `Cost Allocation` (`allocation`), `Cost & Billing` (`chargeback`), `Forecast & Budgets` (`forecast`), `Governance & Policies` (`governance`), and `Reports & Audit` (`reports`) are collapsed into `MODULE_TO_SCREEN`.
   - `getFinOpsCostAllocation` and `getFinOpsShowbackChargeback` are not even imported in `FinOpsCommandCenterView.tsx`.
5. **P1 — Backend Workspace/Period Scoping Omissions**:
   - `get_showback_chargeback`, `get_forecast_budgets`, `get_anomaly_detection`, `get_optimization_advisor`, and `get_governance_policies` in `finops_analytics_service.py` omit `connection_id=connection_id` when calling `_primary_workspace` / `_billing_rows`.
6. **P1 — `databricks_optimization_recommendations` Not Wired to `/optimization-advisor`**:
   - PostgreSQL contains 18 persisted recommendations for AWS (`2250283018608626`), all with `estimated_monthly_savings_usd = NULL`, and `get_optimization_advisor` returns `recommendations: []` when the in-memory discovery cache is empty.
