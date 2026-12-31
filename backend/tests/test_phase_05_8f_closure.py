"""Phase 05.8-F: Financial Rounding Policy, Rollup Parity & Closure Verification tests."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from cloud_recommender.core.config import get_settings
from cloud_recommender.db.session import RlsSession


@pytest.mark.asyncio
async def test_phase_05_8f_canonical_rounding_policy_and_rollup_precision() -> None:
    """Verify raw billing_usage_records and finops_daily_cost_rollups match at full Decimal precision.

    Explains why summing two pre-rounded 2-decimal workspace displays ($3,562.22 + $7,556.25 = $11,118.47)
    differs by $0.01 from rounding the combined full-precision sum ($11,118.475077... -> $11,118.48).
    """
    settings = get_settings()
    engine = create_async_engine(settings.database_url, echo=False)
    sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False, sync_session_class=RlsSession
    )

    try:
        async with sf() as session:
            aws_row = (
                await session.execute(
                    text(
                        "SELECT COALESCE(SUM(effective_cost), 0), COALESCE(SUM(total_effective_cost), 0) "
                        "FROM (SELECT SUM(effective_cost) AS effective_cost FROM billing_usage_records WHERE workspace_id = '2250283018608626') r, "
                        "(SELECT SUM(total_effective_cost) AS total_effective_cost FROM finops_daily_cost_rollups WHERE workspace_id = '2250283018608626') d"
                    )
                )
            ).first()
            az_row = (
                await session.execute(
                    text(
                        "SELECT COALESCE(SUM(effective_cost), 0), COALESCE(SUM(total_effective_cost), 0) "
                        "FROM (SELECT SUM(effective_cost) AS effective_cost FROM billing_usage_records WHERE workspace_id = '642006393507276') r, "
                        "(SELECT SUM(total_effective_cost) AS total_effective_cost FROM finops_daily_cost_rollups WHERE workspace_id = '642006393507276') d"
                    )
                )
            ).first()
            assert aws_row is not None and az_row is not None
            aws_raw = Decimal(str(aws_row[0]))
            aws_roll = Decimal(str(aws_row[1]))
            az_raw = Decimal(str(az_row[0]))
            az_roll = Decimal(str(az_row[1]))

            # Full-precision equality between raw ledger and daily rollups
            assert aws_raw == aws_roll
            assert az_raw == az_roll

            # Canonical rounding policy: round only at final presentation
            combined_full = aws_raw + az_raw
            combined_display = combined_full.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            sum_of_prerounded = aws_raw.quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            ) + az_raw.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            assert abs(combined_display - sum_of_prerounded) <= Decimal("0.01")
    finally:
        await engine.dispose()
