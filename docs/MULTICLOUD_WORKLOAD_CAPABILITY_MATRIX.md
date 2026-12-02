# Multi-Cloud Workload Capability Matrix (Phase D9)

> **Date:** 2 December 2026  
> **Live API Endpoint:** `GET /api/v1/workload-optimization/capabilities`

| Provider | Workload Type | Discovery | Execution History | Source Code | Compute Metrics | Cost Attribution | Permission Inspection & Access Requests |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **AWS Databricks** | `databricks_job` | Supported & live verified | Supported & live verified | Partially supported (2/20 tasks) | Supported & live verified | Access restricted (`system.*` grants) | Implemented & automated verified |
| **Azure Databricks** | `databricks_job` | Implemented & automated verified | Implemented & automated verified | Implemented & automated verified | Implemented & automated verified | Blocked by external dependency | Implemented & automated verified |
| **GCP Databricks** | `databricks_job` | Partially supported | Partially supported | Partially supported | Partially supported | Not yet verified | Implemented & automated verified |
| **Microsoft Azure** | ADF, Synapse, Functions, Automation, Container Apps Jobs | Implemented & automated verified | Partially supported | Unsupported / Access restricted | Partially supported | Partially supported | Implemented & automated verified |
| **AWS** | Lambda, Glue, Step Functions, Batch, EMR | Supported & live verified (Lambda) | Partially supported | Access restricted | Supported & live verified (Lambda) | Partially supported | Implemented & automated verified |
| **GCP** | Dataflow, Dataproc, Cloud Run Jobs, Composer, Scheduled BigQuery | Implemented & automated verified | Partially supported | Unsupported / Access restricted | Partially supported | Blocked by external dependency (unbilled) | Implemented & automated verified |

