# Job Owner & Access Approver Resolution Report (Phase D9)

> **Date:** 2 December 2026  
> **Service:** `backend/src/cloud_recommender/services/workload_optimization/owner_resolution_service.py`

---

## 1. Identity Separation & Non-Guessing Policy

`OwnerResolutionService` explicitly separates:
- `job_creator`
- `job_owner`
- `runtime_identity` (Service Principal / IAM role / execution identity)
- `resource_owner`
- `source_code_owner`
- `access_approver_name` / `access_approver_email`
- `cloud_admin_name` / `cloud_admin_email`

Email addresses are **never guessed** from usernames. Resolution follows strict precedence:
1. Verified organizational mapping in PostgreSQL (`workload_owner_mappings`).
2. Authoritative provider owner email tag or human `creator_user_name` email (excluding service-principal-like identifiers).
3. Unresolved fallback: marks `resolved = False`, `requires_admin_routing = True`, and allows authorized routing to configured `ACCESS_REQUEST_FALLBACK_APPROVER_EMAIL`.

---

## 2. Phase D9.2 Live Resolution Result

- **AWS Databricks (`databricks-finops-dev` / `2250283018608626`):** **9/9** jobs resolved (`omkar.masal@bizmetric.com`, `jatin.sukheja@bizmetric.com`, `madhivarman.allu@bizmetric.com`), including `jb_petro_frameworkLoad` (`708312004108517` -> `omkar.masal@bizmetric.com`).

