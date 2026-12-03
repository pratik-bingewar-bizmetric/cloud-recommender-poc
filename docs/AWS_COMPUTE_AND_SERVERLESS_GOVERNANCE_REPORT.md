# AWS Compute and Serverless Governance Report (Phase D9.6.2D)

**Account:** `435305479688` | **Regions:** `us-east-1`, `eu-north-1` | **Mode:** Strictly Read-Only Advisory

| Finding ID | Category Type | Severity | Service / Scope | Evidence | Recommendation & Prerequisites |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `gov-lambda-deprecated-python38` | `technical_risk` | **High** | `lambda` (`8` functions, `us-east-1`) | All `8` Lambda functions use deprecated `python3.8` (deprecated `2024-10-14`, updates blocked `2025-02-28`). | Plan upgrade to `python3.12` via owning CloudFormation stacks (`databricks-workspace-stack-*`, `databricks-s3-ingest-*`); do not manually patch IaC-managed functions. |
| `gov-logs-lambda-indefinite-retention` | `cost_opportunity` | **Low** | `cloudwatch_logs` (`14` `/aws/lambda/*` groups, `us-east-1`) | All `14` Lambda log groups have `retentionInDays=None` (indefinite retention), including historical groups without a current matching function. | Confirm audit/compliance requirements with resource owners before setting finite retention. |
| `gov-cwagent-unavailable` | `operational_info` | **Info** | `ec2` (`us-east-1`, `eu-north-1`) | `0` `CWAgent` metric descriptors; OS memory/disk metrics unavailable (`0` active EC2 instances). | Advisory only; deploy CloudWatch Agent if EC2 workloads are provisioned later. |

