"""Phase T1.3A+: monthly/daily billing trends and deterministic cost-anomaly detection.

Built only from persisted provider rows. Nothing is prorated or invented:
* a month shows the provider's monthly aggregate when one exists, otherwise the sum of daily rows
  only if they cover every day, otherwise it is flagged partial with its real covered-day count;
* daily points are actual daily provider rows only;
* anomaly detection compares only complete, non-estimated months with each other.
"""

from __future__ import annotations

import calendar
import statistics
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from cloud_recommender.schemas.ai_token_finops import (
    AwsAnomalyFinding,
    AwsBillingTrends,
    AwsCostAnomalyResult,
    AwsDailyTrendPoint,
    AwsMonthlyTrendPoint,
)
from cloud_recommender.services.aws.billing_coverage import infer_granularity

MIN_COMPARABLE_MONTHS = 3
MIN_RELATIVE_BAND = Decimal("0.5")  # never flag deviations smaller than +/-50% of the baseline mean
SIGMA = Decimal("2")
METHOD = (
    "Latest complete month vs the mean of earlier complete months; flagged when outside "
    "mean +/- max(2 x sample stdev, 50% of mean). Incomplete or estimated months are never compared."
)


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _verified_tokens(r: Any) -> int | None:
    from cloud_recommender.services.aws.token_finops_service import verify_billing_unit

    if r.normalized_tokens is not None and verify_billing_unit(r.unit) == "VERIFIED":
        return int(r.normalized_tokens)
    return None


def _sum_tokens(rows: Sequence[Any]) -> int | None:
    vals = [t for t in (_verified_tokens(r) for r in rows) if t is not None]
    return sum(vals) if vals else None


def _first_of_month(d: date) -> date:
    return d.replace(day=1)


def _next_month(d: date) -> date:
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1)


