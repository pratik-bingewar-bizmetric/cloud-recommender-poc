# Azure Live Connection & Token Recovery Report

**Date:** 2026-12-07  
**Branch:** `feature/unified-multicloud-platform`  
**Status:** **PARTIAL / AUTH & RBAC GATED (Root Causes & CLI Evidence Verified; Zero Synthetic Data)**

---

## 1. Environment & Service Principal Verification (`ClientSecretCredential`)
- **`.env` Inspection (sanitized):**
  - Root `.env`: `AZURE_AUTH_METHOD=service_principal`, `AZURE_TENANT_ID` (configured, len=36), `AZURE_CLIENT_ID` (configured, len=36), `AZURE_CLIENT_SECRET` (configured, len=64), `AZURE_SUBSCRIPTION_ID` (configured, len=36 -> `9636348b-8445-4441-94d2-f6191f131721`).
  - `backend/.env`: `CATALOG_OFFLINE_MODE=true` (blocks live token acquisition in `AzureCostManagementService`), `GROQ_ENABLED=true`, `GROQ_API_KEY` (configured, len=56).
- **`azure.identity.ClientSecretCredential` Verification:**
  - Installed `azure-identity` and wired `ClientSecretCredential` (scope `https://management.azure.com/.default`, zero `DefaultAzureCredential` / CLI fallback) in `backend/src/cloud_recommender/services/azure_live/credentials.py`.
  - Live Entra ID test for app `1dc51b34-ba35-46c9-8f2a-71930fa5e9a7` returned **`AADSTS7000215: Invalid client secret provided`**.
  - Because Entra rejected the secret, no broken SP connection was marked `connected` in PostgreSQL; `cloud_connections` remains clean and ready for a valid SP secret via Add Connection.

## 2. Live Cost Management Query API (`2026-06-01`) & CLI Diagnostic Fallback
- **CLI Diagnostic Subscription Check (`GET /subscriptions?api-version=2022-12-01`):** `200 OK` -> `9636348b-8445-4441-94d2-f6191f131721` (`Microsoft Azure India`, `state=Enabled`). (`f718c261-ab85-49fd-907e-99c022cc2aeb` not returned).
- **Live Cost Management Query API (`POST .../providers/Microsoft.CostManagement/query?api-version=2026-06-01`, Sep–Nov 2026 Monthly `PreTaxCost`):**
  - Returned **HTTP `401`** (`duration_ms: 2031.0`, `x-ms-request-id: 5a06bb36-0c35-464a-b7f9-4879182dd648`, `correlation-id: 249e5f23-c683-4544-b093-f2fa416d8072`), `code: "RBACAccessDenied"`, `message: "The client does not have authorization to perform action. Request ID: NoHttpContext"`.
  - **Conclusion:** Even the personal Azure CLI identity lacks `Cost Management Reader` on `9636348b-8445-4441-94d2-f6191f131721`.

## 3. Historical Billing Reconciliation (Corrected)
- All available (`2026-01`–`2026-12`): **USD 6,771.63** (`6771.6320118264936`)
- September–November (`last_3_completed`): **USD 675.45** (`675.4520654183251`)
- June–November (`last_6_completed`, corrected from `3830.44`): **USD 4,129.49** (`4129.491281964643`)
- December partial (`2026-12-01`): **USD 117.70** (`117.702916623906`)
- Separate forecast (`2026-12-31`): **USD 333.27** (`333.26601501257755`, excluded from actual totals)

## 4. Azure Token Economics Root Cause & Recovery Architecture
- **Resource Discovery (`GET .../resources?api-version=2021-04-01`):** `200 OK`, **21** total resources across 16 ARM types; **0** `Microsoft.CognitiveServices/accounts`, **0** Azure OpenAI, and **0** Microsoft Foundry resources currently deployed in `9636348b-8445-4441-94d2-f6191f131721`.
- **Persistence & Recovery:** Added `AzureTokenTelemetryModel` (`azure_token_telemetry`), `services/billing/azure_token_service.py`, `/tokens/summary`, `/tokens/import-csv`, and `/tokens/analyze-ai` in `azure_live.py`, plus `AzureTokenEconomicsPanel.tsx` in `SectionTokenEconomics.tsx` and removed obsolete `Pricing: not evaluated` badge from `TopNav.tsx`.
- **Portal Download Steps (if SP/CLI Cost Management remains RBAC-blocked):** Azure Portal -> Cost Management + Billing -> `Microsoft Azure India` (`9636348b-8445-4441-94d2-f6191f131721`) -> Usage + charges -> Download -> Usage details (CSV) with `Date, SubscriptionId, ResourceId, MeterCategory, MeterName, UnitOfMeasure, Quantity, CostInBillingCurrency, Currency, AdditionalInfo` -> upload via `Import Cost Details CSV`.

## 5. Verification
- `ruff check`: **0 errors**
- `pytest backend/tests/test_azure_historical_billing_and_api.py -v`: **4/4 passed** (`2.27s`)
- `npm --prefix frontend run typecheck` + `next lint` + `npm --prefix frontend run test`: **0 errors**, **25/25 suites passed**
- **Groq & Cloud Charges:** **$0.00** (zero paid Groq or Azure inference calls executed).
