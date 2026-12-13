# Phase D9.6.2D — AWS Compute, Storage, Lambda and Governance Integration Report

**Date:** 2026-12-04  
**Branch:** `feature/unified-multicloud-platform`  
**AWS Account:** `435305479688` (Connection ID: `061000b0-3641-4fb7-a3e7-5b26cb9fcdae`, Profile: `finops-dev`)  
**Verified Regions:** `us-east-1`, `eu-north-1`

---

## 1. Executive Summary

Phase D9.6.2D completed AWS EC2/EBS historical lifecycle separation, Lambda runtime lifecycle governance, S3 bucket inventory, and unified governance findings across the FinOps platform, preserving Phases D9.6.2A, D9.6.2B, and D9.6.2C.

Live verification against account `435305479688` via AWS CLI and `GET /api/v1/aws/compute-storage/intelligence` confirmed:
- **EC2 / EBS / Snapshots:** `0` current EC2 instances, `0` current EBS volumes, `0` owned snapshots in `us-east-1` & `eu-north-1`; `824` `AWS/EC2`, `775` `AWS/EBS`, and `0` `CWAgent` metric descriptors in `us-east-1` (`0` in `eu-north-1`), deduplicated into `135` historical metric-only / log-group signals without classifying them as active instances.
- **Lambda:** `8` functions in `us-east-1` (`0` in `eu-north-1`), all using deprecated `python3.8`, `128 MB` memory, `240s` or `900s` timeout, `0` `AWS/Lambda` metric descriptors, and CloudFormation stack ownership (`databricks-workspace-stack-*`, `databricks-s3-ingest-*`). Environment variables and source code are strictly excluded.
- **Historical Lambda Log Groups:** `14` `/aws/lambda/*` log groups in `us-east-1` (`0` in `eu-north-1`), all with indefinite retention (`retentionInDays=None`), distinguishing matched vs historical/possible orphan groups without modifying retention.
- **S3:** `23` buckets discovered globally with bucket region lookup, zero object listing or content retrieval.
- **Glue & Redshift Corrections Confirmed:** `aws glue get-job --job-name first_run --region eu-north-1` returned `EntityNotFoundException` (confirming `tpch` broken dependency); Redshift Serverless 7-day `GetMetricStatistics` confirmed descriptor availability (`9` descriptors incl. `ChargedSeconds`) with `0` recent datapoints (never rendered as zero spend or storage).

---

## 2. Consolidated Verification Table

| Layer | CLI Verification | SDK / API Verification | PostgreSQL Persistence | Automated Tests | Browser Acceptance |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **EC2 / EBS / CWAgent** | `0` EC2/EBS/snaps; `824` EC2 & `775` EBS descriptors (`us-east-1`) | `GET /api/v1/aws/compute-storage/intelligence?refresh=true` (`200 OK`) | `aws_historical_resource_signals` (`135` signals) | `test_phase_d9_6_2d_aws_compute_storage.py` (`4/4` passed) | Chrome CDP blocked by missing `DevToolsActivePort` (`next build` + `typecheck` + `lint` + `19/19` suites passed) |
| **Lambda & Runtime Lifecycle** | `8` functions (`python3.8`, `128 MB`), `14` log groups (`us-east-1`) | Allowlisted metadata (`200 OK`, zero env vars/code) | `aws_lambda_functions` (`8` rows) | `test_lambda_metadata_allowlisting_and_runtime_deprecation` | `AwsComputeStoragePanel.tsx` wired |
| **S3 Buckets** | `23` buckets (`list-buckets`) | Safe bucket inventory + region (`200 OK`) | `aws_s3_buckets` (`23` rows) | `test_read_only_enforcement_for_s3_ec2_and_lambda` | `AwsComputeStoragePanel.tsx` wired |
| **Glue (D9.6.2C)** | `4` jobs, `glue-visual-ETL` `NoSuchEntity`, `first_run` `EntityNotFoundException` | `GET /api/v1/aws/glue/intelligence` (`200 OK`, `jobs=4`, `findings=6`) | `aws_glue_jobs` (`4` rows) | `test_phase_d9_6_2c_aws_glue.py` (`4/4` passed) | `AwsGlueIntelligencePanel.tsx` wired |
| **Databases / Redshift (D9.6.2B)** | `default-workgroup` (`4 RPU`), `default-namespace`, `42` RPs, `9` CW descriptors | `GET /api/v1/aws/databases/intelligence` (`200 OK`, `0` 7d datapoints) | `aws_database_resources` & `aws_database_recovery_points` | `test_phase_d9_6_2b_aws_databases.py` (`4/4` passed) | `AwsDatabaseIntelligencePanel.tsx` wired |
| **Network / Logs / Bedrock (D9.6.2A)** | Verified in D9.6.2A | `GET /api/v1/aws/observability/cost-plan` (`200 OK`) | `aws_observability_metric_points`, `aws_cloudtrail_events` | `test_phase_d9_6_2a_aws_observability.py` (`6/6` passed) | `AwsNetworkObservabilityPanel.tsx` wired |

