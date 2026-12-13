# AWS Glue Workload Governance Report (Phase D9.6.2C)

**Account:** `435305479688` | **Regions:** `us-east-1`, `eu-north-1` | **Mode:** Strictly Read-Only Advisory

| Resource | Region | Category | Severity | Finding & Evidence | Advisory Guidance |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `glue-prac-etl-job-dev-1` | `us-east-1` | `missing_execution_role` | **High** | References `glue-visual-ETL` (`IAM NoSuchEntity` / `ROLE_NOT_FOUND`). | Verify intended IAM role ownership and update via approved IaC/change request. |
| `glue-prac-exe-snowflake-procd-python` | `us-east-1` | `missing_execution_role` | **High** | References `glue-visual-ETL` (`ROLE_NOT_FOUND`). | Same as above; job runs will fail immediately at launch. |
| `glue-prac-exe-snowflake-procd-python` | `us-east-1` | `credential_exposure` | **High** | Flagged sensitive `DefaultArguments` keys (values redacted): `--sfAccount`, `--sfPassword`, `--sfUser`. | Migrate credentials to AWS Secrets Manager and trigger owner-led rotation. |
| `glue-prac-write-to-snowflake` | `us-east-1` | `missing_execution_role` | **High** | References `glue-visual-ETL` (`ROLE_NOT_FOUND`). | Verify intended IAM role ownership and update via approved change request. |
| `glue-prac-write-to-snowflake` | `us-east-1` | `credential_exposure` | **High** | Flagged sensitive `DefaultArguments` keys (values redacted): `--sfAccount`, `--sfPassword`, `--sfUser`. | Migrate credentials to AWS Secrets Manager and trigger owner-led rotation. |
| `mck-src-landing-zone` | `us-east-1` | `missing_execution_role` | **High** | References `glue-visual-ETL` (`ROLE_NOT_FOUND`). | Verify intended IAM role ownership and update via approved change request. |
| `tpch` (workflow, CLI verified) | `eu-north-1` | `broken_workflow_dependency` | **Medium** | References `JOB:first_run`, which does not exist in `eu-north-1` (`jobs=0`). | Review workflow graph and decommission stale triggers or restore job via change control. |

