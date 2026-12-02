# Phase U3.1 Implementation Report: Root Cause Review & Runtime Provider Context Corrections

> **Document Status:** Complete & Verified Checkpoint  
> **Date:** 2026-11-30  
> **Repository:** `cloud-recommender-poc`  
> **Branch:** `feature/unified-multicloud-platform`  
> **Baseline Commit:** `3460fda` (`AWS integration done`)  
> **Recovery Tag:** `multicloud-pre-unification-baseline` (`954ab0c` pointing to `3460fda`)  
> **Milestone:** Phase U3.1 — Runtime Provider Context & Mandatory Implementation Corrections

---

## 1. Executive Summary & Root Cause Investigation

Phase U3.1 resolves the provider-context integration defects, false defaults, and cross-cloud coupling identified during runtime manual verification:

### 1.1 Missing Azure Discovery & GCP Persistence Origin
- **Root Cause Investigation:**
  - The application uses a dual-source connection model: **owned connections** (created by callers and persisted in PostgreSQL via `ConnectionRepository`) and **organization-discovered connections** (dynamically resolved at runtime by `ConnectionService.list_connections()` from host CLI credentials).
  - PostgreSQL contained exactly 1 connection: the owned AWS connection (`Bizmetric AWS`, ID: `061000b0-31fa-4f51-a201-1e9b2512ad57`, Account: `435305479688`).
  - GCP connections appeared in the UI because `GcpInventoryService` dynamically discovered 3 live projects (`cloud-recommender-pricing-dev`, `project-bc0252eb...`, `smart-expense-511005`) through the local `gcloud` Application Default Credentials (ADC) session.
  - Azure was absent because `.env` contained an invalid Service Principal secret (`AADSTS7000215: Invalid client secret provided`), and the host Azure CLI token had expired MFA (`AADSTS50078`).
- **Live Verification & Resolution:**
  - The user executed an interactive `az login`, successfully refreshing the local Azure CLI MFA token.
  - Executed live Bearer token validation for resource `https://management.azure.com/`: tenant `fe82a67c-faa7-4d9a-bbfa-7d25b7047b41`, subscription `9636348b-8445-4441-94d2-f6191f131721` (`Microsoft Azure India`).
  - Probed `ConnectionService.list_connections()`: confirmed live dynamic discovery of 2 Azure subscriptions (`Azure subscription 1` and `Microsoft Azure India`), 3 GCP projects, and 1 owned AWS connection.
- **Backend Azure Credential Precedence (`azure_inventory.py`):**
  - Updated `AzureInventoryService.get_access_token` to accept `preferred_method: str | None = None`. If `azure_cli`, `cli`, or `azure_cli_session` is requested or during local development fallback, the service attempts Azure CLI token resolution first, preventing invalid Service Principal `.env` secrets from blocking active CLI sessions.

### 1.2 Databricks & Fabric Workspace Gating
- **Root Cause:**
  - `frontend/src/lib/useDatabricksConnection.ts` line 79 previously fell back to `connections[0].connection_id` when no workspace ID was passed. Because `page.tsx` synchronized `activeCloudScope.workspace_id` with `dbx.connectionId`, selecting ANY connection (including pure GCP or AWS accounts) immediately attached the first Azure Databricks workspace (`642006393507276`) to the scope.
- **Corrections:**
  - Removed auto-selection of `connections[0]` in `useDatabricksConnection.ts`. When `workspaceIdOrConnectionId` is null/undefined, the connection resolves to `null`.
  - In `frontend/src/components/Sidebar.tsx`: Gated the Databricks Workspace navigation group with `{activeScope?.workspace_id && ...}`.
  - In `frontend/src/app/page.tsx`: Removed the side-effect auto-populating `activeCloudScope.workspace_id` from unassociated connections.
  - Preserved multi-cloud Databricks support: Databricks is not restricted to Azure; it can be associated with Azure, AWS, or GCP when explicitly configured.
  - Gated Microsoft Fabric sections strictly to Azure connections when fabric capacities/workspaces exist.

