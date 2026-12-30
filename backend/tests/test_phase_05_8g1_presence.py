"""Phase 05.8-G.1 acceptance tests: Active-session presence & conditional scheduling."""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import text

from cloud_recommender.db.session import close_db_engine, get_session_factory
from cloud_recommender.schemas.refresh import CustomerRefreshSettingsUpdate
from cloud_recommender.services.databricks.ingestion_queue_service import StreamType
from cloud_recommender.services.databricks.worker_daemon import FinopsWorkerDaemon
from cloud_recommender.services.refresh_orchestrator import RefreshOrchestratorService


@pytest.fixture(autouse=True)
async def _cleanup_engine() -> AsyncGenerator[None, None]:
    # Drop any engine an earlier test left bound to its (now closed) event loop.
    from cloud_recommender.db import session as db_session

    stale = db_session._engine
    db_session._engine = None
    db_session._session_factory = None
    if stale is not None:
        await stale.dispose(close=False)
    yield
    await close_db_engine()


@pytest.mark.asyncio
async def test_active_session_only_default_and_login_catchup() -> None:
    """Default mode is ACTIVE_SESSION_ONLY; inactive tenant schedules 0; login triggers catch-up."""
    sf = get_session_factory()
    tenant_id = f"test-p58g1-login-{uuid.uuid4().hex[:8]}"
    orch = RefreshOrchestratorService()
    provider_calls = 0

    async def fake_handler(_session: Any, _claimed: Any) -> str:
        nonlocal provider_calls
        provider_calls += 1
        return "COMPLETED"

    daemon = FinopsWorkerDaemon(session_factory=sf, job_handler=fake_handler)
    t0 = datetime.now(UTC)

    async with sf() as session:
        s = await orch.get_or_create_settings(session, tenant_id)
        assert s.refresh_mode == "ACTIVE_SESSION_ONLY"

        # No active session -> zero scheduled jobs & zero provider calls
        none_due = await daemon.schedule_due_streams(
            session,
            tenant_id=tenant_id,
            connection_id="conn-1",
            workspace_id="ws-1",
            streams=[StreamType.INVENTORY],
            now=t0,
        )
        assert none_due == []
        assert provider_calls == 0

        # Customer logs in -> heartbeat triggers immediate LOGIN catch-up
        hb = await orch.record_heartbeat(
            session,
            tenant_id=tenant_id,
            user_id="user-1",
            session_id="tab-1",
            visibility_state="visible",
            now=t0,
        )
        assert hb.login_catchup_triggered is True
        assert hb.active_sessions_count == 1
        assert hb.refresh_state == "ACTIVE"

        # Now active -> scheduled job is enqueued and executed
        due = await daemon.schedule_due_streams(
            session,
            tenant_id=tenant_id,
            connection_id="conn-1",
            workspace_id="ws-1",
            streams=[StreamType.INVENTORY],
            now=t0,
        )
        assert len(due) == 1
        await session.commit()

        status = await daemon.process_one_for_tenant(session, tenant_id=tenant_id, now=t0)
        assert status == "COMPLETED"
        assert provider_calls == 1

        # Cleanup
        await session.execute(
            text("DELETE FROM customer_active_sessions WHERE tenant_id = :t"), {"t": tenant_id}
        )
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


