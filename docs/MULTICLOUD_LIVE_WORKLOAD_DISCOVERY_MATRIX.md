# Multi-Cloud Live Workload Discovery & Acceptance Matrix (Phase D9.2)

> **Date:** 2 December 2026

| Provider | Workload Type | Connection | Discovered | Normalized | Metadata | Source | History | Compute | Owners Resolved | Missing Perm Findings | Det. Recs | Classification |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **AWS Databricks** | `databricks_job` | `databricks-finops-dev` (`2250283018608626`) | 9 | 9 | Available | Partial (1/9 jobs `ACCESS_GRANTED`, 1 `SOURCE_TYPE_UNSUPPORTED`, 7 `SOURCE_NOT_FOUND`) | Partial (1/9 `AVAILABLE`, 8 `EMPTY_CONFIRMED`) | Available (21 snapshots) | 9/9 | 9 (`cost_attribution` system tables) | 18 | **WORKING_AND_LIVE_VERIFIED** (API); **NOT_YET_VERIFIED** (authenticated workspace browser drill-down) |
| **Azure Databricks** | `databricks_job` | `databricks-azure-dev` (`642006393507276`), `databricks-azure-prod` | 0 | 0 | Blocked | Blocked | Blocked | Blocked | 0 | N/A | 0 | **BLOCKED_BY_EXTERNAL_DEPENDENCY** (SP workspace assignment / Entra secret) |
| **GCP Databricks** | `databricks_job` | Not configured | 0 | 0 | N/A | N/A | N/A | N/A | 0 | N/A | 0 | **NOT_YET_VERIFIED** |
| **AWS** | Lambda, Glue, Step Functions, Batch, EMR | `Bizmetric AWS` (`061000b0-...`, `435305479688`) | 0 in `ingestion_runs` | 0 | Adapter ready | Adapter ready | Adapter ready | Adapter ready | 0 | N/A | 0 | **IMPLEMENTED_AND_AUTOMATED_VERIFIED** (`NO_WORKLOADS_DISCOVERED` in `ingestion_runs`) |
| **Microsoft Azure** | ADF, Synapse, Functions, Automation, Container Apps | `Azure subscription 1` (`azure-f718c261`), `Microsoft Azure India` | 0 in `ingestion_runs` | 0 | Adapter ready | Unsupported / Restricted | Adapter ready | Adapter ready | 0 | N/A | 0 | **IMPLEMENTED_AND_AUTOMATED_VERIFIED** (`NO_WORKLOADS_DISCOVERED` in `ingestion_runs`) |
| **Google Cloud** | Dataflow, Dataproc, Cloud Run, Composer, BigQuery | `cloud-recommender-pricing-dev`, `My First Project`, `Smart Expense` | 0 compute/ETL | 0 | Adapter ready | Adapter ready | Adapter ready | Adapter ready | 0 | N/A | 0 | **BLOCKED_BY_EXTERNAL_DEPENDENCY** (unbilled project / Compute Engine disabled) |

