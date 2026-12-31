"""Phase 05.8-H.2: the deployable worker as a REAL subprocess against an isolated database.

Creates a throw-away PostgreSQL database plus a restricted LOGIN role that is a member of the
NOLOGIN ``finops_app_runtime`` role, migrates it to head as the administrator, seeds two synthetic
tenants, then runs ``python -m cloud_recommender.workers.finops_worker`` with the env-gated fake
provider (no network: outbound proxy is a dead port, no ``.env`` is read under APP_ENV=testing).
Asserts provider call counts and timestamps, presence-expiry => zero calls, graceful shutdown,
restart lease recovery and single-scheduler protection. Everything created is dropped at teardown.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

asyncpg = pytest.importorskip("asyncpg")

ADMIN_DSN = os.environ.get(
    "RLS_ISOLATION_ADMIN_DSN", "postgresql://postgres:postgres@localhost:5432/postgres"
)
BACKEND_DIR = Path(__file__).resolve().parents[1]
RUNTIME_ROLE = "finops_app_runtime"
TENANT_A = "h2-tenant-a"
TENANT_B = "h2-tenant-b"
INTERVAL_A = 6  # seconds (per-connection override for token_telemetry / ai_metrics)
TICK = 1.0
IS_WINDOWS = sys.platform == "win32"
EVIDENCE_DIR = BACKEND_DIR.parent / "docs" / "evidence" / "05_8h2" / "worker"

pytestmark = pytest.mark.asyncio(loop_scope="module")

_INHERIT = (
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "PATH",
    "TEMP",
    "TMP",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "LOCALAPPDATA",
    "APPDATA",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "PROGRAMDATA",
)


def _dsn(db: str, user: str | None = None, pw: str | None = None) -> str:
    base, _ = ADMIN_DSN.rsplit("/", 1)
    if user is not None:
        scheme, rest = base.split("://", 1)
        host = rest.split("@", 1)[1]
        base = f"{scheme}://{user}:{pw}@{host}"
    return f"{base}/{db}"


async def _admin(sql: str, *args: Any, db: str = "postgres") -> Any:
    conn = await asyncpg.connect(_dsn(db) if db != "postgres" else ADMIN_DSN)
    try:
        if sql.lstrip().lower().startswith("select"):
            return [dict(r) for r in await conn.fetch(sql, *args)]
        return await conn.execute(sql, *args)
    finally:
        await conn.close()


@pytest.fixture(scope="module")
async def iso(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[dict[str, Any]]:
    try:
        await _admin("SELECT 1")
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"Local PostgreSQL administrator not reachable: {exc!r}")
    suffix = secrets.token_hex(4)
    db = f"finops_h2_wrk_{suffix}"
    login, pw = f"finops_h2_wrk_login_{suffix}", secrets.token_hex(16)
    run_dir = tmp_path_factory.mktemp("h2_worker")
    await _admin(f'CREATE DATABASE "{db}"')
    try:
        await _admin(
            f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='{RUNTIME_ROLE}') "
            f"THEN CREATE ROLE {RUNTIME_ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS; END IF; END $$;"
        )
        await _admin(
            f"CREATE ROLE {login} LOGIN PASSWORD '{pw}' NOSUPERUSER NOBYPASSRLS NOCREATEROLE "
            f"NOCREATEDB INHERIT IN ROLE {RUNTIME_ROLE}"
        )
        await _admin(f'GRANT CONNECT ON DATABASE "{db}" TO {login}')
        admin_sa = _dsn(db).replace("postgresql://", "postgresql+asyncpg://")
        mig = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=BACKEND_DIR,
            env={
                **_base_env(run_dir),
                "DATABASE_URL": admin_sa,
                "MIGRATION_DATABASE_URL": admin_sa,
            },
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert mig.returncode == 0, mig.stderr[-2000:]
        conns = await _seed(db)
        yield {
            "db": db,
            "login": login,
            "worker_url": _dsn(db, login, pw).replace("postgresql://", "postgresql+asyncpg://"),
            "admin_url": admin_sa,
            "run_dir": run_dir,
            "conns": conns,
        }
    finally:
        await _admin("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname=$1", db)
        await _admin(f'DROP DATABASE IF EXISTS "{db}" WITH (FORCE)')
        await _admin(f"DROP ROLE IF EXISTS {login}")


async def _seed(db: str) -> dict[str, str]:
    conn = await asyncpg.connect(_dsn(db))
    out: dict[str, str] = {}
    try:
        for t in (TENANT_A, TENANT_B):
            cid = uuid.uuid4()
            out[t] = str(cid)
            await conn.execute(
                "INSERT INTO cloud_connections (id, owner_tid, owner_oid, provider, auth_method, "
                "name, scope_id, integration_config, status) VALUES ($1,$2,'synthetic-owner',"
                "'databricks','pat',$3,$4,$5::jsonb,'connected')",
                cid,
                t,
                f"Synthetic {t}",
                f"ws-{t}",
                json.dumps({"synthetic": True, "worker_streams": ["ai_metrics"]}),
            )
            await conn.execute(
                "INSERT INTO customer_refresh_settings (id, tenant_id, connection_overrides_json) "
                "VALUES (gen_random_uuid(), $1, $2::jsonb)",
                t,
                json.dumps({str(cid): {"token_telemetry": INTERVAL_A if t == TENANT_A else 30}}),
            )
    finally:
        await conn.close()
    return out


def _base_env(run_dir: Path) -> dict[str, str]:
    env = {k: os.environ[k] for k in _INHERIT if k in os.environ}
    empty = run_dir / "empty_home"
    empty.mkdir(parents=True, exist_ok=True)
    env.update(
        {
            "APP_ENV": "testing",
            "LLM_PROVIDER": "mock",
            "DATABRICKS_LLM_PROVIDER": "disabled",
            "CATALOG_OFFLINE_MODE": "true",
            "HTTP_PROXY": "http://127.0.0.1:9",
            "HTTPS_PROXY": "http://127.0.0.1:9",
            "ALL_PROXY": "http://127.0.0.1:9",
            "NO_PROXY": "localhost,127.0.0.1",
            "AWS_CONFIG_FILE": str(empty / "aws_config_absent"),
            "AWS_SHARED_CREDENTIALS_FILE": str(empty / "aws_credentials_absent"),
            "AWS_EC2_METADATA_DISABLED": "true",
            "AZURE_CONFIG_DIR": str(empty / "azure"),
            "DATABRICKS_CONFIG_FILE": str(empty / "databrickscfg_absent"),
            "PYTHONUNBUFFERED": "1",
            "PYTHONPATH": str(BACKEND_DIR / "src"),
        }
    )
    return env


class Worker:
    def __init__(self, iso: dict[str, Any], tag: str, **overrides: str) -> None:
        rd: Path = iso["run_dir"]
        self.tag = tag
        self.health_file = rd / f"{tag}.health.json"
        self.event_log = rd / f"{tag}.events.jsonl"
        self.log_path = rd / f"{tag}.log"
        self.calls_path = rd / "provider_calls.jsonl"
        self.port = _free_port()
        env = _base_env(rd)
        env.update(
            {
                "DATABASE_URL": iso["worker_url"],
                "DB_ENFORCE_RUNTIME_ROLE": "true",
                "FINOPS_FAKE_PROVIDER_ENABLED": "1",
                "FINOPS_FAKE_PROVIDER_LOG": str(self.calls_path),
                "FINOPS_WORKER_WORKER_ID": f"h2-{tag}",
                "FINOPS_WORKER_TICK_INTERVAL_SECONDS": str(TICK),
                "FINOPS_WORKER_LEASE_SECONDS": "20",
                "FINOPS_WORKER_SHUTDOWN_GRACE_SECONDS": "10",
                "FINOPS_WORKER_HEALTH_PORT": str(self.port),
                "FINOPS_WORKER_HEALTH_FILE": str(self.health_file),
                "FINOPS_WORKER_EVENT_LOG_FILE": str(self.event_log),
            }
        )
        env.update(overrides)
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if IS_WINDOWS else 0  # type: ignore[attr-defined,unused-ignore]
        self._log = self.log_path.open("ab")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "cloud_recommender.workers.finops_worker"],
            cwd=str(BACKEND_DIR),
            env=env,
            stdout=self._log,
            stderr=subprocess.STDOUT,
            creationflags=flags,
        )

    def health(self) -> dict[str, Any]:
        try:
            return json.loads(self.health_file.read_text(encoding="utf-8"))  # type: ignore[no-any-return]
        except (OSError, ValueError):
            return {}

    def http(self, path: str) -> tuple[int, dict[str, Any]]:
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                f"http://127.0.0.1:{self.port}{path}", timeout=3
            ) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def events(self) -> list[dict[str, Any]]:
        if not self.event_log.exists():
            return []
        return [json.loads(x) for x in self.event_log.read_text("utf-8").splitlines() if x.strip()]

    def output(self) -> str:
        if not self._log.closed:
            self._log.flush()
        return self.log_path.read_text("utf-8", errors="replace")

    def graceful_stop(self, timeout: float = 25) -> int:
        if IS_WINDOWS:
            os.kill(self.proc.pid, signal.CTRL_BREAK_EVENT)  # type: ignore[attr-defined,unused-ignore]
        else:
            self.proc.send_signal(signal.SIGTERM)
        try:
            return self.proc.wait(timeout=timeout)
        finally:
            self._log.close()

    def hard_kill(self) -> None:
        if IS_WINDOWS:
            subprocess.run(
                ["taskkill", "/PID", str(self.proc.pid), "/T", "/F"], capture_output=True
            )
        else:
            self.proc.kill()
        self.proc.wait(timeout=15)
        self._log.close()

    def ensure_dead(self) -> None:
        if self.proc.poll() is None:
            self.hard_kill()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _calls(iso: dict[str, Any]) -> list[dict[str, Any]]:
    p: Path = iso["run_dir"] / "provider_calls.jsonl"
    if not p.exists():
        return []
    out = [json.loads(x) for x in p.read_text("utf-8").splitlines() if x.strip()]
    for c in out:
        c["_ts"] = datetime.fromisoformat(c["ts"])
    return out


async def _wait_for(cond: Callable[[], bool], timeout: float, step: float = 0.25) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cond():
            return True
        await asyncio.sleep(step)
    return cond()


async def _db_now(iso: dict[str, Any]) -> datetime:
    return (await _admin("SELECT now() AS n", db=iso["db"]))[0]["n"]  # type: ignore[no-any-return]


async def _set_presence(iso: dict[str, Any], tenant: str, *, active: bool) -> None:
    if active:
        await _admin(
            "INSERT INTO customer_active_sessions (id, tenant_id, session_id, user_id, "
            "visibility_state, expires_at) VALUES (gen_random_uuid(), $1, $2, 'synthetic-user', "
            "'visible', now() + interval '10 minutes')",
            tenant,
            f"tab-{secrets.token_hex(3)}",
            db=iso["db"],
        )
    else:
        await _admin(
            "UPDATE customer_active_sessions SET expires_at = now() - interval '1 second' "
            "WHERE tenant_id=$1",
            tenant,
            db=iso["db"],
        )


async def _reset(iso: dict[str, Any]) -> None:
    for t in (
        "customer_active_sessions",
        "finops_ingestion_batches",
        "finops_ingestion_jobs",
        "finops_refresh_history",
    ):
        await _admin(f"DELETE FROM {t}", db=iso["db"])
    (iso["run_dir"] / "provider_calls.jsonl").unlink(missing_ok=True)


def _gaps(calls: list[dict[str, Any]]) -> list[float]:
    ts = sorted(c["_ts"] for c in calls)
    return [round((b - a).total_seconds(), 2) for a, b in zip(ts, ts[1:], strict=False)]


RESULTS: dict[str, Any] = {}


def _record(name: str, **data: Any) -> None:
    RESULTS[name] = data
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    (EVIDENCE_DIR / "worker_subprocess_results.json").write_text(
        json.dumps(RESULTS, indent=2, default=str), encoding="utf-8"
    )


# --------------------------------------------------------------------------------------------- 1
async def test_worker_refuses_privileged_database_identity(iso: dict[str, Any]) -> None:
    w = Worker(iso, "refuse", DATABASE_URL=iso["admin_url"])
    try:
        rc = w.proc.wait(timeout=60)
    finally:
        w.ensure_dead()
    out = w.output()
    assert rc == 2, out[-2000:]
    assert "finops_worker_startup_refused" in out and "SUPERUSER" in out
    assert "postgres:postgres@" not in out and "password" not in out.lower()
    assert w.health().get("status") == "failed"
    assert _calls(iso) == []
    _record("refuses_privileged_identity", exit_code=rc, provider_calls=0)


# --------------------------------------------------------------------------------------------- 2
async def test_active_tenant_scheduled_inactive_never_and_presence_expiry_stops_calls(
    iso: dict[str, Any],
) -> None:
    await _reset(iso)
    await _set_presence(iso, TENANT_A, active=True)  # B has settings + connection, no presence
    w = Worker(iso, "w1")
    try:
        assert await _wait_for(lambda: w.health().get("status") == "running", 60), w.output()[
            -3000:
        ]
        h = w.health()
        assert h["db_identity"]["session_user"] == iso["login"]
        assert h["db_identity"]["current_user"] == RUNTIME_ROLE and h["db_identity"]["enforced"]
        assert h["provider_mode"] == "fake"

        t_start = datetime.now(UTC)
        await asyncio.sleep(22)
        active_calls = _calls(iso)
        a_calls = [c for c in active_calls if c["tenant_id"] == TENANT_A]
        b_calls = [c for c in active_calls if c["tenant_id"] == TENANT_B]
        gaps_a = _gaps(a_calls)
        assert 3 <= len(a_calls) <= 5, (len(a_calls), gaps_a)
        assert all(g >= INTERVAL_A - 0.5 for g in gaps_a), gaps_a
        assert b_calls == []
        assert all(c["connection_id"] == iso["conns"][TENANT_A] for c in a_calls)
        assert len({(c["job_id"], c["claimed_generation"]) for c in a_calls}) == len(a_calls)

        code, body = w.http("/healthz")
        assert code == 200 and body["is_scheduler_leader"] is True and body["ticks"] > 5
        assert w.http("/readyz")[0] == 200

        # Presence expires (last tab gone): zero new scheduled provider calls afterwards.
        await _set_presence(iso, TENANT_A, active=False)
        t_exp = datetime.now(UTC)
        await asyncio.sleep(4)
        attempts_before = (
            await _admin(
                "SELECT attempts FROM finops_ingestion_jobs WHERE tenant_id=$1",
                TENANT_A,
                db=iso["db"],
            )
        )[0]["attempts"]
        # A job queued just before the customer went inactive must stay parked.
        await _admin(
            "UPDATE finops_ingestion_jobs SET status='QUEUED', next_run_at=now(), "
            "requested_generation=requested_generation+1 WHERE tenant_id=$1",
            TENANT_A,
            db=iso["db"],
        )
        await asyncio.sleep(12)
        after = [c for c in _calls(iso) if c["_ts"] > t_exp + timedelta(seconds=TICK + 1)]
        jobs = await _admin(
            "SELECT status, attempts FROM finops_ingestion_jobs WHERE tenant_id=$1",
            TENANT_A,
            db=iso["db"],
        )
        assert after == [], after
        assert [j["status"] for j in jobs] == ["QUEUED"] and jobs[0][
            "attempts"
        ] == attempts_before, jobs
        assert w.health()["jobs_paused_inactive_total"] > 0

        rc = w.graceful_stop()
        out = w.output()
        assert rc == 0, out[-3000:]
        assert "finops_worker_shutdown_complete" in out
        h = w.health()
        assert h["status"] == "stopped" and h["is_scheduler_leader"] is False
        assert any(e["event"] == "worker_stopped" for e in w.events())
        running = await _admin(
            "SELECT count(*) AS n FROM finops_ingestion_jobs WHERE status='RUNNING'", db=iso["db"]
        )
        assert running[0]["n"] == 0
        assert "postgres:postgres@" not in out and iso["worker_url"].split("@")[0] not in out
        _record(
            "active_vs_inactive_and_presence_expiry",
            window_seconds=22,
            tenant_a_calls=len(a_calls),
            tenant_a_gaps_seconds=gaps_a,
            tenant_b_calls=len(b_calls),
            calls_after_presence_expiry=len(after),
            queued_job_after_expiry=jobs,
            graceful_exit_code=rc,
            signal="CTRL_BREAK_EVENT (Windows SIGTERM analog)" if IS_WINDOWS else "SIGTERM",
            started=t_start.isoformat(),
        )
    finally:
        w.ensure_dead()


# --------------------------------------------------------------------------------------------- 3
async def test_restart_recovers_expired_leases_and_resumes(iso: dict[str, Any]) -> None:
    await _set_presence(iso, TENANT_A, active=True)
    # A crashed worker left a committed RUNNING lease that has already expired.
    await _admin(
        "UPDATE finops_ingestion_jobs SET status='RUNNING', lease_owner='h2-dead-worker', "
        "lease_expires_at=now() - interval '1 minute', next_run_at=now() WHERE tenant_id=$1",
        TENANT_A,
        db=iso["db"],
    )
    job_id = str(
        (
            await _admin(
                "SELECT id FROM finops_ingestion_jobs WHERE tenant_id=$1", TENANT_A, db=iso["db"]
            )
        )[0]["id"]
    )
    before = len(_calls(iso))
    w = Worker(iso, "w2")
    try:
        assert await _wait_for(lambda: w.health().get("status") == "running", 60), w.output()[
            -3000:
        ]
        assert w.health()["recovered_leases"] == 1
        assert await _wait_for(lambda: len(_calls(iso)) > before, 15)
        first = _calls(iso)[before]
        assert first["job_id"] == job_id and first["worker_id"] == "h2-w2"
        # Hard crash mid-life (no graceful path), then restart: no stuck lease, work continues.
        w.hard_kill()
        stuck = await _admin(
            "SELECT count(*) AS n FROM finops_ingestion_jobs WHERE status='RUNNING'", db=iso["db"]
        )
        n_before_restart = len(_calls(iso))
        w3 = Worker(iso, "w3")
        try:
            assert await _wait_for(lambda: w3.health().get("status") == "running", 60)
            assert await _wait_for(lambda: len(_calls(iso)) > n_before_restart, INTERVAL_A + 10)
            rc = w3.graceful_stop()
            assert rc == 0, w3.output()[-2000:]
        finally:
            w3.ensure_dead()
        _record(
            "restart_recovery",
            recovered_leases=1,
            recovered_job_executed_by="h2-w2",
            running_rows_after_hard_kill=stuck[0]["n"],
            restart_resumed_calls=len(_calls(iso)) - n_before_restart,
        )
    finally:
        w.ensure_dead()


# --------------------------------------------------------------------------------------------- 4
async def test_two_instances_single_scheduler_no_double_scheduling_and_failover(
    iso: dict[str, Any],
) -> None:
    await _reset(iso)
    await _set_presence(iso, TENANT_A, active=True)
    w4, w5 = Worker(iso, "w4"), Worker(iso, "w5")
    try:
        assert await _wait_for(
            lambda: (
                w4.health().get("status") == "running" and w5.health().get("status") == "running"
            ),
            60,
        )
        await asyncio.sleep(20)
        leaders = [w for w in (w4, w5) if w.health().get("is_scheduler_leader")]
        assert len(leaders) == 1, [w.health() for w in (w4, w5)]
        calls = [c for c in _calls(iso) if c["tenant_id"] == TENANT_A]
        gaps = _gaps(calls)
        assert 3 <= len(calls) <= 4, (len(calls), gaps)
        assert all(g >= INTERVAL_A - 0.5 for g in gaps), gaps
        assert len({(c["job_id"], c["claimed_generation"]) for c in calls}) == len(calls)
        dup = await _admin(
            "SELECT count(*) AS n FROM (SELECT tenant_id, connection_id, workspace_id, stream "
            "FROM finops_ingestion_jobs GROUP BY 1,2,3,4 HAVING count(*) > 1) d",
            db=iso["db"],
        )
        assert dup[0]["n"] == 0
        executors = sorted({c["worker_id"] for c in calls})

        leader = leaders[0]
        follower = w5 if leader is w4 else w4
        leader.hard_kill()
        t_kill = datetime.now(UTC)
        assert await _wait_for(lambda: follower.health().get("is_scheduler_leader") is True, 15)
        took_over = (datetime.now(UTC) - t_kill).total_seconds()
        n0 = len(calls)
        assert await _wait_for(
            lambda: len([c for c in _calls(iso) if c["tenant_id"] == TENANT_A]) > n0,
            INTERVAL_A + 10,
        )
        rc = follower.graceful_stop()
        assert rc == 0
        _record(
            "single_scheduler",
            window_seconds=20,
            leaders=1,
            tenant_a_calls=len(calls),
            gaps_seconds=gaps,
            duplicate_job_rows=0,
            executors=executors,
            failover_seconds=round(took_over, 2),
        )
    finally:
        w4.ensure_dead()
        w5.ensure_dead()
