"""Phase 05.8-G tests: Customer-configurable automatic refresh & universal scoped manual refresh."""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import text

from cloud_recommender.db.models import CloudConnectionModel
from cloud_recommender.db.session import (
    close_db_engine,
    get_session_factory,
    set_tenant_context,
)
from cloud_recommender.schemas.refresh import (
    CustomerRefreshSettingsUpdate,
    RefreshTriggerRequest,
    RefreshTriggerType,
)
from cloud_recommender.services.databricks.ingestion_queue_service import StreamType
from cloud_recommender.services.databricks.worker_daemon import FinopsWorkerDaemon
from cloud_recommender.services.refresh_orchestrator import (
    RefreshOrchestratorService,
    subscribe_tenant_events,
    unsubscribe_tenant_events,
)


@pytest.fixture(autouse=True)
async def _cleanup_engine() -> AsyncGenerator[None, None]:
    yield
    await close_db_engine()


@pytest.mark.asyncio
async def test_per_customer_refresh_precedence_and_isolation() -> None:
    """Customer A (5m) and Customer B (30m) have independent schedules and strict precedence."""
    sf = get_session_factory()
    tenant_a = f"test-refresh-a-{uuid.uuid4().hex[:8]}"
    tenant_b = f"test-refresh-b-{uuid.uuid4().hex[:8]}"
    orch = RefreshOrchestratorService()

    async with sf() as session:
        await orch.update_settings(
            session,
            tenant_a,
            CustomerRefreshSettingsUpdate(
                default_interval_seconds=300,
                cost_billing_interval_seconds=300,
                provider_overrides_json={"aws": {"cost_billing": 600}},
                connection_overrides_json={"conn-1": {"cost_billing": 900}},
            ),
        )
        await orch.update_settings(
            session,
            tenant_b,
            CustomerRefreshSettingsUpdate(
                default_interval_seconds=1800,
                cost_billing_interval_seconds=1800,
            ),
        )

        row_a = await orch.get_or_create_settings(session, tenant_a)
        row_b = await orch.get_or_create_settings(session, tenant_b)

        # Precedence check for Customer A:
        # connection/source (900) > provider/source (600) > customer source (300)
        assert (
            orch.resolve_effective_interval(
                row_a, "cost_billing", provider="aws", connection_id="conn-1"
            )
            == 900
        )
        assert orch.resolve_effective_interval(row_a, "cost_billing", provider="aws") == 600
        assert orch.resolve_effective_interval(row_a, "cost_billing") == 300

        # Customer B remains 1800 completely isolated from Customer A
        assert orch.resolve_effective_interval(row_b, "cost_billing") == 1800

        # Cleanup
        await session.execute(
            text("DELETE FROM customer_refresh_settings WHERE tenant_id IN (:ta, :tb)"),
            {"ta": tenant_a, "tb": tenant_b},
        )
        await session.commit()


@pytest.mark.asyncio
async def test_worker_daemon_honors_customer_schedule_and_broadcasts() -> None:
    """Browser-closed worker honors customer auto_refresh_enabled, pause, records history & SSE."""
    sf = get_session_factory()
    tenant_id = f"test-worker-refresh-{uuid.uuid4().hex[:8]}"
    orch = RefreshOrchestratorService()
    queue = subscribe_tenant_events(tenant_id)

    try:
        async with sf() as session:
            # 1. Disabled auto-refresh must schedule nothing
            await orch.update_settings(
                session,
                tenant_id,
                CustomerRefreshSettingsUpdate(auto_refresh_enabled=False),
            )
            daemon = FinopsWorkerDaemon(
                session_factory=sf,
                job_handler=AsyncMock(return_value="COMPLETED"),
            )
            none_scheduled = await daemon.schedule_due_streams(
                session,
                tenant_id=tenant_id,
                connection_id="conn-w1",
                workspace_id="ws-w1",
                streams=[StreamType.INVENTORY],
            )
            assert none_scheduled == []

            # 2. Re-enable with 5m interval & CONTINUOUS mode -> schedules & executes -> records history & bumps version
            await orch.update_settings(
                session,
                tenant_id,
                CustomerRefreshSettingsUpdate(
                    auto_refresh_enabled=True,
                    inventory_interval_seconds=300,
                    refresh_mode="CONTINUOUS",
                ),
            )
            scheduled = await daemon.schedule_due_streams(
                session,
                tenant_id=tenant_id,
                connection_id="conn-w1",
                workspace_id="ws-w1",
                streams=[StreamType.INVENTORY],
            )
            assert len(scheduled) == 1
            await session.commit()

            status = await daemon.process_one_for_tenant(session, tenant_id=tenant_id)
            assert status == "COMPLETED"
            await session.commit()

            settings_after = await orch.get_or_create_settings(session, tenant_id)
            assert settings_after.data_publication_version >= 2

            # Verify SSE broadcast fired
            events = []
            while not queue.empty():
                events.append(queue.get_nowait())
            assert any(e.get("event") == "data_published" for e in events)

            # Verify history row recorded
            hist = await orch.list_history(session, tenant_id, limit=10)
            assert len(hist) >= 1
            assert hist[0].trigger_type == "SCHEDULED"
            assert hist[0].status == "COMPLETED"

            # Cleanup
            await session.execute(
                text("DELETE FROM finops_refresh_history WHERE tenant_id = :t"), {"t": tenant_id}
            )
            await session.execute(
                text("DELETE FROM finops_ingestion_jobs WHERE tenant_id = :t"), {"t": tenant_id}
            )
            await session.execute(
                text("DELETE FROM customer_refresh_settings WHERE tenant_id = :t"), {"t": tenant_id}
            )
            await session.commit()
    finally:
        unsubscribe_tenant_events(tenant_id, queue)


