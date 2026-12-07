# Azure Historical Billing & Live API Integration Report

**Date:** 2026-12-07  
**Branch:** `feature/unified-multicloud-platform`  
**Status:** **ACCEPTED (Historical Snapshot & API 2026-06-01 Verified; Live Tenant Sync Gated by SP Secret)**

---

## 1. CSV Import & PostgreSQL Persistence
- **Importer:** `backend/src/cloud_recommender/services/billing/azure_csv_importer.py`
- **Persistence:** `backend/src/cloud_recommender/services/billing/azure_historical_service.py`, `backend/src/cloud_recommender/db/models.py` (`azure_billing_snapshots`, `azure_billing_sync_states`).
- **Records Imported:** **13** records bound explicitly to subscription `9636348b-8445-4441-94d2-f6191f131721`:
  - **12** monthly actual expenditure rows (`2026-01-01` to `2026-12-01`) totaling **USD 6,771.6320118264936** (`Cost` and `CostUSD` treated as equivalent, never summed).
  - **1** separate forecast row (`2026-12-31`, **USD 333.26601501257755**), excluded from actual totals.
  - **December (`2026-12-01`):** Marked `is_partial_period = True` (**USD 117.702916623906**).
- **Idempotency:** Unique constraint on `(owner_key, connection_id, subscription_id, billing_period_start, billing_period_end, granularity, record_type)` and SHA-256 `source_checksum` prevent duplicate billing on re-import.

## 2. Dynamic Date Filters & Deterministic KPIs
- Presets supported: `last_3_completed` (default: **USD 675.4520654183251** for Sep–Nov 2026), `last_6_completed` (**USD 3,830.4368319646431**), `current_month` (**USD 117.702916623906** partial), `previous_month` (**USD 313.3925628237309**), `ytd`, `all` (**USD 6,771.6320118264936**), and `custom` month range (`[start_month-01, next_month-01)` half-open intervals).
- Frontend (`frontend/src/components/AzureHistoricalBillingPanel.tsx` in `SectionCostWaste.tsx`) uses `AbortController` + request sequence tracking so stale responses never overwrite active filters.

## 3. Official Cost Management Query API (`2026-06-01`) & Blocker Investigation
- Upgraded `backend/src/cloud_recommender/services/azure_live/data_service.py` (`API_COST = "2026-06-01"`), `arm_client.py` (`post_cost_query_paged`), and `services/azure/cost_management_service.py` to `POST https://management.azure.com/subscriptions/{subscriptionId}/providers/Microsoft.CostManagement/query?api-version=2026-06-01` with `PreTaxCost` aggregation, dynamic `properties.columns` parsing, `nextLink` pagination, `204`/`400`/`401`/`403`/`429`/`503` handling, and `x-ms-ratelimit-microsoft.consumption-retry-after` / `Retry-After` support.
- **Exact Current Blocker:** Local `.env` sets `CATALOG_OFFLINE_MODE=true` and lacks a live `AZURE_CLIENT_SECRET` (and `cloud_connections` in PostgreSQL has no saved `azure` connection), so Entra ID token acquisition returns `offline` / `none`. Historical CSV snapshots remain preserved on any live sync failure.

## 4. Groq AI Cost Intelligence & Token Economics Boundary
- `POST /api/v1/azure/connections/{connection_id}/subscriptions/{subscription_id}/billing/analyze-ai` reuses `SharedGroqClient` + `redact_secrets` behind an explicit `approved: true` gate, caches by `(owner_key, connection_id, subscription_id, date_preset, start_month, end_month, source_checksum, model)`, and classifies items as investigation opportunities when resource-level evidence is absent.
- Azure Token Economics boundary is strictly preserved (`token_economics: false` in `breakdown_coverage`; subscription spend is never converted into estimated token counts).

## 5. Verification Summary
- `ruff check`: **0 errors**
- `pytest backend/tests/test_azure_historical_billing_and_api.py -v`: **3/3 passed** (`0.91s`)
- `npm --prefix frontend run typecheck` + `lint` + `test`: **0 errors**, **25/25 suites passed**
- Chrome `1440x900` acceptance: Verified default `$675.45` (`last_3_completed`), forecast `$333.27`, and `$6,771.63` (`all`) with `0` HTTP 5xx.
