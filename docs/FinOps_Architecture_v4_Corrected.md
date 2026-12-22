# Unified Multicloud FinOps — Architecture v4.0
16 December 2026 | Corrected design baseline, not as-built certification

## Scope and decisions
Keep FastAPI, PostgreSQL, Next.js and the modular monolith. Separate web and worker processes. AWS Databricks is the first proposed live validation target because prior connectivity was reported; Azure Databricks remains in parallel, with live access blocked by PAT scopes. Native AWS/Bedrock, Azure/Foundry and direct model APIs are capability-driven subsequent integrations, not confirmed customer usage. Attribute by tenant/account/workspace/model/endpoint/application and user only when evidence supports it. Initial benchmark targets (not customer commitments): 10 tenants, 50 accounts, 100 workspaces, 1M AI requests/day, 100 concurrent dashboard users. Confirm with customer. Defer Vite until Phase 06.

## Architecture
```mermaid
flowchart TD
  A[Provider billing exports] --> W[Dedicated ingestion workers]
  B[Databricks usage and pricing] --> W
  C[AI metrics and optional invocation metadata] --> W
  D[Inventory APIs and events] --> W
  Q[PostgreSQL leased job queue] --> W
  W --> S[Staging and validation]
  S --> R[Redacted replayable raw batches]
  S --> L[Financial ledger and charge ownership]
  S --> T[Usage and resource history]
  L --> G[Reconciled rollups]
  T --> G
  G --> F[FastAPI tenant-authorized API]
  G --> I[Rules and anomaly engine]
  I --> N[Optional redacted Groq explanation]
  N --> F
  F --> U[Next.js five screens and exports]
```

## Corrective requirements
| ID | Risk | Required fix |
|---|---|---|
| F01 | Usage treated as invoice cost | Separate observed usage, list/contract estimates, provider cost and invoice reconciliation. Discover optional Databricks cost table; do not assume availability or invoice parity. |
| F02 | Overlapping charges | Charge ownership by tenant, billing arrangement, account, provider, service, SKU, resource and coverage interval; no blind date-based substitution. |
| F03 | Missing record identity | Stable source namespace and record ID/version; partition-compatible unique keys; preserve signed corrections. |
| F04 | Tenant leakage | Authorize connection/workspace at API and worker; composite tenant foreign keys; RLS defense in depth. |
| F05 | Stale worker commits | Lease generation fencing; atomic ownership check and persistence; renew lease; bounded retries. |
| F06 | Partial replacement | Stage all pages, validate manifest and completeness; publish atomically; never delete from partial snapshots. |
| F07 | False deletion | Mark suspected missing after complete scans; confirm authoritative deletion or retain uncertainty. |
| F08 | Late records | Provider-specific overlap, ingestion watermark and periodic backfill; no fixed universal 30-minute guarantee. |
| F09 | Old corrections | Reconcile open periods and revisit closed periods; retain signed adjustments. |
| F10 | False finality | Version invoice reconciliation and reopen when corrections arrive. |
| F11 | Token meter differences | Adapter-specific inclusive/exclusive cache semantics, reasoning, batch, region, tier and capacity pricing. |
| F12 | Sensitive raw data | Allowlist metadata before persistence, encrypt, retention/deletion policy; no prompts by default. |
| F13 | False user attribution | Distinguish principal, credential, app and end user; unknown remains unknown. |
| F14 | Destructive migration | Additive Alembic migrations from existing head; shadow reconciliation; rollback plan. |
| F15 | False FOCUS compliance | Versioned mapping, applicable mandatory fields and conformance tests; estimates separate. |
| F16 | Monitoring cost | Per-connection budgets, rate limits, SQL approval and query cost controls. |
| F17 | Unconfirmed Bedrock | Capability discovery before enabling provider-specific ingestion. |
| F18 | Lifecycle gaps | Onboard, rotate/revoke credentials, offboard and purge according to retention policy. |
| F19 | Partial pricing | Report known subtotal and coverage; unknown totals not zero. |
| F20 | Resource collision | Tenant/provider/account/region/workspace/native-ID identity. |
| F21 | Login storms | Serve stored data immediately; coalesce authorized refresh jobs and enforce cooldowns. |
| F22 | Recovery | Test backups and restores; propose RPO 24h/RTO 4h pending customer approval. |
| F23 | Scale assumptions | Load test and monitor queue lag, database IO, locks, storage and query latency. |
| F24 | Auditability | Source IDs, batch manifest, pricing and mapping versions, reconciliation lineage. |
| F25 | Overlapping savings | Group mutually exclusive actions; avoid summing overlapping recommendations. |
| F26 | Contract drift | Version API and data contracts; compatibility tests. |
| F27 | Alert lifecycle | Deduplication, severity, acknowledgement, resolution, cooldown. |
| F28 | Misleading freshness | Separate connection health, last sync, source watermark, completeness and data age. |

