# AWS Controlled Inference Acceptance Plan (Phase T1)

**Status:** **APPROVAL REQUIRED** (Not Executed)

- **Target Region:** `eu-north-1`
- **Model / Inference Profile:** `eu.amazon.nova-micro-v1:0`
- **API Operation:** `bedrock-runtime:InvokeModel` (or `Converse`)
- **Required Workload Permission:** `bedrock:InvokeModel` on `arn:aws:bedrock:eu-north-1:435305479688:inference-profile/eu.amazon.nova-micro-v1:0` (FinOps monitoring identity remains strictly read-only!)
- **Synthetic Prompt:** `"Reply with the single word: OK"`
- **Max Output Tokens:** `8`
- **Request Limit & Retry Policy:** `1` request, `max_attempts=1` (no automatic retries)
- **Estimated Maximum Cost:** `$0.0001` USD
- **Expected Usage Fields:** `inputTokens`, `outputTokens`, `totalTokens`
- **Expected CloudWatch Metrics:** `InputTokenCount`, `OutputTokenCount`, `Invocations`, `InvocationLatency` (`AWS/Bedrock`)
- **Expected Invocation Log Group:** `/aws/bedrock/finops-telemetry`
- **Acceptance Criteria:**
  1. Exactly 1 invocation event recorded in `/aws/bedrock/finops-telemetry` with `schemaType=ModelInvocationLog`.
  2. `extract_bedrock_invocation_metadata` extracts token counts without storing prompt or response text.
  3. `calculate_bedrock_cost` applies `amazon.nova-micro-v1:0` Decimal rates without fabricating zero cost.

