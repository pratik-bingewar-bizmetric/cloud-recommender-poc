"""Phase T1.3A — deterministic billing date-window semantics (no DB, no network)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest

from cloud_recommender.services.aws.billing_coverage import (
    infer_granularity,
    resolve_interval,
    select_snapshots,
)

NOW = datetime(2026, 12, 4, 10, 30, tzinfo=UTC)


def d(y: int, m: int, day: int) -> datetime:
    return datetime(y, m, day, tzinfo=UTC)


@dataclass
class Row:
    billing_period_start: datetime
    billing_period_end: datetime
    service_name: str = "Claude Opus 5 (Amazon Bedrock Edition)"
    usage_type: str = "USE1-Output"
    region: str = "us-east-1"


SEPT = Row(d(2026, 9, 1), d(2026, 10, 1))


def test_granularity_inference() -> None:
    assert infer_granularity(d(2026, 9, 1), d(2026, 9, 2)) == "DAILY"
    assert infer_granularity(d(2026, 9, 1), d(2026, 10, 1)) == "MONTHLY"
    assert infer_granularity(d(2026, 2, 1), d(2026, 3, 1)) == "MONTHLY"
    assert infer_granularity(d(2026, 9, 5), d(2026, 10, 5)) == "OTHER"


def test_exact_monthly_interval_is_complete() -> None:
    iv = resolve_interval("custom", "2026-09-01", "2026-10-01", now=NOW)
    sel = select_snapshots([SEPT], iv)
    assert sel.selected == [SEPT] and sel.coverage_status == "complete"


def test_partial_month_selection_excludes_whole_month_aggregate() -> None:
    iv = resolve_interval("custom", "2026-09-10", "2026-09-20", now=NOW)
    sel = select_snapshots([SEPT], iv)
    assert sel.selected == [] and sel.excluded_partial == [SEPT] and sel.coverage_status == "none"


def test_cross_month_selection_counts_only_contained_periods() -> None:
    aug = Row(d(2026, 8, 1), d(2026, 9, 1))
    iv = resolve_interval("custom", "2026-08-15", "2026-10-01", now=NOW)
    sel = select_snapshots([aug, SEPT], iv)
    assert sel.selected == [SEPT] and sel.excluded_partial == [aug]
    assert sel.coverage_status == "partial"


def test_monthly_and_daily_overlap_never_double_counts() -> None:
    days = [
        Row(d(2026, 9, 1) + timedelta(days=i), d(2026, 9, 2) + timedelta(days=i)) for i in range(30)
    ]
    iv = resolve_interval("custom", "2026-09-01", "2026-10-01", now=NOW)
    # A wholly-contained complete monthly aggregate is authoritative even if dailies cover the month.
    sel = select_snapshots([SEPT, *days], iv)
    assert sel.selected == [SEPT] and len(sel.dropped_overlap) == 30
    # Same when daily coverage is incomplete.
    sel2 = select_snapshots([SEPT, *days[:5]], iv)
    assert sel2.selected == [SEPT] and len(sel2.dropped_overlap) == 5


def test_clipped_current_month_aggregate_vs_dailies_and_uncovered_days_use_dailies() -> None:
    clipped = Row(d(2026, 12, 1), d(2026, 12, 3))  # "OTHER" grain: monthly query clipped at today
    dec_days = [
        Row(d(2026, 12, 1) + timedelta(days=i), d(2026, 12, 2) + timedelta(days=i))
        for i in range(2)
    ]
    nov_days = [
        Row(d(2026, 11, 29) + timedelta(days=i), d(2026, 11, 30) + timedelta(days=i))
        for i in range(2)
    ]
    iv = resolve_interval("custom", "2026-11-29", "2026-12-03", now=NOW)
    sel = select_snapshots([clipped, *dec_days, *nov_days], iv)
    assert set(map(id, sel.selected)) == set(
        map(id, [clipped, *nov_days])
    )  # no double counting of Dec 1-2
    assert sel.coverage_status == "complete"


def test_daily_rows_serve_partial_month_requests() -> None:
    days = [
        Row(d(2026, 9, 10) + timedelta(days=i), d(2026, 9, 11) + timedelta(days=i))
        for i in range(10)
    ]
    iv = resolve_interval("custom", "2026-09-10", "2026-09-20", now=NOW)
    sel = select_snapshots([SEPT, *days], iv)
    assert (
        len(sel.selected) == 10
        and sel.coverage_status == "complete"
        and sel.excluded_partial == [SEPT]
    )


def test_empty_interval_rejected_and_no_rows_is_none() -> None:
    with pytest.raises(ValueError):
        resolve_interval("custom", "2026-09-10", "2026-09-10", now=NOW)
    iv = resolve_interval("custom", "2026-11-01", "2026-12-01", now=NOW)
    assert select_snapshots([SEPT], iv).coverage_status == "none"


def test_last_7d_does_not_pick_up_september_and_presets_resolve() -> None:
    iv = resolve_interval("7d", None, None, now=NOW)
    assert (iv.start, iv.end) == (d(2026, 11, 27), d(2026, 12, 4))
    assert select_snapshots([SEPT], iv).selected == []
    prev = resolve_interval("previous_month", None, None, now=NOW)
    assert (prev.start, prev.end) == (d(2026, 11, 1), d(2026, 12, 1))
    cur = resolve_interval("current_month", None, None, now=NOW)
    assert cur.start == d(2026, 12, 1)
    # A monthly November aggregate is not contained in a month-to-date interval.
    nov = Row(d(2026, 11, 1), d(2026, 12, 1))
    assert select_snapshots([nov], cur).selected == []
    assert select_snapshots([nov], prev).selected == [nov]


def test_auto_uses_latest_available_and_never_substitutes_for_explicit_choice() -> None:
    auto = resolve_interval(
        "auto", None, None, now=NOW, latest_available=(d(2026, 9, 1), d(2026, 10, 1))
    )
    assert auto.preset == "auto" and auto.start == d(2026, 9, 1)
    explicit = resolve_interval(
        "previous_month", None, None, now=NOW, latest_available=(d(2026, 9, 1), d(2026, 10, 1))
    )
    assert explicit.start == d(2026, 11, 1)


# ---------------------------------------------------------------------------
# Service-level regression against the real schema (additive migration 0018)
# ---------------------------------------------------------------------------
import uuid  # noqa: E402
from decimal import Decimal  # noqa: E402

from sqlalchemy import delete  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from cloud_recommender.core.config import get_settings  # noqa: E402
from cloud_recommender.db.models import AwsAiBillingSnapshotModel  # noqa: E402
from cloud_recommender.db.session import RlsSession, set_tenant_context  # noqa: E402
from cloud_recommender.services.aws.token_finops_service import AwsAiTokenFinOpsService  # noqa: E402


def _snap(
    owner: str, conn: str, start: datetime, end: datetime, cost: str, tokens: int | None
) -> AwsAiBillingSnapshotModel:
    return AwsAiBillingSnapshotModel(
        id=uuid.uuid4(),
        owner_key=owner,
        tenant_id="t",
        connection_id=conn,
        account_id="435305479688",
        service_name="Claude Opus 5 (Amazon Bedrock Edition)",
        usage_type="USE1-InvokeModelInference-Output-Tokens",
        model_alias="Claude Opus 5",
        region="us-east-1",
        billing_period_start=start,
        billing_period_end=end,
        unit="1M tokens",
        usage_quantity=Decimal("1"),
        normalized_tokens=tokens,
        unblended_cost_usd=Decimal(cost),
        blended_cost_usd=Decimal(cost),
        currency="USD",
        is_estimated=False,
        cost_category="token_compute",
    )


async def test_service_auto_default_last7d_isolation_and_same_start_coexistence() -> None:
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    conn, owner_a, owner_b, other_conn = (f"t13a-{uuid.uuid4().hex[:8]}" for _ in range(4))
    svc = AwsAiTokenFinOpsService()
    async with async_sessionmaker(
        engine, expire_on_commit=False, sync_session_class=RlsSession
    )() as db:
        await set_tenant_context(db, "t")
        # A monthly and a daily snapshot starting on the same day must coexist (constraint includes period end).
        db.add_all([_snap(owner_a, conn, d(2026, 9, 1), d(2026, 10, 1), "10.5", 1_000_000)])
        await db.commit()
        db.add(_snap(owner_a, conn, d(2026, 9, 1), d(2026, 9, 2), "0.5", 10_000))
        await db.commit()
        try:
            auto = await svc.get_token_economics(
                db,
                None,
                owner_key=owner_a,
                tenant_id="t",
                connection_id=conn,
                account_id="435305479688",
                date_range_preset="auto",
            )
            cov = auto.billing_coverage
            assert cov is not None and cov.auto_selected and cov.requested_start == d(2026, 9, 1)
            # Daily row is a strict subset of the monthly aggregate: counted once, not added.
            assert auto.billing_summary.observed_billed_spend_usd == Decimal("10.5")
            assert auto.billing_summary.reconciliation_status == "unavailable"
            assert auto.billing_summary.reconciliation_difference_usd is None

            last7 = await svc.get_token_economics(
                db,
                None,
                owner_key=owner_a,
                tenant_id="t",
                connection_id=conn,
                account_id="435305479688",
                date_range_preset="7d",
            )
            assert last7.billing_summary.has_billing_data is False
            assert last7.billing_coverage is not None
            assert last7.billing_coverage.data_state == "no_records_in_interval"
            assert last7.billing_coverage.latest_complete_period_start == d(2026, 9, 1)

            for owner, c in (
                (owner_b, conn),
                (owner_a, other_conn),
            ):  # tenant and connection isolation
                iso = await svc.get_token_economics(
                    db,
                    None,
                    owner_key=owner,
                    tenant_id="t",
                    connection_id=c,
                    account_id="435305479688",
                    date_range_preset="auto",
                )
                assert iso.billing_summary.has_billing_data is False
                assert (
                    iso.billing_coverage is not None
                    and iso.billing_coverage.data_state == "approval_required"
                )
        finally:
            await db.execute(
                delete(AwsAiBillingSnapshotModel).where(
                    AwsAiBillingSnapshotModel.connection_id == conn
                )
            )
            await db.commit()
    await engine.dispose()
