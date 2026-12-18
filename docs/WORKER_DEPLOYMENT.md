# FinOps worker: deployment and operations

For operators deploying DBX-FINOPS to staging or production. Phase 05.8-H.2, 18 Dec 2026. All values are placeholders.

The worker is a separate long-running process. It does not need FastAPI. It schedules due provider ingestion for tenants with an active customer session, claims leased jobs, runs them through the Databricks ingestion adapter, and bumps the publication version that browsers poll.

## Command

```bash
python -m cloud_recommender.workers.finops_worker
```

Run it from the backend virtual environment, with `backend/src` on `PYTHONPATH` or the package installed. The old `python -m cloud_recommender.services.databricks.worker_daemon` now delegates to this command. `backend/pyproject.toml` has no `[project.scripts]` section, so no console script is registered.

Exit codes:

| Code | Meaning |
|---|---|
| 0 | Clean stop (signal, stop file or `FINOPS_WORKER_MAX_TICKS`) |
| 1 | Unexpected failure |
| 2 | Startup refused: unsafe database identity, invalid `FINOPS_WORKER_*` value, or the fake provider requested in production |

## Environment variables

### Shared with the API (`core/config.Settings`)

| Variable | Required | Notes |
|---|---|---|
| `APP_ENV` | yes | `staging` or `production` in deployed environments. No `.env` file is read when `APP_ENV=testing`. |
| `DATABASE_URL` | yes | `postgresql+asyncpg://finops_worker_login:<from-key-vault>@<host>:5432/cloud_recommender` |
| `DB_SSL_MODE` | yes in prod | `verify-full` |
| `DB_RUNTIME_ROLE` | no | Default `finops_app_runtime` |
| `DB_ENFORCE_RUNTIME_ROLE` | no | Always on in staging and production; it cannot be set to false there. |
| `CONNECTION_KEY_PROVIDER`, `CONNECTION_ENCRYPTION_KEYS` or Key Vault settings | yes for real ingestion | Used to decrypt stored connection credentials. Use the same configuration as the API. |
| `LOG_LEVEL`, `LOG_FORMAT` | no | Use `LOG_FORMAT=json` in production. |

### Worker-specific (`workers/config.FinopsWorkerSettings`, environment only)

| Variable | Default | Notes |
|---|---|---|
| `FINOPS_WORKER_WORKER_ID` | `finops-worker-<host>-<pid>-<rand>` | Lease owner name. Allowed characters are letters, digits and `-_.:`. Use a stable ID per replica for clearer audits. |
| `FINOPS_WORKER_TICK_INTERVAL_SECONDS` | `5` | Time between scheduling and claim ticks. |
| `FINOPS_WORKER_CONCURRENCY` | `2` | Maximum in-flight jobs per tenant, and claim rounds per tick. |
| `FINOPS_WORKER_LEASE_SECONDS` | `120` | Job lease length. An expired lease is reclaimable by any instance. |
| `FINOPS_WORKER_SHUTDOWN_GRACE_SECONDS` | `30` | Time in-flight jobs get to finish after a stop request. |
| `FINOPS_WORKER_HEALTH_PORT` | `0` (off) | Localhost HTTP probe port. |
| `FINOPS_WORKER_HEALTH_HOST` | `127.0.0.1` | A non-loopback host is allowed but logged as a warning. |
| `FINOPS_WORKER_HEALTH_FILE` | unset | JSON status file, rewritten every tick. |
| `FINOPS_WORKER_STALE_AFTER_SECONDS` | `0` (= 3 × tick + 30 s) | Health turns unhealthy when the last tick is older than this. |
| `FINOPS_WORKER_SCHEDULER_ENABLED` | `true` | Whether this instance competes for scheduler leadership. Every instance still executes jobs. |
| `FINOPS_WORKER_SCHEDULER_LOCK_KEY` | fixed 63-bit key | Change it only to run two isolated deployments against one database. |
| `FINOPS_WORKER_RECOVER_LEASES_ON_START` | `true` | Requeue expired RUNNING leases at startup. |
| `FINOPS_WORKER_STOP_FILE` | unset | Graceful stop when this file appears. Useful where signals are unavailable. |
| `FINOPS_WORKER_EVENT_LOG_FILE` | unset | Sanitized JSON-lines tick and lifecycle log. |
| `FINOPS_WORKER_MAX_TICKS` | unset | Stop after N ticks. Intended for tests and one-shot runs. |

