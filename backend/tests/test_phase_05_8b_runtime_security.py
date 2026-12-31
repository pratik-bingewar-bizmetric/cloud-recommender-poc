"""Phase 05.8B: Runtime DB Security, Migration 0028 Rollup & RLS Reconciliation tests."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from cloud_recommender.core.config import get_settings
from cloud_recommender.db.session import (
    RlsSession,
    enforce_runtime_role,
    validate_runtime_db_identity,
)


@pytest.mark.asyncio
async def test_phase_05_8b_migration_0028_rollups_and_rls_reconcile() -> None:
    """Verify finops_daily_cost_rollups has RLS forced and reconciles to billing_usage_records."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url, echo=False)
    sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False, sync_session_class=RlsSession
    )

    try:
        async with sf() as session:
            rls_row = (
                await session.execute(
                    text(
                        """
                        SELECT relrowsecurity, relforcerowsecurity
                        FROM pg_class
                        WHERE relname = 'finops_daily_cost_rollups'
                        """
                    )
                )
            ).first()
            assert rls_row is not None
            assert bool(rls_row[0]) is True
            assert bool(rls_row[1]) is True

            idx_exists = (
                await session.execute(
                    text(
                        """
                        SELECT COUNT(*)
                        FROM pg_indexes
                        WHERE tablename = 'billing_usage_records'
                          AND indexname = 'ix_billing_usage_ws_date_unit'
                        """
                    )
                )
            ).scalar()
            assert int(idx_exists or 0) == 1

            aws_raw = (
                await session.execute(
                    text(
                        """
                        SELECT COUNT(*), COALESCE(SUM(effective_cost), 0)
                        FROM billing_usage_records
                        WHERE workspace_id = '2250283018608626'
                        """
                    )
                )
            ).first()
            aws_rollup = (
                await session.execute(
                    text(
                        """
                        SELECT COALESCE(SUM(row_count), 0), COALESCE(SUM(total_effective_cost), 0)
                        FROM finops_daily_cost_rollups
                        WHERE workspace_id = '2250283018608626'
                        """
                    )
                )
            ).first()
            assert aws_raw is not None and aws_rollup is not None
            assert int(aws_rollup[0]) == int(aws_raw[0])
            assert round(Decimal(str(aws_rollup[1])), 2) == round(Decimal(str(aws_raw[1])), 2)

            az_raw = (
                await session.execute(
                    text(
                        """
                        SELECT COUNT(*), COALESCE(SUM(effective_cost), 0)
                        FROM billing_usage_records
                        WHERE workspace_id = '642006393507276'
                        """
                    )
                )
            ).first()
            az_rollup = (
                await session.execute(
                    text(
                        """
                        SELECT COALESCE(SUM(row_count), 0), COALESCE(SUM(total_effective_cost), 0)
                        FROM finops_daily_cost_rollups
                        WHERE workspace_id = '642006393507276'
                        """
                    )
                )
            ).first()
            assert az_raw is not None and az_rollup is not None
            assert int(az_rollup[0]) == int(az_raw[0])
            assert round(Decimal(str(az_rollup[1])), 2) == round(Decimal(str(az_raw[1])), 2)
    finally:
        await engine.dispose()


@pytest.mark.live("RUN_LIVE_DB_TESTS")
@pytest.mark.asyncio
async def test_phase_05_8b_validate_runtime_db_identity_fails_closed_for_superuser() -> None:
    """Verify validate_runtime_db_identity rejects superuser in production and passes under finops_app_runtime."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url, echo=False)
    sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False, sync_session_class=RlsSession
    )

    try:
        async with sf() as session:
            # Default connection (postgres) in production must fail closed
            with pytest.raises(RuntimeError, match="rolsuper and rolbypassrls must both be FALSE"):
                await validate_runtime_db_identity(session, app_env="production")

            # 05.8-H.1: switching a SUPERUSER login to the runtime role is NOT sufficient: the login
            # identity itself (session_user) must be restricted, so validation still fails closed.
            await enforce_runtime_role(session)
            with pytest.raises(RuntimeError, match="SUPERUSER"):
                await validate_runtime_db_identity(session, app_env="production")
            info = await validate_runtime_db_identity(session, app_env="production", enforce=False)
            assert info["current_user"] == "finops_app_runtime"
            assert info["validated"] is False
            # The passing case (dedicated restricted LOGIN, member of the runtime role) is proven
            # on an isolated database in tests/test_phase_05_8h1_runtime_rls.py.
    finally:
        await engine.dispose()
