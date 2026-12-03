# Universal Request Access Coverage Matrix (Phase D9.3)

**Date:** 2026-12-02  
**Reusable Components:** `RequestAccessButton.tsx`, `RequestAllMissingPermissionsButton`, `MultiCloudAccessPanel.tsx`

---

| Platform | Resource / Capability | UI Integration Point | Availability Rule | Status |
| :--- | :--- | :--- | :--- | :--- |
| **Databricks** | Jobs, Tasks, Notebook Source, Repos, Compute Metrics, Execution History, Billing/Cost (`system.*`), Unity Catalog | `DatabricksJobDetailsModal.tsx` | One-click `Request Access` + `Request All Missing Permissions` for `ACCESS_DENIED` / `AUTHENTICATION_REQUIRED`; diagnostic badge for `SOURCE_NOT_FOUND` / `SOURCE_TYPE_UNSUPPORTED` | **Implemented & Automated Verified** |
| **AWS** | Lambda, Glue, Step Functions, Batch, EMR, EC2/S3, CloudWatch & Cost Explorer | `AwsResourceDiscoveryView.tsx` (`MultiCloudAccessPanel`) | Driven by `listNormalizedWorkloads` + `getWorkloadPermissions`; `Resolve Owner` when owner unresolved | **Implemented & Automated Verified** |
| **Microsoft Azure** | Resources, Resource Groups, ADF, Synapse, Functions, Automation, Container Apps Jobs, Monitoring & Cost | `SectionCloudScopeInventory.tsx` (`MultiCloudAccessPanel`) | Driven by `listNormalizedWorkloads` + `getWorkloadPermissions` | **Implemented & Automated Verified** |
| **Google Cloud** | Dataflow, Dataproc, Cloud Run Jobs, Cloud Composer, Scheduled BigQuery, Monitoring & Billing | `SectionCloudScopeInventory.tsx` (`MultiCloudAccessPanel`) | Driven by `listNormalizedWorkloads` + `getWorkloadPermissions`; unbilled/disabled APIs show diagnostic status | **Implemented & Automated Verified** |
| **Access Request Center** | All persisted requests across providers | `AccessRequestCenterView.tsx` | Displays Sender, Recipient, Email Status (`MOCK_SIMULATED` / `ACCEPTED_BY_MAIL_SERVICE`), `Retry Email`, `Send Reminder`, `Recheck Access`, `Cancel Request` | **Implemented & Automated Verified** |

