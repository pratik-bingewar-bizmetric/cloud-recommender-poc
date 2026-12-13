# AWS AI Token Telemetry Availability Matrix (Phase T1)

**Account:** `435305479688` | **Regions:** `eu-north-1`, `us-east-1`

| Telemetry / Catalog Source | Region | Availability State | Verified Evidence |
| :--- | :--- | :--- | :--- |
| Bedrock Foundation Models (`ListFoundationModels`) | `eu-north-1`, `us-east-1` | **LIVE_DATA_AVAILABLE** | `60` models in `eu-north-1`, `127` models in `us-east-1` |
| Bedrock Inference Profiles (`ListInferenceProfiles`) | `eu-north-1`, `us-east-1` | **LIVE_DATA_AVAILABLE** | `56` profiles in `eu-north-1` (incl. `eu.amazon.nova-micro-v1:0`), `109` in `us-east-1` |
| Bedrock Provisioned Throughput, Agents, Knowledge Bases, SageMaker Endpoints | `eu-north-1`, `us-east-1` | **NO_DATA_IN_VERIFIED_PERIOD** | `0` provisioned throughputs, `0` agents, `0` knowledge bases, `0` SageMaker endpoints |
| Bedrock Invocation Logging (`/aws/bedrock/finops-telemetry`) | `eu-north-1` | **LOGGING_CONFIGURED_NO_USAGE_OBSERVED** | Logging configured via `service-role/pratik-biz`; `0` genuine inference invocations observed |
| Native `AWS/Bedrock` & `AWS/BedrockMantle` Metrics | `eu-north-1`, `us-east-1` | **NO_DATA_IN_VERIFIED_PERIOD** | `0` metric descriptors returned |
| Cost Explorer Bedrock Attribution | Account `435305479688` | **COST_APPROVAL_REQUIRED** | `observed_billed_spend_usd=None`; no unapproved Cost Explorer calls executed |
| Historical AI Billing Snapshots (`aws_ai_billing_snapshots`) | Account `435305479688` | **NO_DATA_IN_VERIFIED_PERIOD** | Migration `2026_12_04_0017` applied; `plan-ce-ai-billing` (`max_requests=2`, `$0.02`) awaits approval |
| Controlled Inference Acceptance Target (`amazon.nova-micro-v1:0`) | `us-east-1` | **LIVE_DATA_AVAILABLE** | Verified `ACTIVE` (`ON_DEMAND`, `INFERENCE_PROFILE`, `TEXT` I/O); execution gated on separate workload approval |
| Historical CloudWatch 455d Metric Recovery | `eu-north-1`, `us-east-1` | **COST_APPROVAL_REQUIRED** | `plan-cw-historical-455d` (`max_requests=12`, `< $0.001`), bounded strictly to billed/known models |

