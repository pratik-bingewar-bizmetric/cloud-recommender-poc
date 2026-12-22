# Phase 06.9 — Release Candidate Freeze Readiness

**Proposed Tag:** `v06.9-react-freeze-rc1` (DO NOT commit, push, or tag automatically)  
**Current Branch:** `feat/react-vite-migration`  
**Previous Freeze Tag Preserved:** `v05.9-freeze-rc1` (`0edc381`)

## 1. Readiness Checklist
- [x] Source conventions (`check-conventions.mjs`): 0 `@import`, 0 `@/`/`~/` aliases
- [x] Bundle secret scan (`check-bundle-secrets.mjs`): 0 secrets in `dist/`
- [x] Typecheck + ESLint: 0 errors, 0 warnings
- [x] All 28 frontend unit suites migrated to Vitest (`30/30` files, `216/216` tests green)
- [x] Production build & route code splitting verified (`-92.4%` entry JS)
- [x] PowerShell 5.1 cutover scripts (`scripts/start-finops.ps1`, `scripts/stop-finops.ps1`, `scripts/check-finops-health.ps1`) & `docs/REACT_CUTOVER_RUNBOOK.md`
- [x] Next.js (`frontend/`) retained intact for one-command rollback
- [x] Alembic head `2026_12_17_0033` verified compatible

## 2. Proposed Commit Sequence (For Owner Approval)
1. `perf(react): add route lazy loading and vendor chunk splitting`
2. `chore(cutover): add PowerShell startup/stop/health scripts and cutover runbook`
3. `test(react): migrate all 28 unit test suites to Vitest`
4. `docs(phase-07): add dashboard design system, acceptance and RC freeze docs`

## 3. Known Limitations
- Native AWS CLI/IAM host credentials are not configured on this dev machine (monitoring/inventory AWS endpoints return `401` when tested without IAM role).
- Paid SQL warehouse execution remains gated by human approval (`NO_BILLING_ROWS` / `BLOCKED_PENDING_APPROVAL` on live Databricks System Tables until approved).
