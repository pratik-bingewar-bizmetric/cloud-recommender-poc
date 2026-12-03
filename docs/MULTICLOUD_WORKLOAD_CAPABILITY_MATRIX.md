# Multi-Cloud Workload Capability Matrix (Phase D9)

> **Date:** 2 December 2026  
> **Live API Endpoint:** `GET /api/v1/workload-optimization/capabilities`

| Provider | Workload Type | Discovery | Execution History | Source Code | Compute Metrics | Cost Attribution | Permission Inspection & Access Requests |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **AWS Databricks** | `databricks_job` | Working & live verified (`9` jobs, `20` tasks) | Implemented & automated verified (`execution_history` unavailable for `jb_petro_frameworkLoad`) | Partially supported (`SOURCE_ACCESSIBLE: 3` [2 job-associated + 1 standalone], `SOURCE_NOT_FOUND: 15`, `SOURCE_TYPE_UNSUPPORTED: 3`) | Working & live verified (`21` snapshots) | Access restricted (`system.*` grants) | Working & live verified (API); `NOT_YET_VERIFIED` (browser UI) |
| **Azure Databricks** | `databricks_job` | Implemented & automated verified | Implemented & automated verified | Implemented & automated verified | Implemented & automated verified | Blocked by external dependency | Implemented & automated verified |
| **GCP Databricks** | `databricks_job` | Partially supported | Partially supported | Partially supported | Partially supported | Not yet verified | Implemented & automated verified |
| **Microsoft Azure** | ADF, Synapse, Functions, Automation, Container Apps Jobs | Implemented & automated verified | Partially supported | Unsupported / Access restricted | Partially supported | Partially supported | Implemented & automated verified |
| **AWS** | Lambda, Glue, Step Functions, Batch, EMR | Working & live verified (`8` `python3.8` Lambdas, `4` Glue jobs in `us-east-1`, `10` triggers) | Working & live verified (`EMPTY_RETAINED_HISTORY` handled cleanly) | Access restricted (env vars/code excluded; Glue secret keys redacted) | Working & live verified (`0` `AWS/Lambda` descriptors; Glue type-specific capabilities) | Approval required (`billed_attribution_available=false` without Cost Explorer approval) | Working & live verified (`iam:GetRole` `ROLE_NOT_FOUND` on `8` Lambdas & `4` Glue jobs, S3 `data-demo` & CFN `0dade` findings) |
| **GCP** | Dataflow, Dataproc, Cloud Run Jobs, Composer, Scheduled BigQuery | Implemented & automated verified | Partially supported | Unsupported / Access restricted | Partially supported | Blocked by external dependency (unbilled) | Implemented & automated verified |