### 1.3 Elimination of Independent Component Provider State
- **Root Cause:**
  - `page.tsx`, `ConfigurationView.tsx`, `SectionCentralizedMonitoring.tsx`, and `SectionCloudScopeInventory.tsx` maintained independent `useState<CloudProvider>("azure")` states and unconditionally dispatched `listAzureSubscriptions()` on mount regardless of which connection was active.
- **Corrections:**
  - Derived active provider directly from authoritative `ActiveCloudContext` (`useActiveCloudContext()`).
  - In `ConfigurationView.tsx`: Guarded `loadSubscriptions` to execute only when the active provider is `"azure"`. If AWS or GCP is active, resets subscription state and renders a native provider configuration card displaying authorized account/project details, IDs, and regions.
  - In `SectionCentralizedMonitoring.tsx`: Replaced hardcoded provider toggles with `getCloudTerminology(provider)` badges. Updated `loadScopes` to branch into native scope discovery (`azure`, `gcp`, `aws`). Guarded waste analysis to prevent passing AWS account IDs to GCP endpoints.
  - In `SectionCloudScopeInventory.tsx`: Synchronized local provider state with `ActiveCloudContext`.

### 1.4 Cleansing Static Mockup Data in `LandingView.tsx`
- **Root Cause:**
  - `LandingView.tsx` contained hardcoded cards for `"sub-prod-01"` (`f718c261...`) and `"sub-dev-02"` (`e827a192...`), hardcoded 8 resources, 100% telemetry, 99.95% SLA, and a hardcoded 4-tier East US architecture box.
- **Corrections:**
  - Replaced the static Azure section with dynamic multi-cloud account cards querying `listConnections()`.
  - Account cards dynamically render provider badges (Az / AWS / GCP), account names, native scope labels, and authentication methods.
  - KPI cards display `NO_DATA_LABEL` (`—`) and `"Discovery pending"` / `"Scope evaluation"` until live telemetry is discovered.
  - Architecture blueprint card displays active scope details and navigation buttons to explore discovered inventory or open AI Architect, eliminating fabricated topology boxes.
  - In `page.tsx`: Cleansed `handleSelectSubscriptionFromLanding` to eliminate fabricated `"sub-prod-01"` and `"rg-finops-eastus"` values.

### 1.5 Scope Authorization & Cache Isolation Verification
- Verified `get_authorized_scope_context` in `backend/src/cloud_recommender/api/scope_authorization.py`:
  - Enforces non-disclosing HTTP 404 on unowned or cross-tenant connection lookups (IDOR prevention).
  - Validates provider and scope ID matching stored connection configuration (HTTP 400 on mismatch).
  - Enforces explicit workspace association checks (HTTP 403 when workspace is unassociated).
  - Verified `IsolatedCacheStore` thread-safe pre-cache-hit authorization and connection invalidation.

---

## 2. Comprehensive Test & Quality Verification

All verification checks executed and passed with 100% success rate:

### 2.1 Backend Automated Regression Suites
```bash
backend\.venv\Scripts\python.exe -m pytest backend/tests/test_phase_u3_scope_authorization.py backend/tests/test_phase_u2_canonical_models.py backend/tests/test_aws_connections_api.py backend/tests/test_gcp_inventory_and_comparison.py -v
```
**Result:** **31 passed in 10.50s**
- `test_phase_u3_scope_authorization.py`: 8/8 passed
  - RFC 3986 percent-encoding lossless parity
  - Canonical URN generation
  - Cache isolation key structure
  - Valid connection authorization
  - IDOR non-disclosing 404
  - Provider mismatch 400 rejection
  - Cache isolation pre-cache-hit authorization
  - Cache invalidation by connection and tenant
- `test_phase_u2_canonical_models.py`: 12/12 passed
- `test_aws_connections_api.py`: 3/3 passed
- `test_gcp_inventory_and_comparison.py`: 8/8 passed

### 2.2 Backend Code Quality & Type Safety
```bash
# 1. Linting
backend\.venv\Scripts\python.exe -m ruff check backend/
# Result: All checks passed!

# 2. Formatting
backend\.venv\Scripts\python.exe -m ruff format --check backend/
# Result: 222 files already formatted

# 3. Static Type Checking
backend\.venv\Scripts\python.exe -m mypy backend/src
# Result: Success: no issues found in 130 source files
```

