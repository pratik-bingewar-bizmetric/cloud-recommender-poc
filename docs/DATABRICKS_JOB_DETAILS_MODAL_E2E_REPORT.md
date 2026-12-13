# Databricks Job Details Modal — E2E & Component Report

> **Date:** 1 December 2026  
> **Component:** `frontend/src/components/DatabricksJobDetailsModal.tsx`

---

## 1. Modal Architecture & Accessibility

- **Viewport & Layout:** `92vw` (`max-w-7xl`) × `88vh` with optional full-screen toggle, fixed header, fixed 6-tab bar, and independently scrollable content pane.
- **Accessibility:** `role="dialog"`, `aria-modal="true"`, `Escape` key handling (closes approval dialog -> task inspector -> modal), background `body` scroll locking, focus restoration on close, and `motion-reduce:animate-none` on loading indicators.
- **Stale-Request Protection:** `activeJobIdRef` prevents stale async responses from an earlier selected job from overwriting state when switching jobs.

---

## 2. Six Unified Tabs & In-Modal Task Inspector

1. **Overview:** Concise 4-metric summary (Tasks & Depth, Schedule, Success Rate showing `Unavailable` instead of `0%` when 0 runs exist, Avg. Duration), clickable Task Workflow cards opening an **in-modal right-side Task Inspector**, and compact Execution History table.
2. **Source Intelligence:** Job-scoped source availability summary and table (`Task`, `Source name`, `Source type`, `Language`, `Availability`, `View Details`), excluding standalone validation samples, with expandable paths/hashes and plain-language findings in the Task Inspector.
3. **Compute Performance:** Job-scoped compute configuration table (`Compute Type`, `Driver / Worker Instance`, `Scaling`, `Spot Policy`, `Runtime`) and concise unavailability message when `node_timeline` utilization is unavailable.
4. **Cost Analysis:** Job-scoped financial summary (`Observed Job Cost`, `Catalog Estimate`, `DBU Consumption`, `Potential Savings`) showing `Unavailable` / `Not yet quantifiable` rather than `$0` or workspace-wide totals, plus expandable permission/warehouse diagnostics.
5. **AI Optimization:** Single `Optimize Job with AI` action, contextual external-AI confirmation dialog, 5-stage progress indicator, and structured report (`Executive summary`, `Recommended improvements`, `Detailed recommendation` with side-by-side suggested code diff & copy button, `Financial impact`, `Recommended next actions`).
6. **Roadmap:** Job-scoped roadmap grouped into `Immediate improvements`, `Medium-effort improvements`, `Strategic improvements`, and `Access-dependent investigations`.

