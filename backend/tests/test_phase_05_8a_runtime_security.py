"""Phase 05.8A: Runtime Database Security & Tenant Isolation tests against real PostgreSQL."""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from cloud_recommender.api.connection_deps import get_connection_manager
from cloud_recommender.core.auth import AuthenticatedUser, get_current_user, owner_key_for
from cloud_recommender.core.config import get_settings
from cloud_recommender.db import session as db_session_mod
from cloud_recommender.db.models import BillingUsageRecordModel
from cloud_recommender.db.session import (
    RlsSession,
    enforce_runtime_role,
    get_db_session,
    get_runtime_db_session,
    set_tenant_context,
)
from cloud_recommender.services.databricks.tenant_scope import enforce_finops_tenant_scope

_EXPECTED_RLS_TABLES: tuple[str, ...] = (
    "billing_usage_records",
    "billing_price_records",
    "databricks_ingestion_checkpoints",
    "databricks_job_snapshots",
    "databricks_compute_snapshots",
    "databricks_ai_invocation_records",
    "databricks_optimization_recommendations",
    "finops_ingestion_jobs",
    "finops_ingestion_batches",
    "finops_resource_history",
    "finops_alert_events",
)


@pytest.mark.asyncio
async def test_phase_05_8a_all_11_tables_have_rls_and_runtime_role() -> None:
    """Verify all 11 tenant-scoped tables have RLS enabled, forced, and tenant_isolation_policy."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url)
    sf = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=RlsSession)

    try:
        async with sf() as s:
            policy_rows = (
                await s.execute(
                    text(
                        "SELECT tablename, policyname FROM pg_policies "
                        "WHERE schemaname = 'public' AND policyname = 'tenant_isolation_policy'"
                    )
                )
            ).fetchall()
            policy_tables = {r[0] for r in policy_rows}
            assert set(_EXPECTED_RLS_TABLES).issubset(policy_tables), (
                f"Missing RLS policies on: {set(_EXPECTED_RLS_TABLES) - policy_tables}"
            )

            cls_rows = (
                await s.execute(
                    text(
                        "SELECT relname, relrowsecurity, relforcerowsecurity "
                        "FROM pg_class c "
                        "JOIN pg_namespace n ON n.oid = c.relnamespace "
                        "WHERE n.nspname = 'public' AND relkind = 'r' "
                        "AND relname = ANY(:tables)"
                    ),
                    {"tables": list(_EXPECTED_RLS_TABLES)},
                )
            ).fetchall()
            assert len(cls_rows) == len(_EXPECTED_RLS_TABLES)
            for tbl, rls_enabled, rls_forced in cls_rows:
                assert rls_enabled is True, f"{tbl} missing ENABLE ROW LEVEL SECURITY"
                assert rls_forced is True, f"{tbl} missing FORCE ROW LEVEL SECURITY"

            role_row = (
                await s.execute(
                    text(
                        "SELECT rolsuper, rolbypassrls FROM pg_roles "
                        "WHERE rolname = 'finops_app_runtime'"
                    )
                )
            ).fetchone()
            assert role_row is not None
            assert role_row[0] is False
            assert role_row[1] is False
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_phase_05_8a_runtime_role_session_and_pool_reset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify get_runtime_db_session, db_enforce_runtime_role, and pool_size=1 SET LOCAL reset."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_size=1, max_overflow=0)
    sf = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=RlsSession)

    monkeypatch.setattr(db_session_mod, "_engine", engine)
    monkeypatch.setattr(db_session_mod, "_session_factory", sf)

    try:
        # 1. get_runtime_db_session sets current_user == finops_app_runtime while session_user stays conn user
        async for rt_session in get_runtime_db_session():
            row = (
                await rt_session.execute(
                    text(
                        "SELECT current_user, session_user, "
                        "(SELECT rolsuper FROM pg_roles WHERE rolname = current_user), "
                        "(SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user)"
                    )
                )
            ).fetchone()
            assert row is not None
            assert row[0] == "finops_app_runtime"
            assert row[1] != "finops_app_runtime"
            assert row[2] is False
            assert row[3] is False
            await rt_session.commit()

        # 2. Next transaction on the SAME pooled connection (pool_size=1) resets SET LOCAL ROLE & GUC
        async with sf() as plain_session:
            row2 = (
                await plain_session.execute(
                    text(
                        "SELECT current_user, session_user, "
                        "current_setting('app.current_tenant_id', true), "
                        "current_setting('app.require_tenant_context', true)"
                    )
                )
            ).fetchone()
            assert row2 is not None
            assert row2[0] == row2[1], "SET LOCAL ROLE leaked across pooled connection"
            assert not row2[2], f"app.current_tenant_id leaked across pool: {row2[2]!r}"
            assert not row2[3], f"app.require_tenant_context leaked across pool: {row2[3]!r}"

        # 3. get_db_session enforces runtime role when settings.db_enforce_runtime_role is True
        monkeypatch.setattr(
            db_session_mod,
            "get_settings",
            lambda: SimpleNamespace(db_enforce_runtime_role=True),
        )
        async for dep_session in get_db_session():
            curr = (await dep_session.execute(text("SELECT current_user"))).scalar()
            assert curr == "finops_app_runtime"
            await dep_session.commit()
    finally:
        await db_session_mod.close_db_engine()


@pytest.mark.asyncio
async def test_phase_05_8a_cross_tenant_isolation_jobs_and_billing() -> None:
    """Verify cross-tenant SELECT/UPDATE/INSERT isolation on finops_ingestion_jobs and billing_usage_records."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_size=1, max_overflow=0)
    sf = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=RlsSession)

    t_a = f"sec-a-{uuid.uuid4().hex[:8]}"
    t_b = f"sec-b-{uuid.uuid4().hex[:8]}"
    job_id = uuid.uuid4()
    rec_a = f"rec-a-{uuid.uuid4().hex[:8]}"
    rec_b = f"rec-b-{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC)

    try:
        # Insert tenant_a rows as finops_app_runtime
        async with sf() as s:
            await enforce_runtime_role(s)
            await set_tenant_context(s, t_a, require_context=True)
            await s.execute(
                text(
                    """
                    INSERT INTO finops_ingestion_jobs (
                        id, tenant_id, connection_id, workspace_id, stream, status
                    ) VALUES (
                        :id, :tid, 'conn-sec', 'ws-sec', 'BILLING', 'QUEUED'
                    )
                    """
                ),
                {"id": job_id, "tid": t_a},
            )
            s.add(
                BillingUsageRecordModel(
                    tenant_id=t_a,
                    record_id=rec_a,
                    workspace_id="ws-sec",
                    sku_name="STANDARD_ALL_PURPOSE_COMPUTE",
                    cloud="azure",
                    usage_start_time=now,
                    usage_end_time=now + timedelta(hours=1),
                    usage_date="2026-12-16",
                    usage_unit="DBU",
                    usage_quantity=Decimal("10"),
                    record_type="original",
                    effective_cost=Decimal("5.50"),
                    pricing_matched=True,
                    currency="USD",
                    source_row_hash=f"hash-{rec_a}",
                    source_namespace="databricks.system.billing.usage",
                    charge_ownership_key=f"azure::ws-sec:{rec_a}:original",
                )
            )
            await s.commit()

        # Verify tenant_b cannot see, update, or insert tenant_a rows on either table
        async with sf() as s:
            await enforce_runtime_role(s)
            await set_tenant_context(s, t_b, require_context=True)

            assert (
                await s.execute(
                    text("SELECT count(*) FROM finops_ingestion_jobs WHERE id = :id"),
                    {"id": job_id},
                )
            ).scalar() == 0
            assert (
                await s.execute(
                    text("SELECT count(*) FROM billing_usage_records WHERE record_id = :rid"),
                    {"rid": rec_a},
                )
            ).scalar() == 0

            upd_job = await s.execute(
                text("UPDATE finops_ingestion_jobs SET status = 'FAILED' WHERE id = :id"),
                {"id": job_id},
            )
            assert getattr(upd_job, "rowcount", 0) == 0

            upd_bill = await s.execute(
                text("UPDATE billing_usage_records SET usage_quantity = 99 WHERE record_id = :rid"),
                {"rid": rec_a},
            )
            assert getattr(upd_bill, "rowcount", 0) == 0

            with pytest.raises(DBAPIError):
                await s.execute(
                    text(
                        """
                        INSERT INTO finops_ingestion_jobs (
                            id, tenant_id, connection_id, workspace_id, stream, status
                        ) VALUES (:id, :tid, 'conn-sec', 'ws-sec', 'INVENTORY', 'QUEUED')
                        """
                    ),
                    {"id": uuid.uuid4(), "tid": t_a},
                )
            await s.rollback()

        async with sf() as s:
            await enforce_runtime_role(s)
            await set_tenant_context(s, t_b, require_context=True)
            with pytest.raises(DBAPIError):
                await s.execute(
                    text(
                        """
                        INSERT INTO billing_usage_records (
                            tenant_id, record_id, workspace_id, sku_name, cloud,
                            usage_start_time, usage_end_time, usage_date, usage_unit,
                            usage_quantity, record_type, pricing_matched,
                            source_row_hash, source_namespace, charge_ownership_key
                        ) VALUES (
                            :tid, :rid, 'ws-sec', 'SKU', 'azure',
                            :ts, :ts, '2026-12-16', 'DBU',
                            1, 'original', false,
                            :h, 'ns', :k
                        )
                        """
                    ),
                    {"tid": t_a, "rid": rec_b, "ts": now, "h": f"hash-{rec_b}", "k": f"k-{rec_b}"},
                )
            await s.rollback()
    finally:
        async with sf() as cleanup:
            await set_tenant_context(cleanup, t_a)
            await cleanup.execute(
                text("DELETE FROM finops_ingestion_jobs WHERE tenant_id IN (:ta, :tb)"),
                {"ta": t_a, "tb": t_b},
            )
            await cleanup.execute(
                text("DELETE FROM billing_usage_records WHERE tenant_id IN (:ta, :tb)"),
                {"ta": t_a, "tb": t_b},
            )
            await cleanup.commit()
        await engine.dispose()


