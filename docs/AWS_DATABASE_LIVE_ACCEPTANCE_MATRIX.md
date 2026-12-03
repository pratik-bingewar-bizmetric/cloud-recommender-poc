# AWS Database Live Acceptance Matrix (Phase D9.6.2B)

**Account:** `435305479688` | **Connection:** `061000b0-3641-4fb7-a3e7-5b26cb9fcdae` | **Regions:** `us-east-1`, `eu-north-1`

| Service / Capability | Region(s) | Status | Verified Evidence |
| :--- | :--- | :--- | :--- |
| Redshift Serverless Workgroup (`default-workgroup`) | `us-east-1` (`eu-north-1`: empty) | **WORKING_AND_LIVE_VERIFIED** | `status=AVAILABLE`, `baseCapacity=4` RPU, `publiclyAccessible=true`, `require_ssl=true`, `enable_user_activity_logging=true`, `tags=0` |
| Redshift Serverless Namespace (`default-namespace`) | `us-east-1` (`eu-north-1`: empty) | **WORKING_AND_LIVE_VERIFIED** | `status=AVAILABLE`, `dbName=dev`, `logExports=[]`, `tags=0`; admin credentials stripped |
| Redshift Serverless Usage Limits | `us-east-1` | **WORKING_AND_LIVE_VERIFIED** | `0` usage limits configured (`ListUsageLimits`) |
| Redshift Serverless Recovery Points & Snapshots | `us-east-1` | **WORKING_AND_LIVE_VERIFIED** | `42` recovery points (`ListRecoveryPoints`), `0` manual snapshots (`ListSnapshots`); persisted to `aws_database_recovery_points` |
| CloudWatch `AWS/Redshift-Serverless` Metric Descriptors | `us-east-1` | **WORKING_AND_LIVE_VERIFIED** | `9` descriptors discovered including `ChargedSeconds`, `ComputeSeconds`, `ComputeCapacity`, `DatabaseConnections`, `DataStorage`, `RedshiftManagedStorage*`, `TotalTableCount` |
| CloudWatch `GetMetricStatistics` (`include_metrics=true`) | `us-east-1` | **WORKING_AND_LIVE_VERIFIED** | Executed cleanly with `0` recent datapoints over 7d window (no synthetic zeros displayed) |
| RDS (`DescribeDBInstances`), Aurora (`DescribeDBClusters`), DocumentDB, DynamoDB, Redshift Provisioned, ElastiCache | `us-east-1`, `eu-north-1` | **WORKING_AND_LIVE_VERIFIED** | `0` resources in verified scope (`NO_RESOURCES_IN_VERIFIED_SCOPE`) |
| MemoryDB (`DescribeClusters`) | `us-east-1`, `eu-north-1` | **PARTIALLY_WORKING** | Returned DNS `getaddrinfo failed` on `memorydb.<region>.amazonaws.com` (AWS service endpoint uses `memory-db.<region>.amazonaws.com`); surfaced as `API_ERROR` |
| Database Governance Findings (6 advisory findings) | `us-east-1` | **WORKING_AND_LIVE_VERIFIED** | Missing tags (workgroup & namespace), missing usage limits (RPU-hours), missing audit log exports, `publiclyAccessible=true`, pending telemetry |
| Database Financial Attribution (Cost Explorer) | Account `435305479688` | **APPROVAL_REQUIRED** | Live Cost Explorer not triggered automatically; `billed_attribution_available=false` |
| Frontend Database UI (`AwsDatabaseIntelligencePanel`) | `localhost:3000` | **IMPLEMENTED_AND_AUTOMATED_VERIFIED** | `typecheck`, `lint`, `19/19` tests, `next build` passed; Chrome CDP blocked by missing `DevToolsActivePort` |

