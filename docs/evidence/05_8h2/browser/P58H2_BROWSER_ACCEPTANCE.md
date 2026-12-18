# Phase 05.8-H.2: isolated browser acceptance

18 Dec 2026. The final run (run 4) **passed 57 of 57 checks in 364 s**.

- **Raw results:** `p58h2_results.json`, `p58h2_spec_run4.log` and `worker_events.jsonl`
- **Screenshots:** `01`–`05`, plus `02b` (viewer)
- **Earlier runs:** `p58h2_spec_run1..3.log`, kept for honesty. Their failures were harness issues, covered below.

## Environment

- **Database:** a temporary `finops_h2_e2e_*` database, migrated to head (`2026_12_17_0033`).
- **Runtime identity:** a restricted LOGIN that is only a member of `finops_app_runtime`, with `DB_ENFORCE_RUNTIME_ROLE=true` for both the API and the worker.
- **Processes:**
  - real uvicorn on :8132 with `--timeout-keep-alive 75`
  - Next.js dev server on :3132
  - headless Chrome
  - the worker, run as `python -m cloud_recommender.workers.finops_worker` with the env-gated fake provider
- **Users:**
  - alice and adam: FinOpsAdmin
  - ana: FinOpsAnalyst
  - vera: viewer, with no FinOps role
  - bob: tenant B
- **Isolation:**
  - outbound traffic sent to a dead proxy
  - no `.env` loaded
  - cloud CLIs removed from PATH; `CLOUDSDK_CONFIG` pointed at an empty directory
  - 0 browser requests outside the isolated origin
- **Cleanup:** the database and role were dropped.

## Key measurements

| Measurement | Result |
|---|---|
| Worker publication to DOM (5 s version poll) | 0.8 / 2.9 / 4.6 s (min / p50 / max), n=5 |
| Manual refresh to another user's tab | 0.46 s after the trigger response |
| Single-tab poll cadence | 20 polls in 95 s, gaps of 5 s. Only `/refresh/version` is polled. |
| Two tabs in one browser (BroadcastChannel) | 8 polls in 40 s, against about 16 for two independent tabs |
| Signed-out tab | 0 requests in 20 s (no heartbeat, poll or SSE) |
| Hidden tab | 0 polls and 0 visible heartbeats |

## Viewer and analyst contract

| User | Request | Outcome |
|---|---|---|
| Viewer | `persisted_data` | 200. Version bumped and no job was enqueued. The UI sends `persisted_data`. |
| Viewer | `provider_ingestion` | 403 `INSUFFICIENT_ROLE_FOR_PROVIDER_REFRESH` |
| Analyst | `provider_ingestion` | 200. One `ai_metrics` job was enqueued and `dbu_usage` was reported as approval required (`sql_approved=false`). The worker executed that generation once. |

## Harness findings (runs 1–3)

- **Synthetic connections not shared.** They needed `organization_shared: true`, otherwise non-owners got 404.
- **Stale-lease injection already expired.** It now injects a lease that has already expired.
- **Keep-alive race.** Uvicorn's default 5 s keep-alive equals the poll period, so the Next.js proxy hit `socket hang up`.
- **Developer gcloud credentials reached the API.** `gcp_inventory` shelled out to the developer's `gcloud` CLI, which made `/connections` take about 7 s and saturated the browser's six HTTP/1.1 connections.
