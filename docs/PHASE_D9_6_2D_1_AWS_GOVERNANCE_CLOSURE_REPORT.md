# Phase D9.6.2D.1 — AWS Governance Closure Report

**Date:** 2026-12-04  
**Account:** `435305479688` | **Connection:** `061000b0-3641-4fb7-a3e7-5b26cb9fcdae` | **Regions:** `us-east-1`, `eu-north-1`

---

## 1. Closed Integration Gaps

1. **MemoryDB Endpoint Fix:** Updated `AwsDatabaseIntelligenceService._post_json_target` to target `https://memory-db.{region}.amazonaws.com/` while signing with `service="memorydb"`, and added `"memory-db"` mapping in `operation_validator.py`. Live `GET /api/v1/aws/databases/intelligence?refresh=true` now completes with **`restrictions=[]`** (`wgs=1`, `rps=41`).
2. **D9.6.2A Live Observability Restored:** Retested all D9.6.2A endpoints with active `finops-dev` auth: `/network` (`nats=1`, `vpces=2`, `flowLogs=1`, `recs=3`), `/logs` (`groups=25`), `/cloudtrail` (`events=50`), `/bedrock` (`configured=True`, `logGroup=/aws/bedrock/finops-telemetry`, `usageObserved=False`), `/cost-plan` (`200 OK`).
3. **Strict Read-Only Allowlist Audit:** Verified zero wildcard `*` entries in `APPROVED_AWS_READ_ONLY_ACTIONS`; added explicit `s3:GetBucketOwnershipControls`, `s3:GetBucketAcl`, `s3:GetBucketPolicyStatus`, `cloudformation:DescribeStacks`, `DescribeStackResources`, `DescribeStackEvents`; verified `14/14` prohibited mutations rejected with `PermissionError`.
4. **Lambda Execution Role Closure:** Verified via `iam:GetRole` that all `8` `python3.8` Lambda functions in `us-east-1` reference missing IAM execution roles (`ROLE_NOT_FOUND`), emitting `gov-lambda-missing-execution-roles` (`high`).
5. **CloudFormation Stack Governance & `0dade` Investigation:** Verified all `7` stacks (`4 CREATE_COMPLETE`, `2 ROLLBACK_COMPLETE`, `1 DELETE_FAILED`, all `DriftInformation=NOT_CHECKED` — never fabricated as `DRIFTED`). Verified `databricks-workspace-stack-0dade` failed on `workspaceS3Bucket` (`databricks-workspace-stack-0dade-bucket`) due to HTTP `409`: `"The bucket you tried to delete is not empty"`.
6. **S3 `data-demo` Public Access Governance:** Verified all `4` bucket-level `BlockPublicAccess` flags are `false`, while `ObjectOwnership=BucketOwnerEnforced`, ACL has `CanonicalUser` only, and `NoSuchBucketPolicy` (`PUBLIC_ACCESS_BLOCK_DISABLED_PRIVATE_ACL` — distinguished from confirmed public exposure).
7. **VPC Flow Logs & Bedrock Metadata:** Verified `/aws/vpc/finops-flow-logs` (`fl-0f964ecd6aaa296b4`) has 3 `eni-*-reject` streams in `us-east-1`, and `/aws/bedrock/finops-telemetry` in `eu-north-1` has `AWS/Bedrock=0` and `AWS/BedrockMantle=0` metrics.

