# AWS Token Metric Recovery Report

**Phase:** T1.1  
**Namespaces Covered:** `AWS/Bedrock` (Runtime) and `AWS/BedrockMantle` (Mantle)

---

## 1. Namespace & Metric Separation

Phase T1.1 separates Bedrock Runtime and Bedrock Mantle metrics cleanly in `backend/src/cloud_recommender/services/aws/token_finops_service.py`:

### `AWS/Bedrock` (`RUNTIME_METRIC_SPECS`)
- `InputTokenCount`
- `OutputTokenCount`
- `CacheReadInputTokenCount`
- `CacheWriteInputTokenCount`
- `Invocations`
- `InvocationLatency`
- `InvocationClientErrors`
- `InvocationServerErrors`
- `InvocationThrottles`

### `AWS/BedrockMantle` (`MANTLE_METRIC_SPECS`)
- `InputTokens`
- `OutputTokens`
- `CachedTokens`
- `TotalTokens`
- `Requests`
- `Latency`
- `TimeToFirstToken`

## 2. Historical Recovery Bounds (455-Day Window)

CloudWatch retains 1-hour/1-day metric statistics for up to **455 days**. To avoid unbounded `cloudwatch:GetMetricStatistics` costs across all catalog models, recovery is gated behind `plan-cw-historical-455d`:

- **Max Requests:** `12`
- **Max Pages:** `1`
- **Retry Limit:** `1`
- **Estimated Cost:** `< $0.001`
- **Scope Rule:** Restricted strictly to `eu-north-1`, `us-east-1` and known/billed model IDs only (never scans every foundation model in the catalog).
- **Phase T1.1A Regional Logging & IAM Check:** Verified `FinOpsBedrockInvocationLoggingUSE1Role` (`arn:aws:iam::435305479688:role/FinOpsBedrockInvocationLoggingUSE1Role`, `bedrock.amazonaws.com` trust policy for `us-east-1`). `eu-north-1` logging is configured (`7-day` retention, `0` invocations delivered); `us-east-1` is `not_configured`, reflected independently via `source_states["invocation_logging_config"] = "partial_data"`.
