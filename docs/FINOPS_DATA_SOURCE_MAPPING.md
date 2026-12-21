# FinOps Command Center — End-to-End Data Source Mapping

> **Audit Date:** 2026-12-21  
> **Scope:** PostgreSQL Tables &rarr; FastAPI `/api/v1/finops/*` &rarr; Frontend `FinOpsCommandCenterView.tsx` & `frontend-vite/src/components/finops/*.tsx`

---

## 1. PostgreSQL Tables Inventory (Live Row Counts)

| PostgreSQL Table | Live Row Count | AWS (`2250283018608626`) | Azure (`642006393507276`) | Consumed By FinOps API? | Notes |
|---|---:|---:|---:|---|---|
| `billing_usage_records` | 80,475 | 33,507 | 46,968 | **Yes** | Primary source for `/overview`, `/cost-explorer`, `/cost-allocation`, `/billing/summary`, `/billing/reconciliation` |
| `finops_daily_cost_rollups` | 3,832 | 1,459 | 2,373 | **Partial** | Pre-aggregated daily rollups (`33,507` + `46,968` row_count) |
| `billing_price_records` | 680 | 649 | 31 | **Yes** | List rate cards (`settings-integrations`, pricing matcher) |
| `databricks_optimization_recommendations` | 18 | 18 | 0 | **No (Gap)** | `estimated_monthly_savings_usd = NULL`; not queried by `/optimization-advisor` |
| `databricks_ai_invocation_records` | 7 | 7 | 0 | **No (Gap)** | Internal Groq AI analysis invocations (`5,745` tokens); separate from Databricks Model Serving |
| `databricks_compute_snapshots` | 21 | 21 | 0 | **Partial** | Live cluster/warehouse snapshots |
| `databricks_job_snapshots` | 10 | 10 | 0 | **Partial** | Live job snapshots |
| `databricks_job_runs` | 52 | 52 | 0 | **Partial** | Job run telemetry |
| `azure_billing_snapshots` | 13 | 0 | 13 | **No (Gap)** | Azure Cost Management snapshots not wired to Databricks FinOps `/cost-explorer` |
| `azure_provider_billing_services` | 231 | 0 | 231 | **No (Gap)** | Azure service-level billing not wired to `/data-storage` or `/network-cloud` |
| `finops_alert_events` | 0 | 0 | 0 | **No** | Anomalies computed dynamically from `billing_usage_records` z-scores |
| `databricks_cost_attributions` | 0 | 0 | 0 | **No** | Attribution computed dynamically from `custom_tags_json` |

---

## 2. Subtab-to-Endpoint-to-UI Mapping Matrix

| # | FinOps Subtab | Backend Endpoint | Backend Method (`finops_analytics_service.py`) | Frontend Screen (`MODULE_TO_SCREEN`) | UI Integration Status |
|---|---|---|---|---|---|
| 1 | `Executive Overview` | `/api/v1/finops/overview`, `/billing/summary` | `get_executive_overview`, `get_summary` | `ExecutiveCostScreen.tsx` | Wired (Period bug on `/billing/summary`) |
| 2 | `Cost Explorer` | `/api/v1/finops/cost-explorer`, `/cost-explorer/csv` | `get_cost_explorer` | `CostDbuIntelligenceScreen.tsx` | Wired (Key mismatch on `total_cost` vs `gross_consumption`) |
| 3 | `Cost Allocation` | `/api/v1/finops/cost-allocation` | `get_cost_allocation` | `CostDbuIntelligenceScreen.tsx` | **Unwired** (`getFinOpsCostAllocation` not imported) |
| 4 | `Cost & Billing` | `/api/v1/finops/showback-chargeback` | `get_showback_chargeback` | `ExecutiveCostScreen.tsx` | **Unwired** (`getFinOpsShowbackChargeback` not imported; `connection_id` omitted) |
| 5 | `Forecast & Budgets` | `/api/v1/finops/forecast-budgets` | `get_forecast_budgets` | `ExecutiveCostScreen.tsx` | **Partial** (Only `budget_utilization` + trend shown; Simulator & Controls hidden) |
| 6 | `Anomaly Detection` | `/api/v1/finops/anomaly-detection` | `get_anomaly_detection` | `AnomaliesAlertsScreen.tsx` | Wired (`potential_exposure` -> `estimated_impact` key mismatch) |
| 7 | `Optimization Advisor` | `/api/v1/finops/optimization-advisor` | `get_optimization_advisor` | `OptimizationAdvisorScreen.tsx` | Wired (DB recommendations table not queried) |
| 8 | `AI Economics` | `/api/v1/finops/ai-economics` | `get_ai_economics` | `AiTokenIntelligenceScreen.tsx` | Wired (Token metrics `BLOCKED_PENDING_APPROVAL`) |
| 9 | `Governance & Policies` | `/api/v1/finops/governance-policies` | `get_governance_policies` | `OptimizationAdvisorScreen.tsx` | **Partial** (Only 4 policy cards shown; KPIs & checklist hidden) |
| 10 | `Reports & Audit` | `/api/v1/finops/reports-audit` | `get_reports_audit` | `ExecutiveCostScreen.tsx` | **Partial** (`audit_events` in Anomalies; packs in export modal) |