The test-only variables `FINOPS_FAKE_PROVIDER_ENABLED=1` and `FINOPS_FAKE_PROVIDER_LOG` switch to the instrumented fake provider. That requires `APP_ENV` to be `testing` or `development`. The worker never selects the fake provider under `staging` or `production`, and it refuses to start if one is injected under `APP_ENV=production`.

## Database identity requirements

Provision the roles as described in `docs/FINOPS_RUNTIME_DB_SECURITY.md`. The worker uses its own `finops_worker_login`. That role is LOGIN, NOSUPERUSER, NOBYPASSRLS, NOCREATEROLE and NOCREATEDB, and its only privilege is membership of the NOLOGIN `finops_app_runtime`.

Startup checks, in order:

1. The worker runs `validate_runtime_db_identity`. It fails closed in staging and production, and wherever runtime-role enforcement is on. Startup is refused if the login, or any role it can reach, is SUPERUSER, BYPASSRLS, CREATEROLE or a `pg_*_all_data` member; if the login is not a member of the runtime role; or if the effective role is not `finops_app_runtime`. The process exits with code 2 and logs `finops_worker_startup_refused` without the DSN.
2. Tenants are discovered only through `finops_schedulable_tenants()`, a SECURITY DEFINER function that returns tenant IDs only. Every later read and write runs under that tenant's RLS context.

Never point the worker at `MIGRATION_DATABASE_URL` or the server administrator.

## Scheduling behaviour

- **One scheduler.** Instances compete for a PostgreSQL session-level advisory lock on a dedicated connection. Only the holder enqueues scheduled work. If the holder dies or its connection drops, PostgreSQL releases the lock, and another instance takes over on its next tick (about 1 s in tests).
- **Many executors.** Every instance claims jobs. Exclusive execution per job comes from `FOR UPDATE SKIP LOCKED`, lease generations and fencing.
- **ACTIVE_SESSION_ONLY.** A tenant is scheduled only while it has a live presence lease, and presence is checked again before each job runs. After the last session expires, there are no new scheduled provider calls. Queued jobs are parked without using up attempts, and they resume when a customer returns.
- **Real provider path (`databricks` mode).**
  - Only `databricks_usage` (`system.billing.usage`) has an unattended fetcher. Other streams are never scheduled in this mode.
  - A connection is scheduled for usage ingestion only when its `integration_config.sql_ingestion_approved` is exactly `true`.
  - Even then, every statement needs a signed human approval token from the existing SQL approval gate. No standing approval provider is configured by default. Without a token, the job fails fast as `403 SQL_APPROVAL_REQUIRED` and is blocked, not retried, and no SQL is sent.
  - Wiring a standing approval policy is an owner decision.
- **Retention.** Retention purges of published batches run tenant by tenant under RLS.

## Health checks

| Probe | Healthy when |
|---|---|
| `GET http://127.0.0.1:<port>/healthz` | Returns 200 when the status is `running` and the last tick is fresh. Otherwise 503. |
| `GET /readyz` | Returns 200 after the first completed tick. |
| Health file | Holds the same JSON. |

The JSON payload includes:

- `worker_id`, `status`, `last_tick_at`, `last_heartbeat_at` and `ticks`
- `is_scheduler_leader` and `leader_since`
- `jobs_scheduled_total`, `jobs_executed_total` and `jobs_paused_inactive_total`
- `recovered_leases` and `released_leases_on_shutdown`
- `last_error` (sanitized)
- `db_identity`: role names and enforcement flags only

