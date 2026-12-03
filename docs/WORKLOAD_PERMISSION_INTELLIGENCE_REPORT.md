# Workload Permission Intelligence Report (Phase D9)

> **Date:** 2 December 2026  
> **Service:** `backend/src/cloud_recommender/services/workload_optimization/permission_intelligence_service.py`

---

## 1. Per-Capability Evaluation

`PermissionIntelligenceService` evaluates each workload capability independently (`workload_metadata`, `execution_history`, `source_code`, `compute_metrics`, `cost_attribution`) and classifies findings using explicit statuses:
- `ACCESS_GRANTED` / `ACCESSIBLE` / `SOURCE_ACCESSIBLE` (normalized as available; added `SOURCE_ACCESSIBLE` in Phase D9.2)
- `ACCESS_DENIED` (confirmed read restriction)
- `AUTHENTICATION_REQUIRED`
- `SOURCE_NOT_FOUND` (e.g., `RESOURCE_DOES_NOT_EXIST` — never auto-classified as `ACCESS_DENIED`)
- `SOURCE_TYPE_UNSUPPORTED` (e.g., `python_wheel_task`, `spark_jar_task`, `dbt_task`, `pipeline_task`)
- `API_DISABLED`
- `DATA_UNAVAILABLE`
- `OWNER_UNKNOWN`, `PROVIDER_ERROR`, `NOT_YET_VERIFIED`

Each eligible missing permission includes least-privilege `GRANT_GUIDANCE` instructions (`CAN_VIEW`, `CAN_READ`, `USE CATALOG/USE SCHEMA/SELECT`, `Monitoring Reader`, `Cost Management Reader`, `roles/monitoring.viewer`).

