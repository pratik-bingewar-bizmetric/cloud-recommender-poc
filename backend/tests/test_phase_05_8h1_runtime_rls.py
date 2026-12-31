"""Phase 05.8-H.1 P0: runtime database identity and tenant RLS, verified on an isolated database.

Creates a throw-away PostgreSQL database plus two dedicated restricted LOGIN roles (API and worker)
that are members of the NOLOGIN ``finops_app_runtime`` role, migrates it to head as the
administrator, seeds two synthetic tenants as the administrator, then exercises the real
application engine/session layer (``db.session``) running as the restricted identities.
Everything this module creates is dropped at teardown. Needs a local PostgreSQL superuser
(the same server the rest of the suite uses); skips with a reason when it is not reachable.
"""

from __future__ import annotations

import os
import secrets
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

ADMIN_URL = os.environ.get(
    "RLS_ISOLATION_ADMIN_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/postgres"
)
BACKEND_DIR = Path(__file__).resolve().parents[1]
RUNTIME_ROLE = "finops_app_runtime"
TENANT_A = "h1-tenant-a"
TENANT_B = "h1-tenant-b"

pytestmark = pytest.mark.asyncio(loop_scope="module")


def _url(base: str, *, user: str | None = None, password: str | None = None, db: str) -> str:
    from sqlalchemy.engine import make_url

    u = make_url(base).set(database=db)
    if user is not None:
        u = u.set(username=user, password=password)
    return u.render_as_string(hide_password=False)


async def _admin_exec(sql: str, *, db: str = "postgres") -> None:
    eng = create_async_engine(_url(ADMIN_URL, db=db), isolation_level="AUTOCOMMIT")
    try:
        async with eng.connect() as conn:
            await conn.execute(text(sql))
    finally:
        await eng.dispose()


def _reset_app_db_layer() -> None:
    from cloud_recommender.core.config import get_settings
    from cloud_recommender.db import session as db_session

    get_settings.cache_clear()
    db_session._engine = None
    db_session._session_factory = None