@pytest.mark.asyncio
async def test_hidden_grace_browser_close_multi_user_and_queued_job_recheck() -> None:
    """Verify hidden grace expiry, multi-user logout, browser close, and queued job inactivity guard."""
    sf = get_session_factory()
    tenant_id = f"test-p58g1-multi-{uuid.uuid4().hex[:8]}"
    orch = RefreshOrchestratorService()
    handler = AsyncMock(return_value="COMPLETED")
    daemon = FinopsWorkerDaemon(session_factory=sf, job_handler=handler)
    t0 = datetime.now(UTC)

    async with sf() as session:
        await orch.update_settings(
            session,
            tenant_id,
            CustomerRefreshSettingsUpdate(
                presence_timeout_seconds=90,
                hidden_grace_seconds=90,
            ),
        )

        # User 1 and User 2 both active
        await orch.record_heartbeat(
            session,
            tenant_id=tenant_id,
            user_id="u1",
            session_id="s1",
            visibility_state="visible",
            now=t0,
        )
        hb2 = await orch.record_heartbeat(
            session,
            tenant_id=tenant_id,
            user_id="u2",
            session_id="s2",
            visibility_state="visible",
            now=t0,
        )
        assert hb2.active_sessions_count == 2
        assert hb2.login_catchup_triggered is False  # shared tenant already active

        # User 1 logs out -> User 2 remains active
        remaining = await orch.deactivate_session(
            session, tenant_id=tenant_id, session_id="s1", now=t0
        )
        assert remaining == 1
        assert await orch.has_active_session(session, tenant_id, now=t0) is True

        # User 2 hides tab at t0+10s, then grace (90s from last_visible_at=t0) expires at t0+95s
        await orch.record_heartbeat(
            session,
            tenant_id=tenant_id,
            user_id="u2",
            session_id="s2",
            visibility_state="hidden",
            now=t0 + timedelta(seconds=10),
        )
        assert (
            await orch.has_active_session(session, tenant_id, now=t0 + timedelta(seconds=60))
            is True
        )
        assert (
            await orch.has_active_session(session, tenant_id, now=t0 + timedelta(seconds=95))
            is False
        )

        # Enqueue a job while active, then expire session before execution -> worker must NOT call handler!
        await orch.record_heartbeat(
            session,
            tenant_id=tenant_id,
            user_id="u2",
            session_id="s2",
            visibility_state="visible",
            now=t0 + timedelta(seconds=100),
        )
        due = await daemon.schedule_due_streams(
            session,
            tenant_id=tenant_id,
            connection_id="conn-2",
            workspace_id="ws-2",
            streams=[StreamType.INVENTORY],
            now=t0 + timedelta(seconds=100),
        )
        assert len(due) == 1
        await session.commit()

        # Browser closes before worker claims job
        await orch.record_heartbeat(
            session,
            tenant_id=tenant_id,
            user_id="u2",
            session_id="s2",
            visibility_state="closing",
            now=t0 + timedelta(seconds=105),
        )
        res = await daemon.process_one_for_tenant(
            session, tenant_id=tenant_id, now=t0 + timedelta(seconds=106)
        )
        assert res == "PAUSED_INACTIVE"
        assert handler.call_count == 0

        # Cleanup
        await session.execute(
            text("DELETE FROM customer_active_sessions WHERE tenant_id = :t"), {"t": tenant_id}
        )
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


@pytest.mark.asyncio
async def test_rls_enabled_on_customer_active_sessions() -> None:
    """Verify PostgreSQL RLS is enabled on customer_active_sessions."""
    sf = get_session_factory()
    async with sf() as session:
        row = (
            await session.execute(
                text(
                    "SELECT rowsecurity FROM pg_tables WHERE schemaname='public' AND tablename='customer_active_sessions'"
                )
            )
        ).scalar_one()
        assert row is True


def test_presence_lease_key_is_isolated_per_user_and_token_session() -> None:
    """A client-chosen tab id must never collide with, or end, another user's lease."""
    from cloud_recommender.api.routes.refresh import _presence_key
    from cloud_recommender.core.auth import AuthenticatedUser

    def user(oid: str, sid: str = "") -> AuthenticatedUser:
        return AuthenticatedUser(sub=oid, oid=oid, tid="t1", raw_claims={"sid": sid} if sid else {})

    uid_a, key_a = _presence_key(user("alice", "s1"), "t1", "tab-1")
    uid_b, key_b = _presence_key(user("bob", "s1"), "t1", "tab-1")
    assert uid_a == "alice" and uid_b == "bob"
    assert key_a != key_b  # same tab id, different users
    assert key_a == _presence_key(user("alice", "s1"), "t1", "tab-1")[1]  # deterministic
    assert key_a != _presence_key(user("alice", "s2"), "t1", "tab-1")[1]  # new token session
    assert key_a != _presence_key(user("alice", "s1"), "t2", "tab-1")[1]  # other tenant
    assert key_a != _presence_key(user("alice", "s1"), "t1", "tab-2")[1]  # independent tabs
    assert len(key_a) <= 64
