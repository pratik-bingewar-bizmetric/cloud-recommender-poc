# Phase D9.6.2C — AWS Glue Workload Intelligence, Governance and Optimization Report

**Date:** 2026-12-04  
**Branch:** `feature/unified-multicloud-platform`  
**AWS Account:** `435305479688` (Connection ID: `061000b0-3641-4fb7-a3e7-5b26cb9fcdae`, Profile: `finops-dev`)  
**Verified Regions:** `us-east-1`, `eu-north-1`

---

## 1. Executive Summary

Phase D9.6.2C integrated read-only AWS Glue workload discovery, job run history inspection, IAM execution role governance, credential parameter redaction, workflow DAG validation, deterministic job-type-aware optimization, and PostgreSQL persistence into the FinOps platform.

Live verification against account `435305479688` via AWS CLI and `GET /api/v1/aws/glue/intelligence` confirmed:
- **4** Glue jobs in `us-east-1` (`0` in `eu-north-1`):
  - `glue-prac-etl-job-dev-1` (`glueetl` / Spark, Glue `4.0`, `G.1X` x `2`)
  - `glue-prac-exe-snowflake-procd-python` (`pythonshell`, Glue `3.0`, `0.0625` DPU)
  - `glue-prac-write-to-snowflake` (`glueetl` / Spark, Glue `3.0`, `G.1X` x `2`)
  - `mck-src-landing-zone` (`glueetl` / Spark, Glue `4.0`, `G.1X` x `2`)
- **Execution Role Governance:** All 4 jobs reference `arn:aws:iam::435305479688:role/glue-visual-ETL`, which returned `IAM NoSuchEntity` (`ROLE_NOT_FOUND`).
- **Credential Exposure Detection:** Both `glue-prac-exe-snowflake-procd-python` and `glue-prac-write-to-snowflake` contain `--sfAccount`, `--sfPassword`, and `--sfUser` in `DefaultArguments`. Values are strictly redacted at the SDK adapter boundary and never persisted, logged, returned, or sent to any LLM.
- **Workflows & Triggers:** `10` triggers discovered across `us-east-1` & `eu-north-1`; live CLI confirmed `glue-prac-wf-dev-1` (`us-east-1`) and `abc`, `tpch` (`eu-north-1`, where `tpch` references missing job `first_run`).

---

## 2. Implemented Architecture

- **Migration & ORM Models:** `backend/alembic/versions/2026_12_03_0014_aws_glue_intelligence.py` (`aws_glue_jobs`, `aws_glue_job_runs`, `aws_glue_workflows` in `models.py`).
- **Schemas & Service:** `backend/src/cloud_recommender/schemas/aws_glue.py` and `backend/src/cloud_recommender/services/aws/glue_service.py` (`AwsGlueIntelligenceService`, `sanitize_glue_arguments`).
- **Allowlist & API:** Added read-only `glue:*` and `iam:GetRole` actions in `operation_validator.py` and `GET /api/v1/aws/glue/intelligence` in `aws.py`.
- **Frontend UI:** `frontend/src/types/awsGlue.ts`, `getAwsGlueIntelligence` in `api.ts`, and `AwsGlueIntelligencePanel.tsx` mounted in `SectionCentralizedMonitoring.tsx`.

---

## 3. Verification Results

| Check | Result | Notes |
| :--- | :--- | :--- |
| `alembic upgrade head` | **PASSED** | Revision `2026_12_03_0014` active |
| `pytest tests/test_phase_d9_6_2c_aws_glue.py tests/test_phase_d9_6_2b_aws_databases.py tests/test_phase_d9_6_2a_aws_observability.py -v` | **PASSED (14/14)** | Redaction, allowlist mutation rejection, role/workflow governance, Python Shell vs Spark capabilities, regional & tenant isolation |
| `ruff check` & `mypy` (D9.6.2C backend modules) | **PASSED** | `All checks passed!`, `Success: no issues found in 3 source files` |
| `npm --prefix frontend run typecheck`, `lint`, `test`, `build` | **PASSED** | `tsc --noEmit` (0), `next lint` (0), `19/19` test suites, `next build` (`NEXT_DIST_DIR=.next_verify`) |
| Live `GET /api/v1/aws/glue/intelligence?refresh=true` & `refresh=false` | **PASSED (200 OK)** | `jobs=4`, `triggers=10`, `findings=6`, `recs=5`, `normalized=4`, and `persisted_cache` (`jobs=4`) |

