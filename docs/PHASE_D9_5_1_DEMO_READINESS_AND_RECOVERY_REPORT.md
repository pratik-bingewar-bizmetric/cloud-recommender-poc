# Phase D9.5.1 — Demo Readiness & Multi-Cloud Recovery Report

**Date:** 2026-12-03  
**Branch:** `feature/unified-multicloud-platform`  
**Demo Readiness Decision:** **GO (with documented external SQL/IAM approval gates)**

---

## 1. Confirmed Root Causes & Fixes Applied

1. **AWS Discovery & Cost Credential Fallback Bug (`backend/src/cloud_recommender/api/routes/aws.py`, `connectivity_service.py`):**
   - `_build_aws_credentials_from_record` (replacing hardcoded `"AKIAIOSFODNN7EXAMPLE"` / `"AKIA_PERSISTED_DEV"` placeholders in `get_aws_resources`, `get_aws_regions`, and `_resolve_connection_creds`) now resolves live `finops-dev` profile credentials via `auth_service.parse_profile_credentials` including the corporate CA bundle.
   - Fixed `get_aws_findings` passing FastAPI `Query(None)` as `region`.
   - Fixed `discover_resources()` when `creds is None` so `AwsInventoryService.analyze_account` discovers real AWS resources (`44` resources in `435305479688` / `eu-north-1`) instead of falling back to `"AKIAIOSFODNN7EXAMPLE"`.
2. **AWS Home, Configuration & Monitoring Data Recovery (`LandingView.tsx`, `ConfigurationView.tsx`, `ConnectCloudView.tsx`, `monitoring_service.py`):**
   - `ConnectCloudView.tsx` now propagates `{ ...conn, status: "connected" }` to `ActiveCloudContext` upon validation success so Configuration never shows stale `auth_failed`.
   - `ConfigurationView.tsx` now displays human-readable connection status (`Connected`, `Authentication Expired`, `Permission Restricted`) and live discovered AWS resources (`getAwsResources`).
   - `LandingView.tsx` now fetches live AWS Cost Explorer (`getAwsCostSummary`: `$5.96` MTD, `$62.36` previous month, `-50.8%` MoM) and AWS resource counts (`getAwsResources`), replaces hardcoded `"Official Azure Retail Prices API"` with provider-aware pricing labels, and removes the redundant `"Multi-Scope Configuration"` button.
   - `monitoring_service.py` separates `estimated_monthly_cost` (catalog estimate) from `observed_monthly_spend` (`None` when AWS Cost Explorer billing is not attached to monitoring overview).
3. **AWS Databricks Cross-Workspace Warehouse & Terminology Isolation (`sql_client.py`, `billing_ingestion_service.py`, `api.ts`, `DatabricksWorkspaceDetailView.tsx`, `FinOpsCommandCenterView.tsx`):**
   - Fixed `DatabricksSqlService.get_client()` hardcoding `cloud="azure"` and `warehouse_id` falling back to Azure's `05ed10a52697a344` for non-Azure workspaces (`2250283018608626`).
   - Updated `BillingIngestionService._get_sql_service_for_workspace` to resolve the workspace's own `warehouse_id` and `cloud`/`profile_name` without leaking Azure Databricks credentials or warehouse IDs.
   - Replaced hardcoded `FinOps Application · Azure Databricks` and `05ed10a52697a344` UI strings with dynamic provider/workspace values.
4. **Cloud Connection Management Full-Width Responsive Layout (`page.tsx`, `ConnectCloudView.tsx`):**
   - Widened onboarding container from `max-w-5xl` to `max-w-[1600px]` and updated the account grid to `grid-cols-1 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4`.

---

## 2. Verification Summary

- **Backend `pytest`** (`D9.4.2`, `U4`, `U3`, `D9.3`, `D9`, `D6`, `N1`): **`34 passed, 7 warnings in 39.74s`** (exit code `0`).
- **Frontend:** `typecheck` (exit `0`), `lint` (exit `0`, 0 warnings/errors), `test` (**19/19 suites passed**).
- **Live AWS Cost Explorer (`GET /aws/cost/summary`):** `200 OK` (`$5.96` MTD, `$62.36` prev month).
- **Live AWS Monitoring (`POST /monitoring/overview`):** `200 OK` (`is_live: true`, `44` real AWS resources discovered in `eu-north-1`).

---

## 3. Remaining External Permission & Cost Blockers (Consolidated Approval Request)

1. **Databricks System Tables SQL Ingestion (AWS Databricks `2250283018608626`):**
   - **Operation:** Read-only `SELECT` against `system.billing.usage`, `system.billing.list_prices`, `system.serving.endpoint_usage`, `system.ai_gateway.usage`.
   - **Constraint:** Target SQL warehouse is `STOPPED`; executing SQL may start compute and incur DBU charges. Explicit human approval required before running `/api/v1/finops/ingestion/approve-and-run`.
2. **Microsoft Entra App Registration (Phase D9.3 Live SSO):**
   - **Requirement:** Register `MICROSOFT_SSO_TENANT_ID`, `MICROSOFT_SSO_CLIENT_ID`, `MICROSOFT_SSO_CLIENT_SECRET`, and `http://localhost:3000/api/v1/auth/microsoft/callback` with delegated `User.Read` and `Mail.Send`.