@pytest.mark.asyncio
async def test_manual_refresh_coalescing_and_disabled_connection_guard() -> None:
    """Manual refresh coalesces rapid duplicate clicks and skips disabled connections."""
    sf = get_session_factory()
    tenant_id = f"test-manual-refresh-{uuid.uuid4().hex[:8]}"
    orch = RefreshOrchestratorService()
    disabled_conn_id = uuid.uuid4()

    async with sf() as session:
        await set_tenant_context(session, tenant_id)
        session.add(
            CloudConnectionModel(
                id=disabled_conn_id,
                owner_tid=tenant_id,
                owner_oid="test-oid",
                provider="aws",
                name="Disabled AWS",
                scope_id="123456789012",
                auth_method="iam_role",
                status="disabled",
            )
        )
        await session.commit()

        # Disabled connection guard
        res_disabled = await orch.trigger_scoped_refresh(
            session,
            tenant_id=tenant_id,
            req=RefreshTriggerRequest(
                provider="aws",
                connection_id=str(disabled_conn_id),
                data_sources=["cost_billing"],
                trigger_type=RefreshTriggerType.MANUAL_PAGE,
            ),
        )
        assert res_disabled.status == "DISABLED"
        assert res_disabled.history_ids == []

        # Rapid duplicate manual triggers coalesce
        res1 = await orch.trigger_scoped_refresh(
            session,
            tenant_id=tenant_id,
            req=RefreshTriggerRequest(
                provider="databricks",
                data_sources=["token_telemetry"],
                trigger_type=RefreshTriggerType.MANUAL_TAB,
            ),
        )
        assert res1.status == "COMPLETED"
        assert len(res1.history_ids) == 1

        res2 = await orch.trigger_scoped_refresh(
            session,
            tenant_id=tenant_id,
            req=RefreshTriggerRequest(
                provider="databricks",
                data_sources=["token_telemetry"],
                trigger_type=RefreshTriggerType.MANUAL_TAB,
            ),
        )
        assert res2.coalesced is True

        # Cleanup
        await session.execute(
            text("DELETE FROM finops_refresh_history WHERE tenant_id = :t"), {"t": tenant_id}
        )
        await session.execute(
            text("DELETE FROM customer_refresh_settings WHERE tenant_id = :t"), {"t": tenant_id}
        )
        await session.execute(
            text("DELETE FROM cloud_connections WHERE owner_tid = :t"), {"t": tenant_id}
        )
        await session.commit()


@pytest.mark.asyncio
async def test_rls_enforced_on_refresh_tables_for_runtime_role() -> None:
    """Verify PostgreSQL RLS isolates customer_refresh_settings and finops_refresh_history."""
    sf = get_session_factory()
    async with sf() as session:
        rows = (
            await session.execute(
                text(
                    """
                    SELECT tablename, rowsecurity
                    FROM pg_tables
                    WHERE schemaname = 'public'
                      AND tablename IN ('customer_refresh_settings', 'finops_refresh_history')
                    ORDER BY tablename
                    """
                )
            )
        ).all()
        assert len(rows) == 2
        for tbl, rls_enabled in rows:
            assert rls_enabled is True, f"RLS not enabled on {tbl}"