@pytest.fixture(scope="module")
async def iso() -> AsyncIterator[dict[str, Any]]:
    suffix = secrets.token_hex(4)
    db_name = f"finops_h1_rls_{suffix}"
    api_login, worker_login = f"h1_api_login_{suffix}", f"h1_worker_login_{suffix}"
    api_pw, worker_pw = secrets.token_urlsafe(18), secrets.token_urlsafe(18)
    try:
        await _admin_exec("SELECT 1")
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"Local PostgreSQL administrator not reachable for isolated RLS DB: {exc!r}")

    saved_env = {k: os.environ.get(k) for k in ("DATABASE_URL", "DB_ENFORCE_RUNTIME_ROLE")}
    await _admin_exec(f'CREATE DATABASE "{db_name}"')
    try:
        await _admin_exec(
            f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='{RUNTIME_ROLE}') "
            f"THEN CREATE ROLE {RUNTIME_ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS; END IF; END $$;"
        )
        for login, pw in ((api_login, api_pw), (worker_login, worker_pw)):
            await _admin_exec(
                f"CREATE ROLE {login} LOGIN PASSWORD '{pw}' NOSUPERUSER NOBYPASSRLS NOCREATEROLE "
                f"NOCREATEDB INHERIT IN ROLE {RUNTIME_ROLE}"
            )
            await _admin_exec(f'GRANT CONNECT ON DATABASE "{db_name}" TO {login}')

        admin_db_url = _url(ADMIN_URL, db=db_name)
        env = {
            **os.environ,
            "APP_ENV": "testing",
            "DATABASE_URL": admin_db_url,
            "MIGRATION_DATABASE_URL": admin_db_url,
        }
        mig = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=BACKEND_DIR,
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert mig.returncode == 0, mig.stderr[-2000:]

        await _seed(admin_db_url)
        yield {
            "db": db_name,
            "admin_url": admin_db_url,
            "api_url": _url(ADMIN_URL, user=api_login, password=api_pw, db=db_name),
            "worker_url": _url(ADMIN_URL, user=worker_login, password=worker_pw, db=db_name),
            "api_login": api_login,
            "worker_login": worker_login,
        }
    finally:
        _reset_app_db_layer()
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        await _admin_exec(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
        for login in (api_login, worker_login):
            await _admin_exec(f"DROP ROLE IF EXISTS {login}")


async def _seed(admin_db_url: str) -> None:
    eng = create_async_engine(admin_db_url)
    try:
        async with eng.begin() as c:
            for t in (TENANT_A, TENANT_B):
                await c.execute(
                    text(
                        "INSERT INTO customer_refresh_settings (id, tenant_id) "
                        "VALUES (gen_random_uuid(), :t)"
                    ),
                    {"t": t},
                )
                for i in range(2 if t == TENANT_A else 3):
                    await c.execute(
                        text(
                            "INSERT INTO finops_ingestion_jobs (id, tenant_id, connection_id, "
                            "workspace_id, stream, status, next_run_at) VALUES (gen_random_uuid(), "
                            ":t, :c, :w, 'INVENTORY', 'COMPLETED', now())"
                        ),
                        {"t": t, "c": f"conn-{t}-{i}", "w": f"ws-{t}-{i}"},
                    )
                await c.execute(
                    text(
                        "INSERT INTO cloud_connections (owner_tid, owner_oid, provider, auth_method,"
                        " name, scope_id) VALUES (:t, 'user-1', 'azure', 'service_principal', "
                        ":n, :s)"
                    ),
                    {"t": t, "n": f"conn {t}", "s": str(uuid.uuid4())},
                )
                await c.execute(
                    text(
                        "INSERT INTO aws_s3_buckets (id, tenant_id, owner_key, connection_id, "
                        "account_id, bucket_name) VALUES (gen_random_uuid(), :t, :o, 'c', "
                        "'111122223333', :b)"
                    ),
                    {"t": t, "o": f"{t}:user-1", "b": f"bucket-{t}"},
                )
    finally:
        await eng.dispose()


def _use_app_engine(url: str) -> None:
    os.environ["DATABASE_URL"] = url
    os.environ["DB_ENFORCE_RUNTIME_ROLE"] = "true"
    _reset_app_db_layer()


TABLES = {
    "customer_refresh_settings": "tenant_id",
    "finops_ingestion_jobs": "tenant_id",
    "cloud_connections": "owner_tid",
    "aws_s3_buckets": "tenant_id",
}
EXPECTED = {
    TENANT_A: {
        "customer_refresh_settings": 1,
        "finops_ingestion_jobs": 2,
        "cloud_connections": 1,
        "aws_s3_buckets": 1,
    },
    TENANT_B: {
        "customer_refresh_settings": 1,
        "finops_ingestion_jobs": 3,
        "cloud_connections": 1,
        "aws_s3_buckets": 1,
    },
}


async def _visible(session: Any) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for table, col in TABLES.items():
        rows = (
            await session.execute(text(f"SELECT {col}, count(*) FROM {table} GROUP BY 1"))
        ).all()
        out[table] = {str(r[0]): int(r[1]) for r in rows}
    return out


async def test_restricted_identity_validated_and_privileged_login_rejected(
    iso: dict[str, Any],
) -> None:
    from cloud_recommender.db.session import get_session_factory, validate_runtime_db_identity

    _use_app_engine(iso["api_url"])
    async with get_session_factory()() as s:
        info = await validate_runtime_db_identity(s, enforce=True)
        assert info["validated"] and info["session_user"] == iso["api_login"]
        assert info["current_user"] == RUNTIME_ROLE

    # The administrator (superuser/BYPASSRLS) must be refused as an application identity.
    os.environ["DB_ENFORCE_RUNTIME_ROLE"] = "false"
    os.environ["DATABASE_URL"] = iso["admin_url"]
    _reset_app_db_layer()
    async with get_session_factory()() as s:
        with pytest.raises(RuntimeError, match="SUPERUSER|BYPASSRLS"):
            await validate_runtime_db_identity(s, enforce=True)


async def test_each_tenant_reads_only_its_own_rows_and_missing_context_fails_closed(
    iso: dict[str, Any],
) -> None:
    from cloud_recommender.db.session import get_session_factory, set_tenant_context

    _use_app_engine(iso["api_url"])
    sf = get_session_factory()
    for tenant in (TENANT_A, TENANT_B):
        async with sf() as s:
            await set_tenant_context(s, tenant)
            seen = await _visible(s)
        for table, counts in seen.items():
            assert counts == {tenant: EXPECTED[tenant][table]}, (tenant, table, counts)

    async with sf() as s:  # no tenant context at all
        seen = await _visible(s)
    assert all(not counts for counts in seen.values()), seen


async def test_cross_tenant_writes_are_denied_or_affect_zero_rows(iso: dict[str, Any]) -> None:
    from sqlalchemy.exc import DBAPIError

    from cloud_recommender.db.session import get_session_factory, set_tenant_context

    _use_app_engine(iso["api_url"])
    sf = get_session_factory()
    async with sf() as s:
        await set_tenant_context(s, TENANT_A)
        upd = await s.execute(
            text("UPDATE finops_ingestion_jobs SET status='DEAD_LETTER' WHERE tenant_id=:b"),
            {"b": TENANT_B},
        )
        dele = await s.execute(
            text("DELETE FROM cloud_connections WHERE owner_tid=:b"), {"b": TENANT_B}
        )
        assert upd.rowcount == 0 and dele.rowcount == 0  # type: ignore[attr-defined]
        await s.commit()

    async with sf() as s:
        await set_tenant_context(s, TENANT_A)
        with pytest.raises(DBAPIError, match="row-level security"):
            await s.execute(
                text(
                    "INSERT INTO aws_s3_buckets (id, tenant_id, owner_key, connection_id, "
                    "account_id, bucket_name) VALUES (gen_random_uuid(), :b, :o, 'c', '1', 'x')"
                ),
                {"b": TENANT_B, "o": f"{TENANT_B}:attacker"},
            )
        await s.rollback()

    async with sf() as s:
        await set_tenant_context(s, TENANT_A)
        with pytest.raises(DBAPIError, match="row-level security"):
            # Moving an own row into another tenant is also refused (WITH CHECK).
            await s.execute(
                text("UPDATE cloud_connections SET owner_tid=:b WHERE owner_tid=:a"),
                {"a": TENANT_A, "b": TENANT_B},
            )
        await s.rollback()

    admin = create_async_engine(iso["admin_url"])
    try:
        async with admin.connect() as c:
            b_jobs = (
                await c.execute(
                    text(
                        "SELECT count(*) FROM finops_ingestion_jobs "
                        "WHERE tenant_id=:b AND status='COMPLETED'"
                    ),
                    {"b": TENANT_B},
                )
            ).scalar()
            b_conn = (
                await c.execute(
                    text("SELECT count(*) FROM cloud_connections WHERE owner_tid=:b"),
                    {"b": TENANT_B},
                )
            ).scalar()
            a_conn = (
                await c.execute(
                    text("SELECT count(*) FROM cloud_connections WHERE owner_tid=:a"),
                    {"a": TENANT_A},
                )
            ).scalar()
    finally:
        await admin.dispose()
    assert (b_jobs, b_conn, a_conn) == (3, 1, 1)


async def test_context_survives_commit_and_never_leaks_through_pooled_connections(
    iso: dict[str, Any],
) -> None:
    from cloud_recommender.db.session import (
        bind_rls_tenant,
        get_engine,
        get_session_factory,
        set_tenant_context,
    )

    os.environ["DB_POOL_SIZE"] = "1"
    os.environ["DB_MAX_OVERFLOW"] = "0"
    try:
        _use_app_engine(iso["api_url"])
        sf = get_session_factory()
        assert get_engine().pool.size() == 1  # type: ignore[attr-defined]  # every session reuses the same physical connection

        async with sf() as s:
            await set_tenant_context(s, TENANT_A)
            assert (await _visible(s))["finops_ingestion_jobs"] == {TENANT_A: 2}
            await s.commit()  # new transaction: context is re-applied by the after_begin hook
            assert (await _visible(s))["finops_ingestion_jobs"] == {TENANT_A: 2}
            await s.rollback()
            assert (await _visible(s))["finops_ingestion_jobs"] == {TENANT_A: 2}

        async with sf() as s:  # same pooled connection, fresh session, no context
            assert (await _visible(s))["finops_ingestion_jobs"] == {}
            role = (await s.execute(text("SELECT current_user"))).scalar()
            assert role == RUNTIME_ROLE  # role persists for the pooled connection's lifetime

        token = bind_rls_tenant(TENANT_B)  # request-scoped binding (set by authentication)
        try:
            async with sf() as s:
                assert (await _visible(s))["finops_ingestion_jobs"] == {TENANT_B: 3}
        finally:
            from cloud_recommender.db.session import _rls_tenant

            _rls_tenant.reset(token)

        async with sf() as s:
            assert (await _visible(s))["finops_ingestion_jobs"] == {}
    finally:
        os.environ.pop("DB_POOL_SIZE", None)
        os.environ.pop("DB_MAX_OVERFLOW", None)


async def test_worker_identity_discovers_tenants_narrowly_and_processes_jobs(
    iso: dict[str, Any],
) -> None:
    from cloud_recommender.db.session import (
        get_session_factory,
        list_schedulable_tenant_ids,
        validate_runtime_db_identity,
    )
    from cloud_recommender.services.databricks.worker_daemon import FinopsWorkerDaemon
    from cloud_recommender.services.refresh_orchestrator import RefreshOrchestratorService

    _use_app_engine(iso["worker_url"])
    sf = get_session_factory()
    async with sf() as s:
        info = await validate_runtime_db_identity(s, enforce=True)
        assert info["session_user"] == iso["worker_login"]
        tenants = set(await list_schedulable_tenant_ids(s))
        assert {TENANT_A, TENANT_B} <= tenants
        # The directory exposes identifiers only; tables stay closed without tenant context.
        assert (await _visible(s))["finops_ingestion_jobs"] == {}

    handled: list[str] = []

    async def fake_provider_handler(_session: Any, claimed: Any) -> str:
        handled.append(claimed.tenant_id)
        return "COMPLETED"

    now = datetime.now(UTC)
    async with sf() as s:
        hb = await RefreshOrchestratorService().record_heartbeat(
            s, tenant_id=TENANT_A, user_id="u-a", session_id="tab-a", now=now
        )
        await s.commit()
    assert hb.active_sessions_count == 1

    async with sf() as s:
        from cloud_recommender.db.session import set_tenant_context

        await set_tenant_context(s, TENANT_A)
        await s.execute(
            text(
                "UPDATE finops_ingestion_jobs SET status='QUEUED', next_run_at=now() - interval '5 minutes' "
                "WHERE tenant_id=:a"
            ),
            {"a": TENANT_A},
        )
        await s.commit()

    daemon = FinopsWorkerDaemon(session_factory=sf, job_handler=fake_provider_handler)
    async with sf() as s:
        result = await daemon.process_one_for_tenant(s, tenant_id=TENANT_A, now=now)
        await s.commit()
    assert result == "COMPLETED" and handled == [TENANT_A]

    # Tenant B has no active session: nothing of B's is processed by the restricted worker.
    async with sf() as s:
        await daemon.process_one_for_tenant(s, tenant_id=TENANT_B, now=now)
        await s.commit()
    assert TENANT_B not in handled


async def test_api_request_runs_as_restricted_login_with_tenant_bound_rls(
    iso: dict[str, Any],
) -> None:
    from httpx import ASGITransport, AsyncClient

    from cloud_recommender.core.auth import AuthenticatedUser, get_current_user
    from cloud_recommender.core.config import get_settings
    from cloud_recommender.main import create_app

    _use_app_engine(iso["api_url"])
    app = create_app()
    scopes = list(get_settings().entra_required_scopes)
    users = {
        TENANT_A: AuthenticatedUser(
            sub="ua", oid="ua", tid=TENANT_A, roles=["FinOpsAdmin"], scopes=scopes
        ),
        TENANT_B: AuthenticatedUser(
            sub="ub", oid="ub", tid=TENANT_B, roles=["FinOpsAdmin"], scopes=scopes
        ),
    }
    seen: dict[str, Any] = {}
    for tenant, user in users.items():
        app.dependency_overrides[get_current_user] = lambda u=user: u
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
            r = await client.get("/api/v1/refresh/settings")
            assert r.status_code == 200, r.text
            seen[tenant] = r.json()
    assert seen[TENANT_A]["tenant_id"] == TENANT_A and seen[TENANT_B]["tenant_id"] == TENANT_B

    admin = create_async_engine(iso["admin_url"])
    try:
        async with admin.connect() as c:
            users_on_db = {
                r[0]
                for r in (
                    await c.execute(
                        text("SELECT usename FROM pg_stat_activity WHERE datname=:d"),
                        {"d": iso["db"]},
                    )
                ).all()
            }
    finally:
        await admin.dispose()
    assert iso["api_login"] in users_on_db  # the API's pooled connections use the restricted login


async def test_authenticated_request_binds_its_tenant_for_rls_without_explicit_context(
    iso: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """get_current_user binds the caller's tenant; a route that never sets context is still scoped."""
    from fastapi import Depends
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy.ext.asyncio import AsyncSession

    from cloud_recommender.core import auth as auth_mod
    from cloud_recommender.core.auth import AuthenticatedUser, get_current_user
    from cloud_recommender.db.session import get_db_session
    from cloud_recommender.main import create_app

    _use_app_engine(iso["api_url"])
    app = create_app()

    @app.get("/__h1_probe")
    async def probe(
        _user: AuthenticatedUser = Depends(get_current_user),
        db: AsyncSession = Depends(get_db_session),
    ) -> dict[str, Any]:
        return dict((await _visible(db)).items())

    for tenant in (TENANT_A, TENANT_B):
        user = AuthenticatedUser(sub=f"u-{tenant}", oid=f"u-{tenant}", tid=tenant)

        async def _fake_resolve(*_a: Any, _u: AuthenticatedUser = user, **_k: Any) -> Any:
            return _u

        monkeypatch.setattr(auth_mod, "_resolve_current_user", _fake_resolve)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
            r = await client.get("/__h1_probe")
        assert r.status_code == 200, r.text
        for table, counts in r.json().items():
            assert counts == {tenant: EXPECTED[tenant][table]}, (tenant, table, counts)
