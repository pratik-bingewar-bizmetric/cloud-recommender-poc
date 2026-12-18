# Phase 05.8-H.2: deployable worker acceptance (real subprocess, isolated database)

18 Dec 2026. Raw results: `worker_subprocess_results.json`, written by the test.

## Setup
- The worker under test is `python -m cloud_recommender.workers.finops_worker`, run as a real OS subprocess.
- **Database:** a temporary `finops_h2_wrk_<hex>` on localhost:5432, migrated to head as the administrator.
- **Worker login:** a temporary restricted LOGIN whose only privilege is membership of `finops_app_runtime`, with `DB_ENFORCE_RUNTIME_ROLE=true`.
- **Tenants:** two synthetic tenants. Each has one synthetic Databricks connection without a secret. Tenant A's interval override is 6 s.
- **Fake provider:** the env-gated fake provider (`FINOPS_FAKE_PROVIDER_ENABLED=1`, `APP_ENV=testing`).
- **Isolation:** no `.env` file is read. Outbound traffic goes to a dead proxy (127.0.0.1:9). Cloud CLI config paths are empty.
- **Worker settings:** 1 s tick, 20 s lease, 10 s shutdown grace.
- **Cleanup:** the database and the login are dropped at teardown. Confirmed: 0 `finops_h2_wrk_*` databases and roles remain.

Command: `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_phase_05_8h2_worker_subprocess.py -p no:cacheprovider -o timeout=300` gave **4 passed in 87 s**. The unit tests in `test_phase_05_8h2_worker_unit.py` gave **10 passed**.

## Results
| Scenario | Observation |
|---|---|
| Privileged identity | Superuser DSN: exit code 2 with `finops_worker_startup_refused` (SUPERUSER/BYPASSRLS). The DSN does not appear in the output. 0 provider calls. |
| Restricted identity | Health reports `session_user` as the temporary login, `current_user=finops_app_runtime`, `enforced=true`. |
| Active vs inactive tenant | Over 22 s, A made 4 calls with gaps of 6.53, 6.36 and 6.37 s (6 s interval). B (no presence) made 0 calls. Every call used A's own connection, and every claimed generation was unique. |
| Health | `/healthz` returned 200 and `/readyz` returned 200 on localhost. `is_scheduler_leader=true`. |
| Presence expiry | After A's lease expired: **0 provider calls** over the next 16 s. A job requeued after expiry stayed `QUEUED` with attempts unchanged, and `jobs_paused_inactive_total > 0`. |
| Graceful stop | `CTRL_BREAK_EVENT` to the process group (the Windows equivalent of SIGTERM; POSIX uses SIGTERM): exit 0. Health `status=stopped` and leadership released. A `worker_stopped` event was logged and 0 RUNNING rows remained. |
| Restart recovery | An injected committed RUNNING lease that had expired (owner `h2-dead-worker`) was requeued at startup (`recovered_leases=1`) and executed once by the new worker. After a hard kill (`taskkill /F`), 0 RUNNING rows remained because uncommitted claims roll back. A restarted worker resumed scheduled calls. |
| Duplicate scheduler | Two instances ran concurrently. Exactly 1 held the leader lock. Over 20 s there were 4 calls with gaps of 6.37, 6.28 and 6.27 s: no double scheduling, 0 duplicate job rows, unique generations. After the leader was hard-killed, the follower became leader in **1.06 s** and calls continued. |