## Source-aware schedules
Five-minute target for supported AI metrics and provisional estimates, not invoice data. Job runs 15m, inventory hourly, Databricks usage hourly initially subject to SQL approval and budget, pricing daily, AWS/Azure billing on export delivery or 12–24h checks. Anomalies on new complete data or provisional 5m windows. AWS exports refresh at least daily, not guaranteed three times daily. On login show stored data and enqueue stale refresh only when eligible. Permanent 403 blocks capability until credential change or authorized retest; 429/5xx bounded jittered retry. No paid compute without approval.

## Ingestion and queue
Reuse existing billing ingestion and checkpoints. Key jobs by tenant, connection, workspace/scope, stream and active state. Keep requested generation separate from claimed generation so requests arriving during execution are not lost. Claim with FOR UPDATE SKIP LOCKED, increment lease generation and attempts, commit claim quickly. Worker fetches outside transaction; renews lease using generation. At publish lock job row and verify generation, owner, expiry and connection authorization; atomically publish records/checkpoint and complete job. At-least-once delivery, idempotent writes. Dead-letter exhausted jobs. Fair scheduling and per-tenant concurrency limits. Stage paginated batches with resumable cursor or restartable bounded window; never advance committed watermark before successful publish. Handle account-wide Databricks billing retrieved from multiple workspaces without duplicate ingestion or unauthorized workspace exposure.

## Financial and FOCUS model
Separate raw provider billing, operational usage, estimates, normalized charges and allocations. Source identity must not depend solely on connection ID (duplicate connections may expose the same charge). Preserve provider record identifiers, original/retraction/restatement rows and source revision. Reconcile by charge coverage, not just timestamp. Separate billed and accrual views, credits, taxes, commitments and currencies; never sum cost bases or allocations with parent charge. Keep known subtotal and pricing coverage; distinguish actual zero from unknown. Use Decimal, effective-dated nonoverlapping prices, explicit units and currency. Verify Phase 05.1 price precedence against actual provider semantics; do not assume promotional price overrides effective list. Validate free SKU classification against authoritative metadata.

FOCUS 1.5 mapping: ConsumedQuantity raw tokens, ConsumedUnit Tokens; PricingQuantity tokens/block size, PricingUnit e.g. 1000000 Tokens. ServiceCategory AI and Machine Learning, ServiceSubcategory Generative AI where applicable. Preserve provider/host/invoice issuer, billing/subaccount, charge and billing periods, currency, SKU and price IDs, charge category/class, pricing category, unit prices and all applicable required columns. SkuPriceDetails carries ModelDeveloper/Family/Id/Version, TokenDirection and TokenCacheAction only where applicable. No details if SkuPriceId null; omit cache action for combined cached/uncached meters or output; omit direction for combined input/output or non-token meters. PrincipalId, CredentialId and RequesterDetails only when known; never credential secrets. Keep list, contracted, effective and billed costs distinct. Preview SKU Price dataset optional. Export conformance-tested records only; internal estimates need not be conformant. Do not claim conformance from a partial schema.

