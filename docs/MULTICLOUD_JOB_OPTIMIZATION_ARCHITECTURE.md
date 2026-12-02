# Multi-Cloud Job & Workload Optimization Architecture (Phase D9)

> **Date:** 2 December 2026  
> **Repository:** `cloud-recommender-poc` (`feature/unified-multicloud-platform`)

---

## 1. Unified Domain & Provider Adapters

Phase D9 introduces a provider-independent workload optimization domain (`backend/src/cloud_recommender/schemas/workload_optimization.py` and `services/workload_optimization/adapters.py`) that normalizes workloads across:

- **Databricks (`aws_databricks`, `azure_databricks`, `gcp_databricks`):** Wraps existing D0–D8 persisted snapshots (`DatabricksJobSnapshotModel`, `DatabricksJobTaskModel`, `DatabricksJobRunModel`, `DatabricksSourceRecordModel`, `DatabricksCostAttributionModel`, `DatabricksComplexityAssessmentModel`, `DatabricksOptimizationRecommendationModel`).
- **Microsoft Azure (`azure`):** Adapters for Azure Data Factory pipelines, Azure Synapse pipelines, Azure Functions, Azure Automation jobs, and Azure Container Apps jobs.
- **Amazon Web Services (`aws`):** Adapters for AWS Glue jobs, AWS Lambda functions, AWS Step Functions, AWS Batch, and Amazon EMR workloads.
- **Google Cloud Platform (`gcp`):** Adapters for Cloud Dataflow, Dataproc jobs, Cloud Run jobs, Cloud Composer workflows, and Scheduled BigQuery workloads.

Unsupported capabilities are represented explicitly rather than coerced into misleading defaults. All adapters are strictly read-only and never execute workloads or mutate cloud IAM.

