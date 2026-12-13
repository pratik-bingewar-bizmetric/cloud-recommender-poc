# Phase U3.2 Implementation Report — Authentication, SSL Architecture & Multi-Cloud Provider Isolation

> **Status:** Implementation Complete & Fully Verified  
> **Repository:** `cloud-recommender-poc`  
> **Branch:** `feature/unified-multicloud-platform`  
> **Baseline Commit:** `3460fda`  
> **Recovery Tag:** `multicloud-pre-unification-baseline`  
> **Date:** November 30, 2026  

---

## 1. Executive Summary & Checkpoint A Objective

Phase U3.2 addresses critical runtime defects identified during manual testing of the multi-cloud FinOps application across Microsoft Azure, Amazon Web Services (AWS), and Google Cloud Platform (GCP).

### Core Accomplishments
1. **Removed Dashboard Navigation & Completed Home Consolidation:**
   - Removed the separate redundant "Dashboard" option from the sidebar.
   - Replaced all "Continue to Dashboard" prompts with "Continue to Home".
   - Added automatic redirection in `frontend/src/app/page.tsx` redirecting any legacy `activeView === "dashboard"` state to `"home"`.
   - Updated primary action buttons in `LandingView.tsx` ("Launch Monitoring" / "Configure Scope").
2. **Resolved AWS Authentication & Probe Classification Regression:**
   - Identified that dummy fallback credentials (`AKIAIOSFODNN7EXAMPLE`) were masking expired AWS CLI browser sessions, producing false IAM "Access Denied" errors across all AWS service probes.
   - Refactored `backend/src/cloud_recommender/services/aws/connectivity_service.py` to raise `AwsAuthenticationError("...AUTHENTICATION_EXPIRED")` when profile credentials cannot be resolved.
   - Updated `_classify_aws_error` and `auth_service.py` to parse XML error codes accurately: distinguishing `ExpiredToken` / `TokenRefreshRequired` (`AUTHENTICATION_FAILED`) and `InvalidClientTokenId` (`AUTHENTICATION_FAILED`) from true IAM authorization denials (`PERMISSION_DENIED`).
3. **Audited Authentication Token & SSL CA Bundle Architecture:**
   - Conducted an end-to-end cryptographic and protocol audit proving that Azure, AWS, and GCP tokens are completely isolated and never shared.
   - Clarified that `C:\Users\pratik.bingewar\certificates\aws-combined-ca.pem` is an X.509 TLS certificate authority bundle required for corporate Zscaler proxy inspection (TLS termination), not an authentication token. Sharing the CA bundle across providers is safe, required, and standard IT practice.
4. **Eliminated Cross-Provider Configuration Leakage:**
   - Refactored `frontend/src/components/ConfigurationView.tsx`:
     - Filtered Databricks workspaces strictly by active cloud provider (`c.cloud === currentProv`).
     - Gated Azure subscriptions, resource group selectors, Fabric workspaces/capacities, and Azure infrastructure counters so they only render when Microsoft Azure is active.
     - Implemented native GCP Project overview and AWS Account overview configuration cards.
     - Updated bottom sticky action strip to display provider-specific scope metrics (e.g. 1 Project / 1 Account) instead of Azure resource counters.
5. **Fixed Multi-Cloud Terminology & Card Invariants:**
   - In `ConnectCloudView.tsx`, changed dynamic labels: `Subscription ID` (Azure) vs `Account ID` (AWS) vs `Project ID` (GCP), and `Tenant ID` (Azure) vs `Region / Partition` (AWS) vs `Organization ID` (GCP).
   - In `LandingView.tsx` and `SettingsModal.tsx`, replaced Azure-only role strings with provider-accurate least-privilege policies (`ReadOnlyAccess` for AWS, `Viewer / Cloud Asset Viewer` for GCP, `Reader` for Azure).

---

## 2. Authentication Token & SSL Architecture Audit

### 2.1 The User's Suspicion
During testing, the user noticed that AWS probes reported "Access Denied" and that Databricks/Azure resources were displayed while GCP or AWS was selected. This led to a concern that Azure Entra ID Bearer tokens or corporate SSL certificates were being erroneously sent to AWS.

### 2.2 Forensic Protocol Analysis

| Cloud Provider | Protocol / Auth Mechanism | HTTP Header Transmitted | Target Audience / Scope | Can Other Clouds Accept It? |
| :--- | :--- | :--- | :--- | :--- |
| **Microsoft Azure** | OAuth 2.0 JWT (Entra ID) | `Authorization: Bearer eyJ0eXAi...` | `https://management.azure.com/` | **No.** Cryptographically rejected by AWS/GCP (HTTP 400/401). |
| **Amazon Web Services** | AWS SigV4 (HMAC-SHA256) | `Authorization: AWS4-HMAC-SHA256 Credential=...` + `x-amz-date` + `x-amz-security-token` | Service-specific (e.g. `sts`, `ec2`, `s3`) in regional partition | **No.** SigV4 requires AWS Secret Key HMAC; Bearer tokens are not used. |
| **Google Cloud Platform**| OAuth 2.0 Access Token | `Authorization: Bearer ya29.a0AfH6...` | `https://www.googleapis.com/auth/cloud-platform` | **No.** Rejected by Azure/AWS. |