def build_trends(
    all_rows: Sequence[Any], now: datetime, query_periods: Sequence[Any] = ()
) -> AwsBillingTrends:
    today = _utc(now).date()
    monthly_queries = [q for q in query_periods if q.granularity == "MONTHLY"]
    if not all_rows and not monthly_queries:
        return AwsBillingTrends(anomaly=_unavailable("No persisted billing periods."))

    daily_by_date: dict[date, list[Any]] = defaultdict(list)
    aggregates: list[Any] = []
    for r in all_rows:
        rs, re_ = _utc(r.billing_period_start), _utc(r.billing_period_end)
        if infer_granularity(rs, re_) == "DAILY":
            daily_by_date[rs.date()].append(r)
        else:
            aggregates.append(r)

    from cloud_recommender.services.aws.token_finops_service import classify_usage_type_category

    daily_points: list[AwsDailyTrendPoint] = []
    for d in sorted(daily_by_date):
        rows = daily_by_date[d]
        by_cat: dict[str, int] = defaultdict(int)
        for r in rows:
            t = _verified_tokens(r)
            if t is not None:
                by_cat[classify_usage_type_category(r.usage_type)] += t
        daily_points.append(
            AwsDailyTrendPoint(
                date=d.isoformat(),
                spend_usd=sum((Decimal(str(r.unblended_cost_usd)) for r in rows), Decimal("0")),
                verified_tokens=_sum_tokens(rows),
                tokens_by_category=dict(by_cat),
                is_estimated=any(r.is_estimated for r in rows),
            )
        )

    starts = [_utc(r.billing_period_start).date() for r in all_rows] + [
        _utc(q.period_start).date() for q in monthly_queries
    ]
    ends = [_utc(r.billing_period_end).date() - timedelta(days=1) for r in all_rows] + [
        _utc(q.period_end).date() - timedelta(days=1) for q in monthly_queries
    ]
    first = _first_of_month(min(starts))
    last = _first_of_month(max(ends))
    months: list[AwsMonthlyTrendPoint] = []
    m = first
    while m <= last:
        nm = _next_month(m)
        days_in_month = calendar.monthrange(m.year, m.month)[1]
        full = [
            r
            for r in aggregates
            if _utc(r.billing_period_start).date() == m and _utc(r.billing_period_end).date() == nm
        ]
        clipped = [
            r
            for r in aggregates
            if m <= _utc(r.billing_period_start).date() < nm
            and _utc(r.billing_period_end).date() <= nm
            and r not in full
        ]
        month_daily = [d for d in daily_by_date if m <= d < nm]
        daily_rows = [r for d in month_daily for r in daily_by_date[d]]
        daily_sum = (
            sum((Decimal(str(r.unblended_cost_usd)) for r in daily_rows), Decimal("0"))
            if daily_rows
            else None
        )
        daily_full = len(month_daily) == days_in_month

        if full:
            spend = sum((Decimal(str(r.unblended_cost_usd)) for r in full), Decimal("0"))
            est = any(r.is_estimated for r in full)
            complete = nm <= today and not est
            diff = (daily_sum - spend) if (daily_sum is not None and daily_full) else None
            months.append(
                AwsMonthlyTrendPoint(
                    month_start=datetime.combine(m, datetime.min.time(), tzinfo=UTC),
                    month_end=datetime.combine(nm, datetime.min.time(), tzinfo=UTC),
                    spend_usd=spend,
                    verified_tokens=_sum_tokens(full),
                    source="MONTHLY_AGGREGATE",
                    coverage="complete" if complete else "partial",
                    covered_days=days_in_month,
                    days_in_month=days_in_month,
                    is_estimated=est,
                    daily_sum_usd=daily_sum if daily_full else None,
                    aggregate_vs_daily_diff_usd=diff,
                    note="Provider monthly aggregate."
                    + (" Daily rows reconcile." if diff == 0 else ""),
                )
            )
        elif daily_full:
            est = any(r.is_estimated for r in daily_rows)
            months.append(
                AwsMonthlyTrendPoint(
                    month_start=datetime.combine(m, datetime.min.time(), tzinfo=UTC),
                    month_end=datetime.combine(nm, datetime.min.time(), tzinfo=UTC),
                    spend_usd=daily_sum or Decimal("0"),
                    verified_tokens=_sum_tokens(daily_rows),
                    source="DAILY_SUM",
                    coverage="complete" if (nm <= today and not est) else "partial",
                    covered_days=days_in_month,
                    days_in_month=days_in_month,
                    is_estimated=est,
                    note="Sum of actual daily provider rows covering every day of the month.",
                )
            )
        else:
            rows = clipped or daily_rows
            if not rows:
                zero_q = [
                    q
                    for q in monthly_queries
                    if m <= _utc(q.period_start).date() < nm and q.rows_returned == 0
                ]
                if zero_q:
                    cov_dates: set[date] = set()
                    for q in zero_q:
                        dd = _utc(q.period_start).date()
                        while dd < _utc(q.period_end).date():
                            cov_dates.add(dd)
                            dd += timedelta(days=1)
                    est = any(q.is_estimated for q in zero_q)
                    full_month = len(cov_dates) >= days_in_month
                    months.append(
                        AwsMonthlyTrendPoint(
                            month_start=datetime.combine(m, datetime.min.time(), tzinfo=UTC),
                            month_end=datetime.combine(nm, datetime.min.time(), tzinfo=UTC),
                            spend_usd=Decimal("0"),
                            verified_tokens=None,
                            source="QUERIED_NO_AI_BILLING",
                            coverage="complete"
                            if (full_month and nm <= today and not est)
                            else "partial",
                            covered_days=min(len(cov_dates), days_in_month),
                            days_in_month=days_in_month,
                            is_estimated=est,
                            note="Cost Explorer was queried and returned no AI billing rows for this period.",
                        )
                    )
                m = nm
                continue
            covered_dates: set[date] = set()
            for r in clipped:
                dd = _utc(r.billing_period_start).date()
                while dd < _utc(r.billing_period_end).date():
                    covered_dates.add(dd)
                    dd += timedelta(days=1)
            covered = len(covered_dates) if clipped else len(month_daily)
            covered = min(covered, days_in_month)
            months.append(
                AwsMonthlyTrendPoint(
                    month_start=datetime.combine(m, datetime.min.time(), tzinfo=UTC),
                    month_end=datetime.combine(nm, datetime.min.time(), tzinfo=UTC),
                    spend_usd=sum((Decimal(str(r.unblended_cost_usd)) for r in rows), Decimal("0")),
                    verified_tokens=_sum_tokens(rows),
                    source="CLIPPED_AGGREGATE" if clipped else "PARTIAL_DAILY",
                    coverage="partial",
                    covered_days=covered,
                    days_in_month=days_in_month,
                    is_estimated=any(r.is_estimated for r in rows),
                    note=f"Partial month: {covered}/{days_in_month} days of provider data; not comparable to complete months.",
                )
            )
        m = nm

    return AwsBillingTrends(
        monthly=months, daily=daily_points, anomaly=detect_cost_anomalies(months)
    )