The payload contains no secrets and no tenant data.

On Kubernetes, use an exec or HTTP probe on `/healthz` for liveness and `/readyz` for readiness. On Azure Container Apps or App Service, expose the port on loopback only and use the health file through a sidecar, or use the platform's TCP probe.

## Scaling

- Run two or more replicas for availability. Only one schedules at a time, and all of them execute jobs.
- Size the database pool for replicas × (`DB_POOL_SIZE` + 1 leader connection).
- Raise `FINOPS_WORKER_CONCURRENCY` before adding replicas when a single tenant has many streams.
- Keep `FINOPS_WORKER_LEASE_SECONDS` above the longest expected job.

## Shutdown

| Platform | Graceful stop |
|---|---|
| Linux | `SIGTERM` or `SIGINT` |
| Windows | `CTRL_BREAK_EVENT` (SIGBREAK) or Ctrl+C sent to the process group, or `FINOPS_WORKER_STOP_FILE` |

On stop, the worker:

1. Stops claiming new work.
2. Lets the in-flight tick finish within `FINOPS_WORKER_SHUTDOWN_GRACE_SECONDS`, then cancels it. A cancelled job's transaction rolls back, so its claim returns to QUEUED.
3. Requeues any committed RUNNING leases it owns.
4. Releases scheduler leadership.
5. Writes `status=stopped` and exits 0.

A second signal skips the grace period.

A hard kill is also safe. Uncommitted claims roll back, the advisory lock is released, and the next instance requeues expired leases at startup.

## Logs

Structured `structlog` events include:

- `finops_worker_started`, `finops_worker_startup_refused` and `finops_worker_shutdown_complete`
- `scheduler_leadership_acquired`, `scheduler_leadership_lost` and `scheduler_leadership_released`
- `worker_recovered_expired_leases`, `worker_tick_failed` and `worker_lease_lost`

Error text passes through `workers.health.sanitize`, which strips DSN credentials, `key=value` secrets and PAT-like tokens. Credential resolution failures log only the exception type.

## Troubleshooting

| Symptom | Check |
|---|---|
| Exit code 2, `Unsafe database runtime identity` | The `DATABASE_URL` login is privileged or not a member of `finops_app_runtime`. Fix the role; do not disable enforcement. |
| `permission denied for function finops_schedulable_tenants` | Migration `2026_12_17_0032` or later has not been applied, or the runtime role was created after it. Re-run the grant as the migrator. |
| Healthy, but `jobs_scheduled_total` stays 0 | No tenant has a live presence lease (expected under ACTIVE_SESSION_ONLY), auto refresh is paused, the connection is disabled, or no stream is eligible. In databricks mode, the connection lacks `sql_ingestion_approved: true`. |
| Jobs end `BLOCKED_PERMISSION` with `SQL_APPROVAL_REQUIRED` | Expected without a human approval token. No SQL was sent. |
| Two instances, neither is leader | The leader connection cannot be opened. Check pool exhaustion and `pg_locks` for advisory locks held by a stale backend. |
| Stuck RUNNING rows | Wait for lease expiry, or restart a worker; startup recovery requeues expired leases. |
| Windows service manager cannot stop it gracefully | Use `FINOPS_WORKER_STOP_FILE`. `TerminateProcess` is a hard kill. |

## Verification

The following tests cover the worker:

- `backend/tests/test_phase_05_8h2_worker_subprocess.py` runs the real process against an isolated database and a restricted login. It covers:
  - privileged-identity refusal
  - call counts and intervals
  - zero calls after presence expiry
  - graceful stop on CTRL_BREAK or SIGTERM
  - restart lease recovery
  - single scheduler and failover
- `backend/tests/test_phase_05_8h2_worker_unit.py` covers configuration, sanitizing, provider-mode gating, the approval-gated fetcher and the health probe.

Evidence is in `docs/evidence/05_8h2/worker/`.