@pytest.mark.asyncio
async def test_phase_05_8a_fail_closed_when_tenant_context_missing_or_empty() -> None:
    """Verify missing or empty app.current_tenant_id fails closed when app.require_tenant_context='on'."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_size=1, max_overflow=0)
    sf = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=RlsSession)

    default_job_id = uuid.uuid4()
    try:
        # Insert a 'default' tenant row
        async with sf() as s:
            await enforce_runtime_role(s)
            await set_tenant_context(s, "default", require_context=True)
            await s.execute(
                text(
                    """
                    INSERT INTO finops_ingestion_jobs (
                        id, tenant_id, connection_id, workspace_id, stream, status
                    ) VALUES (:id, 'default', 'conn-def', 'ws-def', 'BILLING', 'QUEUED')
                    """
                ),
                {"id": default_job_id},
            )
            await s.commit()

        # Case 1: app.require_tenant_context='on' and app.current_tenant_id UNSET -> must see 0 rows (no 'default' fallback)
        async with sf() as s:
            await enforce_runtime_role(s)
            await s.execute(text("SELECT set_config('app.require_tenant_context', 'on', true)"))
            cnt = (
                await s.execute(
                    text("SELECT count(*) FROM finops_ingestion_jobs WHERE id = :id"),
                    {"id": default_job_id},
                )
            ).scalar()
            assert cnt == 0, (
                "Unset tenant context must fail closed when require_tenant_context='on'"
            )

            with pytest.raises(DBAPIError):
                await s.execute(
                    text(
                        """
                        INSERT INTO finops_ingestion_jobs (
                            id, tenant_id, connection_id, workspace_id, stream, status
                        ) VALUES (:id, 'default', 'conn-def-2', 'ws-def', 'BILLING', 'QUEUED')
                        """
                    ),
                    {"id": uuid.uuid4()},
                )
            await s.rollback()

        # Case 2: app.require_tenant_context='on' and app.current_tenant_id='' -> must fail closed
        async with sf() as s:
            await enforce_runtime_role(s)
            await s.execute(text("SELECT set_config('app.require_tenant_context', 'on', true)"))
            await s.execute(text("SELECT set_config('app.current_tenant_id', '', true)"))
            cnt = (
                await s.execute(
                    text("SELECT count(*) FROM finops_ingestion_jobs WHERE id = :id"),
                    {"id": default_job_id},
                )
            ).scalar()
            assert cnt == 0, (
                "Empty tenant context must fail closed when require_tenant_context='on'"
            )
    finally:
        async with sf() as cleanup:
            await set_tenant_context(cleanup, "default")
            await cleanup.execute(
                text("DELETE FROM finops_ingestion_jobs WHERE id = :id"),
                {"id": default_job_id},
            )
            await cleanup.commit()
        await engine.dispose()


@pytest.mark.asyncio
async def test_phase_05_8a_http_cross_tenant_denial_via_enforce_finops_tenant_scope() -> None:
    """Verify cross-tenant HTTP denial via enforce_finops_tenant_scope and FastAPI test client."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url)
    sf = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=RlsSession)

    user_a = AuthenticatedUser(sub="user-a", oid="oid-a", tid="tid-a")
    user_b = AuthenticatedUser(sub="user-b", oid="oid-b", tid="tid-b")
    owner_a = owner_key_for(user_a)
    conn_a_id = str(uuid.uuid4())

    class _StubRepo:
        async def get(self, owner_key: str, connection_id: str) -> SimpleNamespace | None:
            if owner_key == owner_a and connection_id == conn_a_id:
                return SimpleNamespace(id=conn_a_id, owner_key=owner_a)
            return None

    stub_manager = SimpleNamespace(_repo=_StubRepo())
    active_user: list[AuthenticatedUser] = [user_a]

    app = FastAPI()

    @app.get("/api/v1/finops/test/{connection_id}")
    async def _probe(
        tenant_id: str = Depends(enforce_finops_tenant_scope),
        db: AsyncSession = Depends(get_db_session),
    ) -> dict[str, str]:
        guc = (
            await db.execute(text("SELECT current_setting('app.current_tenant_id', true)"))
        ).scalar()
        return {"tenant_id": tenant_id, "rls_tenant": str(guc)}

    async def _override_session() -> AsyncGenerator[AsyncSession, None]:
        async with sf() as s:
            await enforce_runtime_role(s)
            yield s

    app.dependency_overrides[get_db_session] = _override_session
    app.dependency_overrides[get_connection_manager] = lambda: stub_manager
    app.dependency_overrides[get_current_user] = lambda: active_user[0]

    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # Same-tenant request succeeds and binds RLS context
            active_user[0] = user_a
            resp_ok = await client.get(f"/api/v1/finops/test/{conn_a_id}")
            assert resp_ok.status_code == 200
            assert resp_ok.json() == {"tenant_id": owner_a, "rls_tenant": owner_a}

            # Cross-tenant request is denied with non-disclosing 404
            active_user[0] = user_b
            resp_denied = await client.get(f"/api/v1/finops/test/{conn_a_id}")
            assert resp_denied.status_code == 404
            assert resp_denied.json()["detail"]["error_code"] == "CONNECTION_NOT_FOUND"
    finally:
        await engine.dispose()
