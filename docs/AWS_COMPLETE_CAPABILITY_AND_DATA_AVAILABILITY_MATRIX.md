# AWS Complete Capability and Data Availability Matrix (D9.6.2A–D9.6.2E)

**Account:** `435305479688` | **Connection:** `061000b0-3641-4fb7-a3e7-5b26cb9fcdae` | **Regions:** `us-east-1`, `eu-north-1`

| Capability | CLI Verification | SDK / Live API Verification | DB Persistence | Automated Test | Browser Acceptance | External Blocker | Security & Cost Approval |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Network (NAT, PrivateLink, Flow Logs)** | Verified | `200 OK` (`nats=1`, `vpces=2`, `flowLogs=1`) | `aws_observability_metric_points` | `6/6` passed (`D9.6.2A`) | `AwsNetworkObservabilityPanel` wired; CDP blocked | `DevToolsActivePort` | Read-only allowlisted; `refresh=false` cache-first |
| **CloudWatch Logs & CloudTrail** | Verified (`3` reject streams) | `200 OK` (`groups=25`, `events=50`) | `aws_cloudtrail_events` | `6/6` passed (`D9.6.2A`) | Log Explorer wired; CDP blocked | `DevToolsActivePort` | Secret/prompt redaction; no Logs Insights auto-run |
| **Bedrock Observability** | Verified (`eu-north-1`, `0` metrics) | `200 OK` (`configured=True`, `usageObserved=False`) | Metadata only | `6/6` passed (`D9.6.2A`) | `SectionTokenEconomics` wired; CDP blocked | `DevToolsActivePort` | Zero prompts/responses stored; no model invocations |
| **Databases & Redshift Serverless** | Verified (`default-workgroup`, `41`–`42` RPs, `MemoryDB=0`) | `200 OK` (`wgs=1`, `rps=41`, `restrictions=[]`) | `aws_database_resources`, `aws_database_recovery_points` | `4/4` passed (`D9.6.2B`) | `AwsDatabaseIntelligencePanel` wired; CDP blocked | `DevToolsActivePort` | `include_metrics=false` approval gate; zero SQL |
| **AWS Glue & Workflow DAGs** | Verified (`4` jobs, `glue-visual-ETL` missing, `tpch`->`first_run`) | `200 OK` (`jobs=4`, `triggers=10`, `findings=6`) | `aws_glue_jobs`, `aws_glue_job_runs`, `aws_glue_workflows` | `4/4` passed (`D9.6.2C`) | `AwsGlueIntelligencePanel` wired; CDP blocked | `DevToolsActivePort` | Credential values redacted at SDK boundary |
| **EC2/EBS Historical & Lambda Lifecycle** | Verified (`0` EC2/EBS, `8` `python3.8` Lambdas, `8` missing roles, `14` LGs) | `200 OK` (`lambdas=8`, `missingRoleLambdas=8`, `findings=6`) | `aws_lambda_functions`, `aws_historical_resource_signals` | `4/4` passed (`D9.6.2D`) + `16/16` (`D9.6.2D.1`) | `AwsComputeStoragePanel` wired; CDP blocked | `DevToolsActivePort` | Zero env vars/code stored; zero invocations |
| **S3 & CloudFormation Stacks** | Verified (`23` buckets, `data-demo` PAB disabled, `7` stacks, `0dade` `DELETE_FAILED`) | `200 OK` (`cfnStacks=7`, `dataDemoExposure=PUBLIC_ACCESS_BLOCK_DISABLED_PRIVATE_ACL`) | `aws_s3_buckets` | `16/16` passed (`D9.6.2D.1`) | `AwsComputeStoragePanel` wired; CDP blocked | `DevToolsActivePort` | Zero object listing/contents; zero stack mutations |

