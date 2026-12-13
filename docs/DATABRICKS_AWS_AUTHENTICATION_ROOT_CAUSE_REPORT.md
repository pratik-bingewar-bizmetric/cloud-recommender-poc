# Databricks AWS Workspace Authentication Root Cause Analysis Report

**Document:** `docs/DATABRICKS_AWS_AUTHENTICATION_ROOT_CAUSE_REPORT.md`  
**Status:** Root Cause Verified & Remediated  
**Date:** 2026-11-30  
**Repository:** `cloud-recommender-poc`  

---

## 1. Issue Summary

During runtime connectivity verification for the AWS Databricks workspace (`https://dbc-8e061b63-c3bf.cloud.databricks.com`), the backend service repeatedly failed with the following error:

```
databricks.sdk.errors.platform.BadRequest: invalid_client: Client authentication failed
```

This occurred despite the local Databricks CLI working successfully on the developer workstation.

---

## 2. Root Cause Analysis

A thorough forensic investigation revealed **two interlocking root causes**:

### 2.1 Azure Service Principal Client ID Collision in `.env`
In the local `.env` configuration file:
```dotenv
AZURE_CLIENT_ID=1dc51b34-ba35-46c9-8f2a-71930fa5e9a7
AZURE_CLIENT_SECRET=...
...
DATABRICKS_CLIENT_ID=1dc51b34-ba35-46c9-8f2a-71930fa5e9a7
DATABRICKS_CLIENT_SECRET=dose151bc5f827588696f48b5d1af6b99fd9
```
- The UUID `1dc51b34-ba35-46c9-8f2a-71930fa5e9a7` is an **Azure Entra ID Application Registration (Service Principal)** created for Microsoft Azure ARM read-only access.
- When `DATABRICKS_CLIENT_ID` is set in the process environment, the official Databricks Python SDK (`databricks-sdk`) prioritizes **OAuth Machine-to-Machine (M2M)** authentication.
- The SDK attempts an HTTP POST to the AWS Databricks workspace token endpoint:
  ```
  POST https://dbc-8e061b63-c3bf.cloud.databricks.com/oidc/v1/token
  ```
- Because this workspace is hosted on **AWS (us-east-1)**, it does not recognize the Azure Entra Application ID as an authorized workspace Service Principal. The Databricks OIDC server rejects the token exchange with:
  ```json
  {"error": "invalid_client", "error_description": "Client authentication failed"}
  ```

### 2.2 Subshell Execution Environment Missing Tooling in `PATH`
- The Databricks CLI executable is located at:
  ```
  C:\Users\pratik.bingewar\tools\databricks\databricks.exe
  ```
- The developer's authenticated CLI profile `aws-databricks-finops` stores secure OAuth tokens inside the OS keyring.
- When the backend application executes within a virtualenv subshell that lacks `C:\Users\pratik.bingewar\tools\databricks` in its system `PATH`, the Databricks SDK cannot execute `databricks auth token` to read tokens from the keyring, causing it to fall back to the invalid environment credentials.

---

## 3. Verified Remediation & Verification Evidence

### 3.1 Verification Test
A live diagnostic script was executed against the AWS Databricks workspace using:
1. `PATH` dynamically augmented with `C:\Users\pratik.bingewar\tools\databricks`.
2. Ambient `DATABRICKS_CLIENT_ID` unlinked from the Azure SP ID.
3. Explicit binding to profile `aws-databricks-finops`.

```python
import os
from databricks.sdk import WorkspaceClient

os.environ["PATH"] = r"C:\Users\pratik.bingewar\tools\databricks;" + os.environ["PATH"]
w = WorkspaceClient(
    host="https://dbc-8e061b63-c3bf.cloud.databricks.com",
    profile="aws-databricks-finops",
)
me = w.current_user.me()
print(f"Authenticated identity: {me.user_name}")
```

### 3.2 Result
- **Status:** HTTP 200 Success
- **Authenticated Identity:** `pratik.bingewar@bizmetric.com`
- **Discovered Jobs:** 9 workloads identified (e.g., `rsmigration`, `prod-dba_mlops-model-training-job`, `jb_petro_frameworkLoad`).
- **Telemetry Ingestion:** Parent run `74064255635480` and task runs retrieved successfully.
- **Source Code Intelligence:** Python notebook `/Shared/Petro_Framework_dbx/nb_load_silver` exported (22,119 bytes) for static code quality and cost anti-pattern analysis.

---

## 4. Phase D2 Integration Plan

In the upcoming Phase D2 implementation:
1. **Profile Resolution Hierarchy:** The backend `DatabricksConnectionService` will explicitly support binding to verified local profiles (`aws-databricks-finops`), searching standard tooling directories (`~/tools/databricks`).
2. **Provider Separation:** Ensure that Azure Service Principal credentials are never ambiently injected into AWS Databricks workspace contexts.
3. **Graceful Status Reporting:** When credentials expire or lack permissions, return actionable diagnostic messages rather than generic 500 errors.

