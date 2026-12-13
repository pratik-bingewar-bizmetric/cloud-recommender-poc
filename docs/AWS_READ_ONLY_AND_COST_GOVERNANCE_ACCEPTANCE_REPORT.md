# AWS Read-Only and Cost Governance Acceptance Report

**Date:** 2026-12-04  
**Account:** `435305479688` | **Validator:** `backend/src/cloud_recommender/services/aws/operation_validator.py`

---

## 1. Strict Read-Only Operation Audit

1. **Zero Wildcards:** Verified programmatically in `test_no_wildcard_actions_in_allowlist_and_memorydb_endpoint_valid` that `APPROVED_AWS_READ_ONLY_ACTIONS` contains **zero** `*` wildcard strings.
2. **Explicit Read-Only Additions:** Added explicit actions for `memorydb:DescribeClusters`, `s3:GetBucketOwnershipControls`, `s3:GetBucketAcl`, `s3:GetBucketPolicyStatus`, `cloudformation:DescribeStacks`, `cloudformation:DescribeStackResources`, and `cloudformation:DescribeStackEvents`.
3. **Prohibited Mutations Verified (`14/14` Rejected with `PermissionError`):**
   - `glue:StartJobRun`, `glue:UpdateJob`
   - `lambda:InvokeFunction`, `lambda:UpdateFunctionConfiguration`
   - `iam:CreateRole`
   - `logs:DeleteLogGroup`, `logs:PutRetentionPolicy`
   - `ec2:RunInstances`, `ec2:CreateFlowLogs`
   - `cloudformation:UpdateStack`, `cloudformation:DeleteStack`
   - `s3:PutBucketPolicy`, `s3:DeleteBucket`
   - `redshift-serverless:UpdateWorkgroup`

---

## 2. Cost Governance & Cache-First Controls

- **`refresh=false` Default:** All D9.6.2A–D endpoints (`/observability/*`, `/databases/intelligence`, `/glue/intelligence`, `/compute-storage/intelligence`) default to `refresh=false`, serving PostgreSQL persisted cache with zero chargeable AWS calls on page load.
- **Explicit Metric Approval (`include_metrics=false`):** Redshift Serverless `GetMetricStatistics` datapoints are gated behind explicit `include_metrics=true` approval (`APPROVAL_REQUIRED` otherwise).
- **No Unapproved Cost Explorer / Logs Insights:** Live Cost Explorer and CloudWatch Logs Insights are never triggered automatically on page load.
- **Bounded Cost Plans:** `GET /api/v1/aws/observability/cost-plan` returns explicit max request counts and AWS Free Tier estimates before refresh.

