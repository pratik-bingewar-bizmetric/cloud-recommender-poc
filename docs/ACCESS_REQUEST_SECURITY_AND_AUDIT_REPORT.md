# Access Request Security & Audit Report (Phase D9)

> **Date:** 2 December 2026  
> **Scope:** Tenant isolation, approver authorization, email relay prevention, and immutable audit history.

---

## 1. Security Controls Verified

- **Tenant & Owner Isolation:** Every query in `UnifiedWorkloadOptimizationService` and `AccessRequestService` filters by `owner_key_for(user)` (`owner_tid:owner_oid`). Cross-tenant lookups return HTTP 404 (verified in `test_phase_d9_workload_access_requests.py`).
- **Approver Authorization:** Only the assigned `approver_email` or `FinOpsAdmin` may approve/reject/request-info; unauthorized attempts return HTTP 403 (verified in test).
- **No Unauthenticated GET Approvals:** All state transitions use authenticated `POST` endpoints registered in `USER_NON_GET_ENDPOINTS` behind `enforce_route_policy`.
- **Duplicate & Replay Prevention:** Idempotency keys and active-request duplicate checks return HTTP 409 on duplicate submissions.
- **Email Relay & Secret Safety:** Recipients must come from verified owner resolution or configured fallback admin; email templates never include credentials, PATs, cookies, or raw source code.
- **Zero-Execution & Zero-IAM-Mutation:** No automated cloud IAM changes or workload executions exist anywhere in Phase D9.

