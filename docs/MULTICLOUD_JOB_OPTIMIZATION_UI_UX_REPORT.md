# Multi-Cloud Job Optimization UI/UX Report (Phase D9)

> **Date:** 2 December 2026  
> **Components:** `DatabricksJobDetailsModal.tsx`, `AccessRequestModal.tsx`, `AccessRequestCenterView.tsx`, `Sidebar.tsx`, `page.tsx`

---

## 1. UI/UX Enhancements

1. **In-Modal Permission Availability (`DatabricksJobDetailsModal.tsx`):**
   - Overview tab now displays **Permissions & Access Availability**, listing available, restricted, and unavailable capabilities, resolved access approver, active request badges, `Recheck Access`, and `Request Access`.
2. **Responsive Request Submission (`AccessRequestModal.tsx`):**
   - Bottom-sheet on mobile (`rounded-t-2xl pb-safe`), centered modal on desktop.
   - Pre-populates workload, scope, target identity, and resolved approver (with explicit admin-routing checkbox if unresolved), requires explicit email confirmation.
3. **Centralized Access Request Center (`AccessRequestCenterView.tsx`):**
   - Accessible under Governance (**Access Requests** in `Sidebar.tsx`) and via email/push deep-links (`/?view=access-requests&requestId=...`).
   - Mobile cards (`md:hidden`) + desktop table (`hidden md:block`), search, provider/status filters, CSV export, and integrated Owner Approval + Chronological Audit Timeline modal with local-timezone labels.