def _unavailable(
    reason: str, comparable: int = 0, not_evaluated: list[str] | None = None
) -> AwsCostAnomalyResult:
    return AwsCostAnomalyResult(
        status="unavailable",
        reason=reason,
        method=METHOD,
        comparable_complete_periods=comparable,
        not_evaluated=not_evaluated or [],
    )


def _q(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


def detect_cost_anomalies(months: Sequence[AwsMonthlyTrendPoint]) -> AwsCostAnomalyResult:
    first_spend = next((i for i, p in enumerate(months) if p.spend_usd > 0), None)
    eligible = (
        months[first_spend:] if first_spend is not None else []
    )  # months before any AI spend are not comparable
    complete = [p for p in eligible if p.coverage == "complete" and not p.is_estimated]
    skipped = [
        f"{p.month_start:%Y-%m}: {p.covered_days}/{p.days_in_month} days"
        + (" (estimated)" if p.is_estimated else "")
        for p in eligible
        if p not in complete
    ]
    if len(complete) < MIN_COMPARABLE_MONTHS:
        return _unavailable(
            f"Needs at least {MIN_COMPARABLE_MONTHS} comparable complete months; only {len(complete)} recovered.",
            len(complete),
            skipped,
        )
    findings: list[AwsAnomalyFinding] = []
    for i in range(2, len(complete)):  # each month needs >= 2 earlier complete months as baseline
        baseline = [p.spend_usd for p in complete[:i]]
        obs = complete[i].spend_usd
        mean = sum(baseline, Decimal("0")) / len(baseline)
        stdev = (
            Decimal(str(statistics.stdev([float(x) for x in baseline])))
            if len(baseline) > 1
            else Decimal("0")
        )
        band = max(SIGMA * stdev, MIN_RELATIVE_BAND * mean)
        upper, lower = mean + band, max(mean - band, Decimal("0"))
        if obs > upper or obs < lower:
            findings.append(
                AwsAnomalyFinding(
                    period=f"{complete[i].month_start:%Y-%m}",
                    observed_usd=_q(obs),
                    baseline_mean_usd=_q(mean),
                    baseline_stdev_usd=_q(stdev),
                    threshold_upper_usd=_q(upper),
                    threshold_lower_usd=_q(lower),
                    deviation_pct=((obs - mean) / mean * 100).quantize(
                        Decimal("0.1"), rounding=ROUND_HALF_UP
                    )
                    if mean > 0
                    else None,
                    direction="spike" if obs > upper else "drop",
                    baseline_periods=len(baseline),
                )
            )
    return AwsCostAnomalyResult(
        status="available",
        reason=(
            f"{len(findings)} anomalous complete month(s) found."
            if findings
            else f"No anomaly across {len(complete)} comparable complete months."
        ),
        method=METHOD,
        comparable_complete_periods=len(complete),
        evaluated_period=f"{complete[2].month_start:%Y-%m} to {complete[-1].month_start:%Y-%m}",
        findings=findings,
        not_evaluated=skipped,
    )