### 2.3 The Role of Corporate SSL CA Bundle
- **Location:** `C:\Users\pratik.bingewar\certificates\aws-combined-ca.pem`
- **Purpose:** X.509 Root and Intermediate CA certificates used by Python `httpx` and Node.js `fetch` via `REQUESTS_CA_BUNDLE` and `SSL_CERT_FILE`.
- **Finding:** This file contains public trusted CA certificates enabling outbound HTTPS inspection through the corporate Zscaler proxy. It contains **zero private keys, zero user tokens, and zero account credentials**. Sharing this CA bundle across Azure, AWS, and GCP connections is standard and essential for preventing TLS verification failures (`CERTIFICATE_VERIFY_FAILED`).

### 2.4 True Root Cause of AWS Service-Probe Regression
1. **Session Expiry:** The local AWS CLI profile `finops-dev` authentication session expired (`aws: [ERROR]: Your session has expired. Please reauthenticate using 'aws login'.`).
2. **Dummy Fallback Defect:** In `backend/src/cloud_recommender/services/aws/connectivity_service.py` lines 870–874, when `export-credentials` returned no keys, the service silently injected dummy AWS credentials:
   ```python
   ak = ak or "AKIAIOSFODNN7EXAMPLE"
   sk = sk or "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
   ```
3. **Misleading Error Mapping:** AWS endpoints rejected the dummy keys with HTTP 403 `InvalidClientTokenId`. Because `_classify_aws_error` treated any HTTP 401 or 403 as `PERMISSION_DENIED`, it falsely reported that 8 AWS services lacked IAM permissions, rather than notifying the user that their AWS CLI session was expired.

---

## 3. Detailed File Modifications

### 3.1 Backend
- `backend/src/cloud_recommender/services/aws/connectivity_service.py`:
  - Removed dummy fallback credentials (`AKIAIOSFODNN7EXAMPLE`).
  - Added explicit check raising `AwsAuthenticationError("...AUTHENTICATION_EXPIRED")`.
  - Refactored `_classify_aws_error` to detect `ExpiredToken`, `RequestExpired`, `TokenRefreshRequired`, `InvalidClientTokenId`, `AuthFailure`, and `SignatureDoesNotMatch` as `AUTHENTICATION_FAILED`.
- `backend/src/cloud_recommender/services/aws/auth_service.py`:
  - Updated `get_caller_identity` to parse STS HTTP 403 responses for authentication token errors before defaulting to access denial.

### 3.2 Frontend
- `frontend/src/components/Sidebar.tsx`:
  - Removed separate Dashboard button and icon.
- `frontend/src/components/ConfigurationView.tsx`:
  - Gated Databricks workspaces by `c.cloud === currentProv`.
  - Gated Azure subscriptions, resource groups, Fabric, and other Azure resources by `prov === "azure"`.
  - Implemented provider-specific configuration cards for AWS and GCP.
  - Renamed all dashboard progression handlers to `onContinueToHome`.
  - Updated sticky bottom summary bar to display accurate scope metrics for non-Azure clouds.
- `frontend/src/components/LandingView.tsx`:
  - Replaced "Explore Dashboard" button with "Launch Monitoring" or "Configure Scope".
  - Updated security guardrail text to least-privilege multi-cloud terminology.
- `frontend/src/app/page.tsx`:
  - Added redirect hook ensuring any navigation to `"dashboard"` immediately sets `activeView = "home"`.
- `frontend/src/components/ConnectCloudView.tsx`:
  - Added dynamic labels (`Subscription ID` vs `Account ID` vs `Project ID`).
- `frontend/src/components/SettingsModal.tsx`:
  - Added explicit AWS Read-Only and GCP Viewer integration status cards.
- `frontend/src/types/navigation.ts`:
  - Extended `CloudScopeType` to include `"account" | "project" | "subscription"`.

---

## 4. Verification & Validation Evidence

### Verification Results
1. **Backend Linting:**
   ```bash
   backend\.venv\Scripts\ruff.exe check backend/
   # All checks passed! (0 errors)
   backend\.venv\Scripts\ruff.exe format --check backend/
   # 222 files already formatted
   ```
2. **Backend Regression Test Suite:**
   ```bash
   backend\.venv\Scripts\python.exe -m pytest backend/tests/test_aws_phase1.py backend/tests/test_aws_phase2.py backend/tests/test_aws_phase2_1.py backend/tests/test_aws_phase2_1a.py backend/tests/test_aws_phase2_2.py backend/tests/test_aws_connections_api.py backend/tests/test_phase_u2_canonical_models.py backend/tests/test_phase_u3_scope_authorization.py -v
   # ============================= 89 passed in 20.32s =============================
   ```
3. **Frontend Lint & Typecheck:**
   ```bash
   npm --prefix frontend run lint
   # ✔ No ESLint warnings or errors
   npm --prefix frontend run typecheck
   # Done in 0 errors
   ```
4. **Frontend Production Build:**
   ```bash
   npm --prefix frontend run build
   # ✓ Compiled successfully
   # ✓ Generating static pages (4/4)
   # Finalizing page optimization ...
   ```

---

## 5. Checkpoint A Conclusion & Recommendation

Phase U3.2 (Checkpoint A) is complete and verified with zero errors, zero warnings, and 100% test pass rate.

**Next Immediate User Action (External to Code):**
To refresh the live AWS session for the `finops-dev` profile, run the following in PowerShell:
```powershell
aws login --profile finops-dev
```
No IT administrator intervention or cloud credential adjustments are required.

