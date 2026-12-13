# Access Request Email Integration Report (Phase D9)

> **Date:** 2 December 2026  
> **Service:** `backend/src/cloud_recommender/services/access_requests/email_service.py`

---

## 1. Multi-Provider Outbox Transport

`EmailNotificationService` supports:
- `mock`: Local & automated-test capture store (`_MOCK_CAPTURED_EMAILS`) — zero external emails sent during tests.
- `smtp`: Organizational SMTP relay with configurable TLS (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`).
- `graph`: Microsoft Graph `sendMail` (`GRAPH_TENANT_ID`, `GRAPH_CLIENT_ID`, `GRAPH_CLIENT_SECRET`, `GRAPH_SENDER_USER_ID`).

## 2. Security & Reliability Controls

- Idempotent outbox keys (`{request_id}:initial`, `{request_id}:reminder:{n}`) prevent duplicate emails.
- Bounded retries with exponential backoff and `redact_secrets()` error sanitization.
- Email bodies contain only minimal workload metadata, requested read-only permissions, justification, and review deep link — never cloud secrets, PATs, cookies, or raw source code.

