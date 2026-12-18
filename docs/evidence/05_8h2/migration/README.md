# Phase 05.8-H.2 tenant data migration: evidence

18 Dec 2026. The developer database `cloud_recommender` (Alembic `2026_12_17_0031`) was only read: `analyze` and `plan` ran in read-only transactions with `default_transaction_read_only=on`. Every dry-run, apply, rollback and visibility test ran on an isolated restored copy, `finops_h2_migr_d8e48ee3`. The copy was made with `pg_dump -Fc` / `pg_restore --no-owner`, upgraded to head (0032 + 0033) and dropped afterwards. No passwords appear in these files.

## Files

| File | Content |
|---|---|
| `dev_analyze_strict.json` | Ownership analysis of the developer DB with no owner resolution |
| `plan_strict.json` + `.keys.json.gz` | Plan with no resolution. SHA-256 `145493376a6947225d604d882b74fc80d4f9fbd6f8c99c8ae2d60c8614bb6c7a` |
| `plan_resolved.json` + `.keys.json.gz` | Plan with the proposed owner resolution `2250283018608626=bizmetric`. SHA-256 `9ce7713563d62fff8f0f4435e31a89f159fb333a8fa661a86d3a8091d54e517f` |
| `ambiguity_and_unmapped.json` | Ambiguous groups, with full-precision sums, and excluded tables that still hold `default` rows |
| `copy_run/01..17_*.json` | Copy lifecycle reports: pre/post financial and per-tenant reports, move states, and audit files |
| `restricted_role_visibility.json` | 600 checks made through the app session layer as a restricted runtime login |

## Ownership mapping (developer DB)

| Workspace | Claimants (`cloud_connections`, provider `databricks`) | Result |
|---|---|---|
| `642006393507276` (Azure) | `1ec77f73…` owner_tid `bizmetric` | **mapped → bizmetric** |
| `2250283018608626` (AWS) | `80763f2a…` owner_tid `bizmetric`, with `integration_config.connection_id=databricks-finops-dev`, which every Databricks child row references; `cbd04ea0…` owner_tid `local`, created 16 Dec by acceptance user `2d5b421d…`, whose `app_users.organization` is `bizmetric` | **ambiguous** (2 tenants). The proposed resolution is `bizmetric`. It needs the owner's confirmation. |

Rows with `connection_id=databricks-finops-dev` map to `bizmetric` through the connection id, so this needs no resolution. In-scope unmapped rows: **0**.

### Strict plan (no resolution)

| Table | Default rows | → tenant | Retained as `default` | Moved money |
|---|---|---|---|---|
| billing_usage_records | 80,475 | bizmetric 46,968 | ambiguous 2250283018608626: 33,507 (USD 3562.223985747594981640) | 7556.251091334140002788 |
| finops_daily_cost_rollups | 3,832 | bizmetric 2,373 | ambiguous: 1,459 (3562.223985747594981640) | 7556.251091334140002788 |
| billing_price_records | 680 | bizmetric 31 (Azure account) | ambiguous aws (account_id NULL): 649 | |
| 12 `databricks_*` tables | 179 | bizmetric 179 (by connection id) | – | |

### Resolved plan

All 85,166 in-scope `default` rows move to `bizmetric`:

- billing 80,475
- rollups 3,832
- prices 680
- 179 Databricks operational rows

### Excluded tables (stay `default`)

- **Native AWS tables** (owner via `cloud_connections.id` `061000b0…`, `bizmetric`). Current inventory was already re-ingested under `bizmetric`, so these rows need a separate owner decision:
  - aws_cloudtrail_events 613
  - aws_historical_resource_signals 135
  - aws_observability_metric_points 82
  - aws_ai_billing_snapshots 52
  - aws_database_recovery_points 46
  - aws_s3_buckets 23
  - aws_lambda_functions 8
  - aws_glue_jobs 4
  - aws_database_resources 2
  - aws_ai_recommendation_sets 1
- **Other tables:**
  - access_requests: 3 (approval-link flow)
  - notification_events: 2 (outbox)

## Lifecycle on the copy (resolved plan)

| Step | Result |
|---|---|
| dry-run strict / resolved | DRY-RUN OK (rolled back) |
| apply with a wrong `--confirm` | refused |
| apply | APPLIED: 15 table/tenant moves, 85,166 rows, mode `bypass` |
| verify | PASS, applied |
| second apply | NO-OP (already applied) |
| rollback, then verify | ROLLED BACK; PASS, pending |
| second rollback | NO-OP |
| re-apply, then verify | APPLIED; PASS |
| strict plan after the resolved apply | NO-OP (its rows are already at their target) |
| drift (one extra `default` row in a mapped workspace) | apply refused: "no longer matches the plan". After the row was removed: APPLIED, then PASS |
| owner mode: a temporary NOSUPERUSER, NOBYPASSRLS role that owns the tables (`18`–`20`) | rollback, apply and verify PASS, with `mode: owner`. Forced RLS was restored on every table (0 tables left unforced). |

The copy database and all temporary roles were dropped afterwards. The developer DB is still at `2026_12_17_0031`, with 80,475 `default` billing rows, unchanged.

## Financial reconciliation (actual values, copy = developer snapshot)

| billing_usage_records | Rows | USD full precision | Display |
|---|---|---|---|
| AWS | 33,507 (29,499 priced + 4,008 with NULL currency) | 3562.223985747594981640 | 3,562.22 |
| Azure | 46,968 (45,663 + 1,305) | 7556.251091334140002788 | 7,556.25 |
| Combined pre (`default`) | 80,475 | 11118.475077081734984428 | 11,118.48 |
| Combined post (`bizmetric`) | 80,475 | 11118.475077081734984428 | 11,118.48 |

- **Rollups:** `finops_daily_cost_rollups` totals are identical before and after: 3,832 rollup rows, `sum(row_count)` 80,475, cost 11118.475077081734984428.
- **Per-tenant totals:** after the move they sum exactly to the totals before it. The tool checks this inside the transaction for every in-scope table: row count plus every numeric column, compared exactly.

## Restricted-role visibility (copy, after apply)

- **Login:** a temporary LOGIN role that is a member of `finops_app_runtime`. It went through `cloud_recommender.db.session` with `DB_ENFORCE_RUNTIME_ROLE=true`, and the identity was validated (`current_user=finops_app_runtime`).
- **Tenant `bizmetric`** sees exactly its own rows:
  - billing: 80,475 rows, 11118.475077081734984428
  - rollups: 3,832 rows
  - prices: 680 rows
  - job runs: 52 rows
  - …
- **Other contexts:** `default`, an unrelated tenant and no-context sessions see 0 rows in every in-scope table. Each other existing tenant sees only its own rows.
- **Result:** 600/600 checks PASS. The migration tool refused the restricted login. The temporary role was dropped.
