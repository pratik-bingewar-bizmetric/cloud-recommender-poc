# AWS API Operation & Financial Cost Audit

**Document:** `docs/AWS_API_OPERATION_AND_COST_AUDIT.md`  
**Status:** Approved & Enforced  
**Date:** 2026-11-30  
**Repository:** `cloud-recommender-poc`  

---

## 1. Executive Summary & Zero-Execution Policy

The Cloud Recommender platform enforces a strict **zero-execution and read-only boundary** across all Amazon Web Services (AWS) operations. Under no circumstances does the application create, modify, start, stop, or delete customer infrastructure.

This audit catalogues every AWS API operation invoked by the system, provides their respective provider billing impact, explains the caching mechanisms that prevent runaway API fees, and confirms compliance with least-privilege security.

---

## 2. Inventory of AWS API Operations & Billing Impact

| AWS Service | API Operation | Purpose | Read-Only IAM Permission | AWS Billing Impact | In-Memory Cache TTL |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **AWS STS** | `GetCallerIdentity` | Validates AWS identity, caller ARN, and 12-digit account ID. | `sts:GetCallerIdentity` | **$0.00 (Free)** | 5 minutes |
| **AWS IAM** | `ListRoles`<br>`GetRole` | Inspects role policies for least-privilege compliance. | `iam:ListRoles`<br>`iam:GetRole` | **$0.00 (Free)** | 5 minutes |
| **Amazon EC2** | `DescribeInstances`<br>`DescribeVolumes`<br>`DescribeAddresses` | Discovers virtual machines, block storage, and Elastic IP allocations for waste analysis. | `ec2:DescribeInstances`<br>`ec2:DescribeVolumes`<br>`ec2:DescribeAddresses` | **$0.00 (Free)** | 5 minutes |
| **Amazon S3** | `ListBuckets`<br>`GetPublicAccessBlock`<br>`GetBucketPolicyStatus` | Discovers object storage buckets and checks for public exposure vulnerabilities. | `s3:ListAllMyBuckets`<br>`s3:GetAccountPublicAccessBlock`<br>`s3:GetBucketPolicyStatus` | Tier 2 Request Rates:<br>**~$0.0004 / 1,000 requests** | 5 minutes |
| **Amazon RDS** | `DescribeDBInstances` | Discovers relational database topology, backup retention, and multi-AZ configuration. | `rds:DescribeDBInstances` | **$0.00 (Free)** | 5 minutes |
| **AWS Lambda** | `ListFunctions` | Discovers serverless functions and runtime environments. | `lambda:ListFunctions` | **$0.00 (Free)** | 5 minutes |
| **Amazon ECS** | `ListClusters`<br>`ListServices` | Discovers containerized workloads. | `ecs:ListClusters`<br>`ecs:ListServices` | **$0.00 (Free)** | 5 minutes |
| **Amazon EKS** | `ListClusters` | Discovers managed Kubernetes control planes. | `eks:ListClusters` | **$0.00 (Free)** | 5 minutes |
| **Amazon CloudWatch** | `GetMetricData`<br>`DescribeAlarms` | Retrieves utilization metrics (CPU, disk, network) and active threshold alarms. | `cloudwatch:GetMetricData`<br>`cloudwatch:DescribeAlarms` | **$0.01 per 1,000 metrics** requested | 5 minutes |
| **AWS Cost Explorer** | `GetCostAndUsage` | Ingests unblended daily/monthly historical billed costs (when authorized). | `ce:GetCostAndUsage` | **$0.01 per request** | 15 minutes |
| **AWS Price List API** | `GetProducts` | Queries official public pricing catalog rates for compute and storage SKUs. | None (Public endpoint) | **$0.00 (Free)** | 24 hours (Local Disk + Memory) |

---

## 3. Financial Guardrails & Throttling Protections

1. **Deterministic Cache & Request Coalescing:**
   - All discovery and monitoring queries are cached with a minimum TTL of 5 minutes (and 15 minutes for Cost Explorer).
   - Identical queries within the TTL window are served entirely from in-memory cache without hitting AWS API endpoints.
2. **Graceful Fallback on Throttling (HTTP 429 / RequestLimitExceeded):**
   - The SigV4 HTTP client employs exponential backoff with jitter (initial backoff: 200ms, max retries: 3).
   - If throttling persists or AWS permissions are restricted, the service falls back immediately to verified reference benchmarks without cascading errors.
3. **Bounded Page Limits:**
   - Discovery operations enforce strict pagination safety caps (max 100 items per API call, max 5 pages per resource type).
   - Eliminates unbounded pagination loops that could inflate request counts on large enterprise AWS environments.
4. **Public Pricing Catalog Fallback:**
   - AWS pricing calculations prioritize offline cached datasets (`data/pricing/aws/`). Live `GetProducts` queries are only triggered on cache misses and are cached locally for 24 hours.

---

## 4. Security & Compliance Verification

- **Least Privilege:** Required roles are strictly limited to `arn:aws:iam::aws:policy/ReadOnlyAccess` or granular reader policies.
- **Credential Sanitization:** All access tokens, secret keys, session tokens, and SigV4 signatures are automatically redacted before logging or returning telemetry responses.
- **Zero Mutating Operations:** The codebase contains zero calls to `RunInstances`, `TerminateInstances`, `ModifyDBInstance`, `DeleteBucket`, or any state-altering AWS action.

