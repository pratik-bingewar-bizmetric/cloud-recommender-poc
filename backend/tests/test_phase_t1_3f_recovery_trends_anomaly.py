"""Phase T1.3F: bounded recovery (shared budget), trends, anomaly detection. Fake provider: no AWS calls."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from cloud_recommender.core.config import get_settings
from cloud_recommender.db.models import AwsAiBillingQueryPeriodModel, AwsAiBillingSnapshotModel
from cloud_recommender.db.session import RlsSession, set_tenant_context
from cloud_recommender.services.aws.auth_service import AwsCredentials
from cloud_recommender.services.aws.cost_explorer_service import AwsCostExplorerService
from cloud_recommender.services.aws.token_finops_service import AwsAiTokenFinOpsService
from cloud_recommender.services.aws.token_trends import build_trends, detect_cost_anomalies

CREDS = AwsCredentials(access_key_id="AKIAIOSFODNN7EXAMPLE", secret_access_key="x" * 40)
SVC = "Claude Opus 5 (Amazon Bedrock Edition)"


def utc(y: int, m: int, d: int) -> datetime:
    return datetime(y, m, d, tzinfo=UTC)


def row(
    start: datetime, end: datetime, cost: str, *, est: bool = False, tokens: int = 1_000_000
) -> Any:
    return AwsAiBillingSnapshotModel(
        id=uuid.uuid4(),
        owner_key="o",
        tenant_id="t",
        connection_id="c",
        account_id="1",
        service_name=SVC,
        usage_type="USE1-InvokeModelInference-Output-Tokens",
        model_alias="Claude Opus 5",
        region="us-east-1",
        billing_period_start=start,
        billing_period_end=end,
        unit="1M tokens",
        usage_quantity=Decimal("1"),
        normalized_tokens=tokens,
        unblended_cost_usd=Decimal(cost),
        currency="USD",
        is_estimated=est,
        cost_category="token_compute",
    )


def test_anomaly_unavailable_with_fewer_than_three_complete_months_and_partial_not_compared() -> (
    None
):
    rows = [
        row(utc(2026, 9, 1), utc(2026, 10, 1), "10"),
        row(utc(2026, 11, 1), utc(2026, 12, 1), "12"),
        row(utc(2026, 12, 1), utc(2026, 12, 3), "99", est=True),
    ]
    tr = build_trends(rows, datetime(2026, 12, 3, 12, tzinfo=UTC))
    assert tr.anomaly.status == "unavailable" and tr.anomaly.comparable_complete_periods == 2
    dec = tr.monthly[-1]
    assert dec.coverage == "partial" and dec.covered_days == 2 and dec.days_in_month == 31
    assert any(
        "2026-12" in x for x in tr.anomaly.not_evaluated
    )  # incomplete December never compared to a complete month


def test_anomaly_detects_spike_with_documented_baseline_and_threshold() -> None:
    rows = [
        row(utc(2026, 8, 1), utc(2026, 9, 1), "10"),
        row(utc(2026, 9, 1), utc(2026, 10, 1), "11"),
        row(utc(2026, 10, 1), utc(2026, 11, 1), "10.5"),
        row(utc(2026, 11, 1), utc(2026, 12, 1), "40"),
    ]
    tr = build_trends(rows, datetime(2026, 12, 3, tzinfo=UTC))
    res = tr.anomaly
    assert res.status == "available" and len(res.findings) == 1
    f = res.findings[0]
    assert f.period == "2026-11" and f.direction == "spike" and f.baseline_periods == 3
    assert (
        f.baseline_mean_usd == Decimal("10.500000") and f.threshold_upper_usd > f.baseline_mean_usd
    )
    assert detect_cost_anomalies([]).status == "unavailable"


def test_monthly_aggregate_is_authoritative_and_daily_reconciliation_reported() -> None:
    month = row(utc(2026, 10, 1), utc(2026, 11, 1), "31")
    dailies = [row(utc(2026, 10, d), utc(2026, 10, d + 1), "1") for d in range(1, 31)] + [
        row(utc(2026, 10, 31), utc(2026, 11, 1), "1")
    ]
    tr = build_trends([month, *dailies], datetime(2026, 12, 3, tzinfo=UTC))
    pt = tr.monthly[0]
    assert (
        pt.source == "MONTHLY_AGGREGATE"
        and pt.spend_usd == Decimal("31")
        and pt.coverage == "complete"
    )
    assert pt.daily_sum_usd == Decimal("31") and pt.aggregate_vs_daily_diff_usd == Decimal("0")
    assert len(tr.daily) == 31  # actual daily rows only, never prorated


class FakeCE:
    """Replaces the HTTP layer: counts every provider request and serves paged results."""

    def __init__(self, pages_for_daily: int, fail_on: int | None = None) -> None:
        self.calls: list[str] = []
        self.pages_for_daily = pages_for_daily
        self.fail_on = fail_on

    async def __call__(
        self, _client: Any, _creds: Any, action: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        self.calls.append(action)
        if self.fail_on and len(self.calls) == self.fail_on:
            from cloud_recommender.services.aws.cost_explorer_service import AwsCostExplorerError

            raise AwsCostExplorerError("denied", error_code="PERMISSION_DENIED")
        if action == "GetDimensionValues":
            return {"DimensionValues": [{"Value": SVC}, {"Value": "Amazon S3"}]}
        gran = payload["Granularity"]
        page = int(payload.get("NextPageToken", "0"))
        start, end = payload["TimePeriod"]["Start"], payload["TimePeriod"]["End"]
        if gran == "MONTHLY":
            rbt = [
                {
                    "TimePeriod": {"Start": "2026-10-01", "End": "2026-11-01"},
                    "Estimated": False,
                    "Groups": [self._g("10.123456789", "1.5")],
                }
            ]
            return {"ResultsByTime": rbt}
        day = date.fromisoformat(start).toordinal() + page
        d0 = date.fromordinal(day)
        rbt = [
            {
                "TimePeriod": {
                    "Start": d0.isoformat(),
                    "End": date.fromordinal(day + 1).isoformat(),
                },
                "Estimated": False,
                "Groups": [self._g("0.5", "0.1")],
            }
        ]
        out: dict[str, Any] = {"ResultsByTime": rbt}
        if page + 1 < self.pages_for_daily and end:
            out["NextPageToken"] = str(page + 1)
        return out

    @staticmethod
    def _g(cost: str, qty: str) -> dict[str, Any]:
        return {
            "Keys": [SVC, "USE1-InvokeModelInference-Output-Tokens"],
            "Metrics": {
                "UnblendedCost": {"Amount": cost, "Unit": "USD"},
                "BlendedCost": {"Amount": cost, "Unit": "USD"},
                "UsageQuantity": {"Amount": qty, "Unit": "1M tokens"},
            },
        }


@pytest.fixture
async def db():  # type: ignore[no-untyped-def]
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    conn = f"t13f-{uuid.uuid4().hex[:8]}"
    async with async_sessionmaker(
        engine, expire_on_commit=False, sync_session_class=RlsSession
    )() as s:
        await set_tenant_context(s, "t")
        yield s, conn
        await set_tenant_context(s, "t")
        await s.execute(
            delete(AwsAiBillingSnapshotModel).where(AwsAiBillingSnapshotModel.connection_id == conn)
        )
        await s.execute(
            delete(AwsAiBillingQueryPeriodModel).where(
                AwsAiBillingQueryPeriodModel.connection_id == conn
            )
        )
        await s.commit()
    await engine.dispose()


async def test_recovery_shares_one_budget_stops_at_limit_and_reports_partial(
    db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, conn = db
    fake = FakeCE(pages_for_daily=50)
    monkeypatch.setattr(AwsCostExplorerService, "_post_ce", fake)
    res = await AwsAiTokenFinOpsService().recover_historical_ai_billing(
        session,
        CREDS,
        owner_key="t:o-t13f",
        tenant_id="t",
        connection_id=conn,
        account_id="435305479688",
        approved=True,
        max_requests=10,
        max_charge_usd=Decimal("0.10"),
        today=date(2026, 12, 3),
    )
    assert (
        len(fake.calls) == 10 and res.requests_used == 10
    )  # discovery + monthly + daily pages, all inside ONE limit
    assert res.estimated_charge_usd == Decimal("0.10") and res.automatic_retries == 0
    assert fake.calls[0] == "GetDimensionValues" and fake.calls.count("GetDimensionValues") == 1
    monthly, daily = res.phases
    assert monthly.response_complete and monthly.pages_retrieved == 1
    assert (
        daily.is_partial
        and daily.pages_retrieved == 8
        and "safety limit of 8 pages" in (daily.truncation_reason or "").lower()
    )
    assert res.partial_coverage and res.additional_approval_required
    # provider precision preserved; rounding difference explicit (10.123456789 -> 10.123457)
    assert monthly.raw_provider_total_usd == Decimal(
        "10.123456789"
    ) and monthly.persisted_total_usd == Decimal("10.123457")
    assert monthly.rounding_difference_usd == Decimal("-0.000000211")
    assert Decimal("10.123457") in [p.spend_usd for p in res.monthly_coverage]


async def test_recovery_requires_approval_clamps_caps_and_surfaces_provider_errors(
    db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, conn = db
    svc = AwsAiTokenFinOpsService()
    with pytest.raises(PermissionError):
        await svc.recover_historical_ai_billing(
            session,
            CREDS,
            owner_key="t:o",
            tenant_id="t",
            connection_id=conn,
            account_id="1",
            approved=False,
        )
    fake = FakeCE(pages_for_daily=1)
    monkeypatch.setattr(AwsCostExplorerService, "_post_ce", fake)
    # A caller asking for more than the server ceiling is clamped (schema also rejects >10, service enforces too).
    res = await svc.recover_historical_ai_billing(
        session,
        CREDS,
        owner_key="t:o",
        tenant_id="t",
        connection_id=conn,
        account_id="1",
        approved=True,
        max_requests=999,
        max_charge_usd=Decimal("5"),
        today=date(2026, 12, 3),
    )
    assert res.max_requests == 10 and res.max_charge_usd == Decimal("0.10")
    # Provider error on the first request: no retry, nothing persisted, error reported (not "no services").
    failing = FakeCE(pages_for_daily=1, fail_on=1)
    monkeypatch.setattr(AwsCostExplorerService, "_post_ce", failing)
    res2 = await svc.recover_historical_ai_billing(
        session,
        CREDS,
        owner_key="t:o2",
        tenant_id="t",
        connection_id=conn,
        account_id="1",
        approved=True,
        today=date(2026, 12, 3),
    )
    assert (
        len(failing.calls) == 1
        and res2.requests_used == 1
        and res2.stop_reason
        and "discovery failed" in res2.stop_reason.lower()
    )
    assert res2.phases == []


class Q:
    def __init__(self, start: datetime, end: datetime, rows: int, est: bool = False) -> None:
        self.granularity, self.period_start, self.period_end = "MONTHLY", start, end
        self.rows_returned, self.is_estimated = rows, est


def test_queried_zero_months_are_distinct_from_missing_and_partial_dec_is_not_compared() -> None:
    sept = row(utc(2026, 9, 1), utc(2026, 10, 1), "67.956745")
    ledger = [
        Q(utc(2026, 8, 1), utc(2026, 9, 1), 0),
        Q(utc(2026, 9, 1), utc(2026, 10, 1), 1),
        Q(utc(2026, 10, 1), utc(2026, 11, 1), 0),
        Q(utc(2026, 11, 1), utc(2026, 12, 1), 0),
        Q(utc(2026, 12, 1), utc(2026, 12, 3), 0, est=True),
    ]
    tr = build_trends([sept], datetime(2026, 12, 3, tzinfo=UTC), ledger)
    by = {p.month_start.strftime("%Y-%m"): p for p in tr.monthly}
    assert by["2026-10"].source == "QUERIED_NO_AI_BILLING" and by["2026-10"].coverage == "complete"
    assert by["2026-12"].coverage == "partial" and by["2026-12"].covered_days == 2
    assert "2026-07" not in by  # months never queried are absent, not invented as zero
    # Months before the first AI spend are not comparable; Sep, Oct, Nov are the 3 comparable complete months.
    assert tr.anomaly.status == "available" and tr.anomaly.comparable_complete_periods == 3
    assert tr.anomaly.not_evaluated == ["2026-12: 2/31 days (estimated)"]