### 2.3 Frontend Test Suites
```bash
npm --prefix frontend test -- --run
```
**Result:** **ALL TEST SUITES PASSED (19 suites, 114 tests passed)**
- `phase-u3-active-context.test.ts`: 3/3 passed
- `phase-u2-terminology.test.ts`: 6/6 passed
- All 17 existing frontend test suites passed without regression

### 2.4 Frontend Code Quality, Type Safety & Production Build
```bash
# 1. Linting
npm --prefix frontend run lint
# Result: ✔ No ESLint warnings or errors

# 2. Type Checking
npm --prefix frontend run typecheck
# Result: tsc --noEmit (0 errors)

# 3. Production Build
npm --prefix frontend run build
# Result: Compiled successfully (Next.js 14.2.35, 4/4 static routes generated)
```

---

## 3. Git Status & Checkpoint Safety

- **Branch:** `feature/unified-multicloud-platform`
- **HEAD:** `3460fda`
- **Recovery Tag:** `multicloud-pre-unification-baseline` (`954ab0c`)
- **Git Invariant:** Zero git commits, pushes, merges, resets, stashes, or branch switches have been executed. All changes reside cleanly in the uncommitted working tree.
- **Phasing Boundary:** Implementation stopped strictly at the Phase U3.1 checkpoint. No modifications have been made to Phase U4 or U5 files.

---

## 4. Architectural Findings Added (L54–L60)

| ID | Finding Category | Title | Severity | Affected Files | Resolution in Phase U3.1 |
| :--- | :--- | :--- | :---: | :--- | :--- |
| **L54** | Confirmed Code | **Databricks Workspace Provider Gating Conflation** | **HIGH** | `useDatabricksConnection.ts`, `Sidebar.tsx`, `page.tsx` | Removed workspace auto-selection; gated Databricks and Fabric workspace visibility strictly to explicit connection associations, authorized users, and verified provider capabilities across Azure, AWS, and GCP. |
| **L55** | Confirmed Code | **GCP Connection Persistence vs Discovery Mismatch** | **HIGH** | `connection_service.py`, `connections.py` | Documented and verified dual-source connection model: owned persistent credentials in PostgreSQL vs organization-discovered accounts dynamically resolved from local CLI sessions. |
| **L56** | Confirmed Code | **Azure CLI Token Precedence & Expired Credential Block** | **CRITICAL** | `azure_inventory.py` | Updated `AzureInventoryService.get_access_token` to accept `preferred_method` and prioritize `azure_cli_session` token resolution before attempting Service Principal authentication. |
| **L57** | Confirmed Code | **Independent Component Provider State & Blind Azure Subscription Queries** | **HIGH** | `ConfigurationView.tsx`, `SectionCentralizedMonitoring.tsx`, `SectionCloudScopeInventory.tsx` | Bound all components directly to authoritative `ActiveCloudContext`; eliminated local Azure provider defaults; guarded `listAzureSubscriptions()` to execute only when Azure is active. |
| **L58** | Confirmed Code | **Landing View Zero-Fabrication Violation (Static Mockup Data)** | **MEDIUM** | `LandingView.tsx`, `page.tsx` | Replaced static Azure mockups with dynamic multi-cloud account cards querying `listConnections()`; sanitized KPI metrics to `NO_DATA_LABEL` and clean empty states until live telemetry is discovered. |
| **L59** | Confirmed Code | **Centralized Monitoring Cross-Cloud Query Routing Defect** | **HIGH** | `SectionCentralizedMonitoring.tsx` | Implemented multi-cloud scope loading branching (`azure`, `gcp`, `aws`), provider-specific waste analysis routing, dynamic provider badges with official branding colors, and terminology-driven hierarchy labels. |
| **L60** | Confirmed Code | **Scope Authorization Dynamic Organization Connection Resolution** | **HIGH** | `scope_authorization.py` | Added dynamic organization connection resolution fallback to `ConnectionService.list_connections()`, ensuring discovered CLI/ADC accounts are securely authorized without tenant leakage. |

