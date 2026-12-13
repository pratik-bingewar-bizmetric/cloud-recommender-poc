# AWS Controlled Inference Approval Plan

**Phase:** T1.1  
**Account:** `435305479688`

---

## 1. Security Boundary

- **FinOps Identity Remains Read-Only:** The application's AWS FinOps identity (`finops-dev` / connection `061000b0-3641-4fb7-a3e7-5b26cb9fcdae`) must **never** receive `bedrock:InvokeModel` or execute paid inference calls.
- **Separate Approved Workload Identity:** Any synthetic acceptance test must be executed manually by an authorized human operator using a separate workload IAM role.

## 2. Controlled Synthetic Acceptance Specification (`AwsControlledInferenceAcceptancePlan`)

| Field | Value |
| :--- | :--- |
| **Region** | `us-east-1` |
| **Model ID** | `amazon.nova-micro-v1:0` (verified `ACTIVE`, `ON_DEMAND` & `INFERENCE_PROFILE`) |
| **API Operation** | `bedrock-runtime:Converse` |
| **Required Workload Permission** | `bedrock:InvokeModel on arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-micro-v1:0` |
| **Synthetic Prompt** | `"Reply with OK"` |
| **Max Output Tokens** | `10` |
| **Request Limit** | `1` |
| **Retry Policy** | `max_attempts=1 (automatic retries disabled)` |
| **Estimated Max Cost** | `$0.0001` USD |
| **Expected Usage Fields** | `inputTokens`, `outputTokens`, `totalTokens` |
| **Expected CloudWatch Metrics** | `InputTokenCount`, `OutputTokenCount`, `Invocations`, `InvocationLatency` |
| **Expected Log Group** | `/aws/bedrock/finops-telemetry` (if `us-east-1` logging is enabled by admin) |

## 3. Acceptance Criteria

1. Exactly **1** `Converse` invocation executed by a separate approved workload identity.
2. Operational metadata extracted without persisting prompt or response text.
3. `Decimal` pricing applied from AWS Bedrock catalog without zero-cost fabrication.
