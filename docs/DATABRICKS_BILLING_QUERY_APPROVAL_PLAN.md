# Databricks Billing & Compute Telemetry SQL Query Approval Plan

> **Date:** 1 December 2026  
> **Status:** **PENDING HUMAN APPROVAL** (Zero SQL executed; SQL Warehouse remains `STOPPED`)

---

## 1. Target Workspace & Warehouse Identity

- **Connection ID:** `databricks-finops-dev`
- **Workspace ID:** `2250283018608626`
- **Workspace Host:** `https://dbc-8e061b63-c3bf.cloud.databricks.com`
- **SQL Warehouse ID:** `49b83e4b7b4b75f2` (`Serverless Starter Warehouse`)
- **Current Warehouse State:** **`STOPPED`** (auto-stop configured)
- **Prerequisite:** Grant `USE SCHEMA` + `SELECT` on `system.billing.*` and `system.compute.*` + `CAN USE` on warehouse `49b83e4b7b4b75f2`.

---

## 2. Exact Proposed Read-Only SQL Statements (Maximum 3 Statements)

### Statement 1: `system.billing.usage` (Workspace-Scoped, Bounded)
- **Purpose:** Ingest actual DBU consumption, retractions/restatements, and job/cluster attribution IDs.
- **Tables & Columns Accessed:** `record_id`, `account_id`, `workspace_id`, `sku_name`, `cloud`, `usage_start_time`, `usage_end_time`, `usage_unit`, `usage_quantity`, `usage_type`, `billing_origin_product`, `usage_metadata.job_id`, `usage_metadata.job_run_id`, `usage_metadata.cluster_id`, `usage_metadata.warehouse_id` (minimized metadata: excludes `identity_metadata` and `custom_tags` unless explicitly required for tag-based cost allocation).
- **Date Range, Limit & Truncation Detection:** Last 30 days (`usage_date >= current_date() - INTERVAL 30 DAYS`), `ORDER BY usage_start_time DESC`, `LIMIT 10000`. Note: `SQL LIMIT` caps returned rows only and does **not** act as a spending cap or guarantee reduced scan cost. The ingestion client must detect potential truncation (`len(rows) == 10000` or API `truncated=true`) and flag results as `partial_window` rather than complete.
```sql
SELECT record_id, account_id, workspace_id, sku_name, cloud,
       usage_start_time, usage_end_time, usage_unit, usage_quantity,
       usage_type, billing_origin_product,
       usage_metadata.job_id AS job_id,
       usage_metadata.job_run_id AS job_run_id,
       usage_metadata.cluster_id AS cluster_id,
       usage_metadata.warehouse_id AS warehouse_id
FROM system.billing.usage
WHERE workspace_id = '2250283018608626'
  AND usage_date >= current_date() - INTERVAL 30 DAYS
ORDER BY usage_start_time DESC
LIMIT 10000;
```

### Statement 2: `system.billing.list_prices` (Active Window & SKU-Constrained)
- **Purpose:** Retrieve time-effective catalog list prices for AWS Databricks SKUs while preserving actual `currency_code` (never assuming USD).
- **Date Range & SKU Constraint:** Active or recently expired effective windows (`price_end_time IS NULL OR price_end_time >= current_timestamp() - INTERVAL 30 DAYS`) and filtered to relevant AWS compute/jobs/serverless SKUs (`LIMIT 5000`, truncation-checked).
```sql
SELECT cloud, sku_name, usage_unit, currency_code,
       pricing.default AS list_price, price_start_time, price_end_time
FROM system.billing.list_prices
WHERE cloud = 'AWS'
  AND (price_end_time IS NULL OR price_end_time >= current_timestamp() - INTERVAL 30 DAYS)
ORDER BY sku_name, price_start_time DESC
LIMIT 5000;
```

### Statement 3: `system.compute.node_timeline` (Optional Utilization Telemetry)
- **Purpose:** Retrieve node-level CPU/memory utilization for classic job clusters.
- **Date Range, Limit & Truncation Detection:** Last 7 days, `ORDER BY start_time DESC`, `LIMIT 10000` (truncation-checked if `len(rows) == 10000`).
```sql
SELECT workspace_id, cluster_id, start_time, end_time,
       cpu_user_percent, cpu_system_percent, cpu_wait_percent,
       mem_used_percent, mem_swap_percent, network_sent_bytes, network_received_bytes
FROM system.compute.node_timeline
WHERE workspace_id = '2250283018608626'
  AND start_time >= current_timestamp() - INTERVAL 7 DAYS
ORDER BY start_time DESC
LIMIT 10000;
```

---

## 3. Cost, Execution Bounds & Cancellation Policy

- **Estimated Execution Duration:** ~5–15 seconds total once warehouse is warm.
- **Estimated Cost / Uncertainty:** Starting a Serverless Starter Warehouse incurs minimum auto-stop billing (~1–10 minutes depending on auto-stop setting). Exact dollar cost is **uncertain** until `list_prices` is readable; **target advisory cost ceiling: `$1.00 USD`** for initial validation run.
  > **Important:** `$1.00 USD` is an advisory cost-estimation target for human review, **not** an automated hard spending limit enforced by Databricks SQL Warehouse APIs. Similarly, `SQL LIMIT` bounds returned rows only and does not cap warehouse execution cost.
- **Expected Result Volume:** `< 25,000` rows total across all 3 statements; any statement returning `row_count == LIMIT` must be marked `truncated=true`.
- **Timeout & Cancellation Policy:** Statement timeout `60s` (`wait_timeout` + explicit cancel via SQL Statements API if exceeded); rely on warehouse auto-stop (`auto_stop_mins`) immediately after ingestion. Zero SQL statements have been executed to date.

