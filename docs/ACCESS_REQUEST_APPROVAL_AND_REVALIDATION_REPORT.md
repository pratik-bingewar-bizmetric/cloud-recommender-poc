# Access Request Approval & Permission Revalidation Report (Phase D9)

> **Date:** 2 December 2026  
> **Service:** `backend/src/cloud_recommender/services/access_requests/access_request_service.py`

---

## 1. Approval Portal & Reviewer Authorization

- Reviewers open `/?view=access-requests&requestId=<id>` in the **Access Request Center**.
- Decisions (`approve`, `reject`, `request-information`) require authenticated POST requests (`enforce_route_policy`) and verify the caller is the assigned `approver_email`, `FinOpsAdmin`, or local-dev owner.
- Recording approval transitions the request to `APPROVED_PENDING_GRANT` (**Approved — awaiting permission verification**) and **never mutates cloud IAM**.

## 2. Permission Revalidation

- Calling `POST /api/v1/access-requests/{id}/revalidate` (or **Recheck Access** in the UI) re-evaluates read-only capability status for the inspection identity.
- Verified in `test_phase_d9_workload_access_requests.py`:
  - Revalidation before IAM grant keeps status `ACCESS_VERIFICATION_PENDING` (`verified_count: 0`).
  - Revalidation after grant transitions status to `ACCESS_GRANTED_VERIFIED` (`verified_count: 1`, `optimization_refreshed: True`), records `ACCESS_VERIFIED` in the timeline, and enqueues a Phase N1 notification.

