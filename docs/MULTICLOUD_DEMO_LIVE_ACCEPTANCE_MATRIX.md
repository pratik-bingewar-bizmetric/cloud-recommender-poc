# Multi-Cloud Demo Live Acceptance Matrix (Phase D9.5.1)

**Date:** 2026-12-03  
**Branch:** `feature/unified-multicloud-platform`

| Capability | Provider / Scope | Classification | Evidence |
| :--- | :--- | :--- | :--- |
| AWS STS Account Validation | AWS (`435305479688` / `finops-dev`) | **WORKING_AND_LIVE_VERIFIED** | `POST /connections/validate` `200 OK`, `sts: connected` |
| AWS Cost Explorer Summary | AWS (`435305479688`) | **WORKING_AND_LIVE_VERIFIED** | `GET /aws/cost/summary` `200 OK` (`$5.96` MTD, `$62.36` prev) |
| AWS Resource Discovery & Monitoring | AWS (`435305479688` / `eu-north-1`) | **WORKING_AND_LIVE_VERIFIED** | `POST /monitoring/overview` `200 OK` (`44` real resources, `is_live: true`) |
| AWS Home KPI & Spend Distribution | Frontend (`LandingView.tsx`) | **IMPLEMENTED_AND_AUTOMATED_VERIFIED** | Wired to `getAwsCostSummary` & `getAwsResources`; `typecheck`/`lint`/`19 suites` pass |
| AWS Configuration & Status Badges | Frontend (`ConfigurationView.tsx`) | **IMPLEMENTED_AND_AUTOMATED_VERIFIED** | Humanized statuses + live resource list |
| Cloud Connection Management Responsive Grid | Frontend (`page.tsx`, `ConnectCloudView.tsx`) | **IMPLEMENTED_AND_AUTOMATED_VERIFIED** | `max-w-[1600px]`, `1/2/3/4` col responsive grid |
| AWS Databricks Jobs, Optimization & Owners | AWS Databricks (`2250283018608626`) | **WORKING_AND_LIVE_VERIFIED** | `9` jobs, `9/9` owners, `18` deterministic recs |
| AWS Databricks Warehouse & Cloud Isolation | Backend (`sql_client.py`, `billing_ingestion_service.py`) | **IMPLEMENTED_AND_AUTOMATED_VERIFIED** | Eliminated `05ed10a52697a344` and `cloud="azure"` leakage |
| Databricks System Tables Billing & Token Usage | AWS Databricks (`2250283018608626`) | **BLOCKED_BY_EXTERNAL_DEPENDENCY** | Requires explicit approval to start stopped SQL warehouse |
| Microsoft Entra SSO & Delegated Graph Mail | Settings / Access Requests | **IMPLEMENTED_AND_AUTOMATED_VERIFIED** | `4` OAuth/Graph unit tests pass; live SSO awaits IT App Registration |
| Azure & GCP Existing Flows | Azure / GCP | **IMPLEMENTED_AND_AUTOMATED_VERIFIED** | Regression suites (`34/34` backend, `19/19` frontend) pass |

