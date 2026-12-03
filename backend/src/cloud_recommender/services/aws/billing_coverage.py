"""Phase T1.3A: deterministic date-window semantics for persisted AWS AI billing snapshots.

Billing snapshots are period aggregates (monthly or daily). A snapshot is only ever counted
when its whole period lies inside the requested interval: expenditure is never prorated, and
a monthly aggregate is never presented as daily usage. Overlapping monthly/daily snapshots
for the same billing key are de-duplicated so spend cannot be counted twice.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal, Protocol

Granularity = Literal["DAILY", "MONTHLY", "OTHER"]
CoverageStatus = Literal["complete", "partial", "none"]

ROLLING_PRESET_DAYS = {"24h": 1, "7d": 7, "30d": 30, "90d": 90}
SUPPORTED_PRESETS = (*ROLLING_PRESET_DAYS, "current_month", "previous_month", "custom", "auto")


class SnapshotLike(Protocol):
    billing_period_start: datetime
    billing_period_end: datetime
    service_name: str
    usage_type: str
    region: str


@dataclass(frozen=True)
class ResolvedInterval:
    start: datetime
    end: datetime  # exclusive
    label: str
    preset: str


@dataclass
class SnapshotSelection:
    selected: list[Any] = field(default_factory=list)
    excluded_partial: list[Any] = field(default_factory=list)
    dropped_overlap: list[Any] = field(default_factory=list)
    coverage_status: CoverageStatus = "none"
    covered_days: int = 0
    requested_days: int = 0
    granularities: list[str] = field(default_factory=list)


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _midnight(d: datetime) -> datetime:
    return _utc(d).replace(hour=0, minute=0, second=0, microsecond=0)


def parse_iso_date(raw: str) -> datetime:
    """Parse YYYY-MM-DD to a timezone-aware UTC midnight; raises ValueError on bad input."""
    return datetime.combine(date.fromisoformat(raw), datetime.min.time(), tzinfo=UTC)


def infer_granularity(start: datetime, end: datetime) -> Granularity:
    span = (_utc(end) - _utc(start)).days
    if span == 1:
        return "DAILY"
    if 28 <= span <= 31 and _utc(start).day == 1:
        return "MONTHLY"
    return "OTHER"


def resolve_interval(
    preset: str,
    start_date: str | None,
    end_date: str | None,
    *,
    now: datetime,
    latest_available: tuple[datetime, datetime] | None = None,
) -> ResolvedInterval:
    """Resolve a preset or explicit dates to a half-open UTC interval [start, end)."""
    today = _midnight(now)
    if start_date and end_date:
        s, e = parse_iso_date(start_date), parse_iso_date(end_date)
        if e <= s:
            raise ValueError("end_date must be after start_date (end is exclusive).")
        return ResolvedInterval(s, e, f"{s:%Y-%m-%d} to {e:%Y-%m-%d} (exclusive)", "custom")
    if preset in ROLLING_PRESET_DAYS:
        days = ROLLING_PRESET_DAYS[preset]
        return ResolvedInterval(
            today - timedelta(days=days), today, f"Last {days}d to {today:%Y-%m-%d}", preset
        )
    first_this = today.replace(day=1)
    if preset == "current_month":
        return ResolvedInterval(
            first_this,
            today if today > first_this else first_this + timedelta(days=1),
            f"Current month {first_this:%Y-%m} (month to date)",
            preset,
        )
    if preset == "previous_month":
        prev_start = (first_this - timedelta(days=1)).replace(day=1)
        return ResolvedInterval(
            prev_start, first_this, f"Previous month {prev_start:%Y-%m}", preset
        )
    if preset == "auto":
        if latest_available is not None:
            s, e = latest_available
            return ResolvedInterval(
                _utc(s),
                _utc(e),
                f"Latest available billing period {_utc(s):%Y-%m-%d} to {_utc(e):%Y-%m-%d}",
                "auto",
            )
        prev_start = (first_this - timedelta(days=1)).replace(day=1)
        return ResolvedInterval(
            prev_start, first_this, f"Previous month {prev_start:%Y-%m}", "auto"
        )
    raise ValueError(f"Unsupported date range preset '{preset}'.")


def _key(row: SnapshotLike) -> tuple[str, str, str]:
    return (row.service_name, row.usage_type, row.region)


def _covers(dailies: Sequence[SnapshotLike], start: datetime, end: datetime) -> bool:
    have = {_utc(d.billing_period_start).date() for d in dailies}
    day = _utc(start).date()
    while day < _utc(end).date():
        if day not in have:
            return False
        day += timedelta(days=1)
    return True


def select_snapshots(rows: Sequence[SnapshotLike], interval: ResolvedInterval) -> SnapshotSelection:
    """Select snapshots wholly inside the interval and de-duplicate monthly/daily overlap."""
    req_s, req_e = _utc(interval.start), _utc(interval.end)
    sel = SnapshotSelection(requested_days=max((req_e - req_s).days, 0))
    contained: list[Any] = []
    for r in rows:
        rs, re_ = _utc(r.billing_period_start), _utc(r.billing_period_end)
        if rs >= req_s and re_ <= req_e:
            contained.append(r)
        elif rs < req_e and re_ > req_s:
            sel.excluded_partial.append(r)

    dailies: dict[tuple[str, str, str], list[Any]] = {}
    monthlies: list[Any] = []
    others: list[Any] = []
    for r in contained:
        g = infer_granularity(r.billing_period_start, r.billing_period_end)
        if g == "DAILY":
            dailies.setdefault(_key(r), []).append(r)
        elif g == "MONTHLY":
            monthlies.append(r)
        else:
            others.append(r)

    kept_daily_ids: set[int] = {id(d) for ds in dailies.values() for d in ds}
    kept_monthly: list[Any] = []
    for m in monthlies:
        ds = [
            d
            for d in dailies.get(_key(m), [])
            if _utc(m.billing_period_start)
            <= _utc(d.billing_period_start)
            < _utc(m.billing_period_end)
        ]
        if not ds:
            kept_monthly.append(m)
        elif _covers(ds, m.billing_period_start, m.billing_period_end):
            sel.dropped_overlap.append(m)  # daily rows fully cover the month: prefer finer grain
        else:
            kept_monthly.append(m)  # monthly aggregate is authoritative; drop its partial dailies
            for d in ds:
                kept_daily_ids.discard(id(d))
                sel.dropped_overlap.append(d)

    selected = (
        [r for ds in dailies.values() for r in ds if id(r) in kept_daily_ids]
        + kept_monthly
        + others
    )
    sel.selected = selected
    sel.granularities = sorted(
        {infer_granularity(r.billing_period_start, r.billing_period_end) for r in selected}
    )

    covered: set[date] = set()
    for r in selected:
        day = _utc(r.billing_period_start).date()
        while day < _utc(r.billing_period_end).date():
            covered.add(day)
            day += timedelta(days=1)
    interval_days = {(req_s + timedelta(days=i)).date() for i in range(sel.requested_days)}
    sel.covered_days = len(covered & interval_days)
    if not selected:
        sel.coverage_status = "none"
    elif sel.requested_days and sel.covered_days >= sel.requested_days:
        sel.coverage_status = "complete"
    else:
        sel.coverage_status = "partial"
    return sel
