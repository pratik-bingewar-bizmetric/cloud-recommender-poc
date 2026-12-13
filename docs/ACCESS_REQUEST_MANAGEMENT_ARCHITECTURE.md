# Enterprise Access Request Management Architecture (Phase D9)

> **Date:** 2 December 2026  
> **Migration:** `2026_12_02_0010_phase_d9_workload_access_requests.py`

---

## 1. PostgreSQL Persistence Schema (8 Tables)

1. `workload_permission_findings`
2. `workload_owner_mappings`
3. `access_requests`
4. `access_request_items`
5. `access_request_events`
6. `access_request_email_outbox`
7. `access_request_delivery_attempts`
8. `access_request_approval_records`

## 2. Explicit Lifecycle State Machine

- **Request Statuses:** `DRAFT`, `REQUEST_RAISED`, `AWAITING_APPROVAL`, `APPROVED_PENDING_GRANT`, `REJECTED`, `ACCESS_VERIFICATION_PENDING`, `ACCESS_GRANTED_VERIFIED`, `ACCESS_PARTIALLY_GRANTED`, `ACCESS_EXPIRED`, `CANCELLED`.
- **Email Delivery Statuses (Tracked Independently):** `NOT_SENT`, `QUEUED`, `SENDING`, `ACCEPTED_BY_MAIL_SERVICE`, `DELIVERY_CONFIRMED`, `FAILED`, `BOUNCED`.
- Owner approval (`APPROVED_PENDING_GRANT`) is strictly decoupled from verified cloud IAM grant (`ACCESS_GRANTED_VERIFIED`).

