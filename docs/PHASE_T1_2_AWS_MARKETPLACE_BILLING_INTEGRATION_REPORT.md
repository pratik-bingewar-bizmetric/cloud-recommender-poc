# Phase T1.2 — AWS Marketplace Billing Integration Report

**Date:** 2026-12-04  
**Account:** `435305479688` (Connection `061000b0-3641-4fb7-a3e7-5b26cb9fcdae`)  
**Regions:** `us-east-1`, `eu-north-1`

---

## 1. Root Cause Resolved

Historical AWS Bedrock expenditure is billed under individual AWS Marketplace model service names (for example `Claude Opus 5 (Amazon Bedrock Edition)`, `OpenAI GPT-6 Astra (Amazon Bedrock Edition)`, `Claude Sonnet 4.5 (Amazon Bedrock Edition)`) rather than exclusively under `SERVICE=Amazon Bedrock`.

## 2. Dynamic AI Billing Service Discovery

Implemented `classify_ai_billing_service(service_name)` and `extract_model_alias_from_service_name(service_name)` in `backend/src/cloud_recommender/services/aws/token_finops_service.py`:

- Dynamically discovers `Amazon Bedrock`, `Amazon Bedrock Mantle`, any `(Amazon Bedrock Edition)` Marketplace offering, and Bedrock model-family offerings without hardcoding a closed 7-model list.
- Excludes unrelated AWS Marketplace software purchases (e.g. Snowflake, Databricks, security appliances).
- Uses free `ce:GetDimensionValues(Dimension="SERVICE")` inside `sync_approved_ai_billing()` before issuing a bounded, explicitly approved `ce:GetCostAndUsage` (`UnblendedCost`, `BlendedCost`, `UsageQuantity` grouped by `SERVICE`, `USAGE_TYPE`, filtered by `LINKED_ACCOUNT` + discovered AI services).
- Enforces explicit human approval (`POST /api/v1/aws/ai/billing/sync` returns HTTP `403` when `approved=false`).
