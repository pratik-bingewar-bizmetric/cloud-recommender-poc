# AWS Model Pricing and Cost Attribution Report (Phase T1)

**Date:** 2026-12-04  
**Currency:** USD | **Precision:** `Decimal` (`0.000001` quantization via `ROUND_HALF_UP`)

---

## 1. Official Amazon Bedrock Pricing Catalog

| Model ID | Vendor | Region | Input / 1M | Output / 1M | Cache Read / 1M | Cache Write / 1M | Batch Discount |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `amazon.nova-micro-v1:0` | Amazon | `eu-north-1` | `$0.0350` | `$0.1400` | `$0.00875` | `-` | `50%` |
| `amazon.nova-lite-v1:0` | Amazon | `eu-north-1` | `$0.0600` | `$0.2400` | `$0.0150` | `-` | `50%` |
| `anthropic.claude-3-5-sonnet-20241022-v2:0` | Anthropic | `us-east-1` | `$3.0000` | `$15.0000` | `$0.3000` | `$3.7500` | `50%` |
| `anthropic.claude-3-5-haiku-20241022-v1:0` | Anthropic | `us-east-1` | `$0.8000` | `$4.0000` | `$0.0800` | `$1.0000` | `50%` |
| `anthropic.claude-3-haiku-20240307-v1:0` | Anthropic | `us-east-1` | `$0.2500` | `$1.2500` | `-` | `-` | `50%` |

- Cross-region inference profile prefixes (`eu.`, `us.`, `apac.`, `global.`) resolve cleanly to base model rates.
- Unpriced models return `pricing_status="PRICING_UNAVAILABLE"` and `estimated_cost_usd=None` (never `$0.00`).
- Cached tokens (`cache_read_input_tokens`, `cache_write_input_tokens`) are priced at their dedicated tiers without double-counting against standard `input_tokens`.

---

## 2. Cost Attribution & Reconciliation Rules

- **No Double Counting:** Invocation logs (`/aws/bedrock/finops-telemetry`) provide request-level attribution; CloudWatch (`AWS/Bedrock`, `AWS/BedrockMantle`) provides aggregate telemetry. Both are never summed.
- **Actual vs Estimated Spend:** `observed_billed_spend_usd` remains `None` until approved Cost Explorer snapshots confirm billed Bedrock expenditure.