Example (illustrative): 10k inclusive input, 8k cache reads, 1k output; rates $3/$0.30/$15 per million; cost $0.006+$0.0024+$0.015=$0.0234. Provider-specific cache writes and reasoning must not be double counted. Provisioned capacity, DBU, image and other non-token charges remain separate meters; allocated token cost is not an additional charge.

## Bedrock and resource history
Start CloudWatch metrics, select correct endpoint/region/model dimensions without summing overlapping aggregates. Optional invocation logs only with customer approval and privacy assessment; ingest allowlisted request ID, counts, identity and metadata, not prompt/response bodies. Use logs and metrics for reconciliation, not additive counts. IAM principal is not necessarily end user. Optional SDK/gateway later for authenticated attribution and enforcement. Resource versions with nonoverlapping validity, event deduplication and late-event handling; full paginated scans with coverage markers. Unknown/missing is not deleted. Join historical charges to resource version at usage time; use provider tags where available.

## Security and storage
Use existing encrypted PAT support; dedicated service identity for production, least privilege, credential rotation and no secrets in logs. RLS on tenant tables with FORCE ROW LEVEL SECURITY where appropriate; non-owner runtime role without BYPASSRLS; transaction-local tenant context, pooled connection reset and cross-tenant tests. Worker claims through narrow authorized mechanism. Restrict Groq to consented redacted aggregates; no prompt injection execution or autonomous resource changes. PostgreSQL sufficient initially subject to benchmarks; partition large fact tables, use rollups and bounded retention. Raw metadata batches can begin in PostgreSQL or encrypted object storage; move large replayable batches to object storage with manifest/checksum and retention. Do not make cross-cloud raw transfer mandatory. No Kafka/Kubernetes/gateway required for first release.

## Capacity and operational gates
1M requests/day = 11.6 average requests/s, 30M/month, 365M/year; 4 meter rows/request can mean 120M rows/month. Benchmark bursts (10x average), concurrent ingestion/dashboard queries, replay and restore. Proposed gates: p95 dashboard API <2s, eligible job queue lag < one polling interval, no lost/duplicate charges, CPU/IO headroom and successful recovery. Scale workers first, then rollups/partitioning, object storage, separate analytics store or managed queue when measured bottlenecks persist. No universal PostgreSQL row-count limit. Monitor self-cost.

## Delivery and acceptance
05.1-G: canonical branch, local checkpoint, classify 96 baseline failures, correct freshness and cost semantics, test pricing/adjustments/tenant isolation. 05.2: additive ingestion, source identity, capability discovery, reconciliation, safe backfill. 05.3: queue and scheduler with fencing and budget controls. 05.4: five screens using existing design system, actual data, clickable KPIs, unavailable states. 05.5: deterministic savings and optional Groq explanation, evidence minimums and overlap controls. 05.6: complete-window anomalies and provisional alerts. 05.7: same ledger/filter exports and FOCUS validation. 05.8: regression, security, load, restore, AWS live and Azure live when authorized. 05.9 freeze only after agreed acceptance; 06 migration separate. No push/merge or paid SQL without approval. No fabricated data. Existing 80,475 rows and 49 targeted tests are reported, not independently rerun. Azure nine 403s remain blocked; seven AWS invocation records are insufficient for broad token conclusions.

## References
- https://focus.finops.org/docs/specification/v1-5/features/ai-model-billing/
- https://focus.finops.org/docs/specification/v1-5/columns/cost-and-usage/sku-price-details/
- https://focus.finops.org/docs/specification/v1-5/columns/cost-and-usage/pricing-quantity/
- https://docs.aws.amazon.com/bedrock/latest/userguide/monitoring-runtime-metrics.html
- https://docs.aws.amazon.com/bedrock/latest/userguide/model-invocation-logging.html
- https://docs.aws.amazon.com/cur/latest/userguide/dataexports-create.html
- https://docs.databricks.com/aws/en/admin/system-tables/billing
- https://docs.databricks.com/aws/en/admin/system-tables/cost

This document corrects the architecture, not repository code. Implementation and customer requirements require separate verification.
