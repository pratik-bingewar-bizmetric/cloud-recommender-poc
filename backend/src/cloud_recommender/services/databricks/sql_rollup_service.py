"""SQL aggregation, daily cost rollups, and tenant-safe FinOps cache (Phase 05.8b).

Provides:
- ``SqlRollupService``: SQL-level ``SUM`` / ``COUNT`` / ``GROUP BY`` aggregation over
  ``finops_daily_cost_rollups`` with automatic fallback to ``billing_usage_records``,
  preserving strict ``Decimal`` precision, ``CONFIRMED_FREE`` vs ``NO_PRICE`` semantics,
  mixed-currency isolation, and exact parity with ``aggregate_billing_rows()``.
- ``TenantSafeFinopsCache``: TTL in-memory cache keyed by the full 9-part tenant/scope/version
  tuple with single-flight per-key locking to prevent cache stampedes and cross-tenant leakage.
"""

from __future__ import annotations

import asyncio
import inspect
import re
import threading
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, TypeVar

import structlog
from sqlalchemy import Numeric, bindparam, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from cloud_recommender.services.databricks.financial_calculations import (
    FinancialAggregate,
    is_confirmed_free_sku,
)

logger = structlog.get_logger(__name__)

T = TypeVar("T")

FinopsCacheKey = tuple[
    str,  # tenant_id
    str,  # connection_id
    str | None,  # workspace_id
    str,  # period
    str | None,  # resource_id
    str | None,  # resource_type
    str,  # cost_basis
    str,  # calculation_version
    str,  # data_publication_version
]


def _to_decimal(val: Any) -> Decimal:
    """Convert numeric SQL result to Decimal without float precision loss."""
    if isinstance(val, Decimal):
        return val
    if val is None:
        return Decimal("0")
    return Decimal(str(val))


def _resolve_date_bounds(
    period: str = "month",
    start_date: str | None = None,
    end_date: str | None = None,
) -> tuple[str | None, str | None]:
    """Resolve inclusive (start_date, end_date) strings matching FinOpsAnalyticsService."""
    s_clean = start_date.strip() if isinstance(start_date, str) and start_date.strip() else None
    e_clean = end_date.strip() if isinstance(end_date, str) and end_date.strip() else None
    if s_clean and e_clean:
        return s_clean, e_clean

    p = (period or "month").strip()
    if ":" in p:
        parts = [x.strip() for x in p.split(":", 1)]
        if len(parts) != 2 or not parts[0] or not parts[1]:
            raise ValueError(f"Invalid custom period '{period}'. Expected YYYY-MM-DD:YYYY-MM-DD.")
        s_dt = datetime.strptime(parts[0], "%Y-%m-%d").date()
        e_dt = datetime.strptime(parts[1], "%Y-%m-%d").date()
        if s_dt > e_dt:
            raise ValueError(f"Invalid custom period '{period}': start date is after end date.")
        return s_dt.isoformat(), e_dt.isoformat()

    if p == "all":
        return s_clean, e_clean

    today = datetime.now(UTC).date()
    if p in ("7d", "14d", "30d", "90d"):
        days = int(p[:-1])
        return (today - timedelta(days=days - 1)).isoformat(), today.isoformat()
    if p == "12m":
        return (today - timedelta(days=364)).isoformat(), today.isoformat()
    if p == "last":
        first_this = today.replace(day=1)
        last_prev = first_this - timedelta(days=1)
        return last_prev.replace(day=1).isoformat(), last_prev.isoformat()
    if p == "quarter":
        q_month = ((today.month - 1) // 3) * 3 + 1
        return today.replace(month=q_month, day=1).isoformat(), today.isoformat()
    if p == "ytd":
        return today.replace(month=1, day=1).isoformat(), today.isoformat()

    return today.replace(day=1).isoformat(), today.isoformat()


async def _execute_sql(
    session: AsyncSession | Session,
    stmt: Any,
    params: dict[str, Any],
) -> Any:
    """Execute a parameterized SQL statement on either an AsyncSession or sync Session."""
    sql_stmt = text(stmt) if isinstance(stmt, str) else stmt
    result = session.execute(sql_stmt, params)
    if inspect.isawaitable(result):
        return await result
    return result


# --------------------------------------------------------------------------- tenant ownership
# Phase 05.8-H.2 forward stamping: Databricks financial rows are written under the tenant that
# owns the connection/workspace, never the legacy ``default`` placeholder when an owner is known.

LEGACY_DEFAULT_TENANT = "default"
_ADB_HOST_WS_RE = re.compile(r"adb-(\d+)\.", re.IGNORECASE)
_CONTEXT_TENANT_SQL = "SELECT NULLIF(current_setting('app.current_tenant_id', true), '')"


def _is_real_tenant(value: Any) -> bool:
    clean = str(value or "").strip()
    return bool(clean) and clean.lower() != LEGACY_DEFAULT_TENANT


def connection_workspace_ids(scope_id: Any, integration_config: Any) -> set[str]:
    """Workspace ids a persisted Databricks connection claims (scope, config, workspace URL)."""
    cfg = integration_config if isinstance(integration_config, dict) else {}
    found = {str(scope_id).strip()} if scope_id else set()
    if cfg.get("workspace_id"):
        found.add(str(cfg["workspace_id"]).strip())
    match = _ADB_HOST_WS_RE.search(str(cfg.get("workspace_url") or ""))
    if match:
        found.add(match.group(1))
    return {w for w in found if w}


def connection_keys(conn_id: Any, integration_config: Any) -> set[str]:
    """Identifiers by which ingestion rows reference a connection (row id, configured id)."""
    cfg = integration_config if isinstance(integration_config, dict) else {}
    keys = {str(conn_id)} if conn_id else set()
    if cfg.get("connection_id"):
        keys.add(str(cfg["connection_id"]).strip())
    return {k for k in keys if k}


def owners_from_connection_rows(
    rows: Sequence[Sequence[Any]],
    *,
    workspace_id: str | None,
    connection_id: str | None = None,
    fallback_to_workspace: bool = True,
) -> set[str]:
    """Owner tenants of the connections matching ``connection_id`` (preferred) or ``workspace_id``.

    ``rows`` are ``(id, owner_tid, scope_id, integration_config)`` of Databricks connections. A
    connection matched by id must also claim ``workspace_id`` when it claims any workspace.
    """
    if connection_id:
        by_conn: set[str] = set()
        for cid, owner, scope_id, cfg in rows:
            if connection_id in connection_keys(cid, cfg):
                claimed = connection_workspace_ids(scope_id, cfg)
                if workspace_id and claimed and workspace_id not in claimed:
                    continue
                by_conn.add(str(owner))
        if by_conn:
            return by_conn
    if not workspace_id or not fallback_to_workspace:
        return set()
    return {
        str(owner)
        for _cid, owner, scope_id, cfg in rows
        if workspace_id in connection_workspace_ids(scope_id, cfg)
    }


def _owner_rows_stmt() -> Any:
    from sqlalchemy import select

    from cloud_recommender.db.models import CloudConnectionModel

    return select(
        CloudConnectionModel.id,
        CloudConnectionModel.owner_tid,
        CloudConnectionModel.scope_id,
        CloudConnectionModel.integration_config,
    ).where(
        CloudConnectionModel.provider == "databricks",
        CloudConnectionModel.archived_at.is_(None),
    )


def _pick_owner(
    *,
    explicit: str | None,
    context_tenant: str | None,
    owners: set[str],
    workspace_id: str | None,
) -> str:
    if _is_real_tenant(context_tenant):
        return str(context_tenant).strip()
    if len(owners) == 1:
        return next(iter(owners))
    logger.warning(
        "tenant_owner_unresolved_legacy_default",
        workspace_id=workspace_id,
        candidate_owner_count=len(owners),
    )
    clean = (explicit or "").strip()
    return clean or LEGACY_DEFAULT_TENANT


def resolve_owning_tenant_sync(
    session: Session,
    *,
    workspace_id: str | None,
    connection_id: str | None = None,
    explicit: str | None = None,
) -> str:
    """Owning tenant for rows written through a sync session (see ``resolve_owning_tenant``)."""
    if _is_real_tenant(explicit):
        return str(explicit).strip()
    context_tenant = None
    owners: set[str] = set()
    try:
        if session.get_bind().dialect.name == "postgresql":
            context_tenant = session.execute(text(_CONTEXT_TENANT_SQL)).scalar()
        if not _is_real_tenant(context_tenant):
            rows = session.execute(_owner_rows_stmt()).all()
            owners = owners_from_connection_rows(
                rows, workspace_id=workspace_id, connection_id=connection_id
            )
    except SQLAlchemyError as exc:
        logger.warning("tenant_owner_lookup_failed", error_type=type(exc).__name__)
    return _pick_owner(
        explicit=explicit, context_tenant=context_tenant, owners=owners, workspace_id=workspace_id
    )


async def resolve_owning_tenant(
    session: AsyncSession | Session,
    *,
    workspace_id: str | None,
    connection_id: str | None = None,
    explicit: str | None = None,
) -> str:
    """Tenant that owns Databricks data for ``workspace_id``/``connection_id``.

    Order: an explicit non-legacy tenant; the transaction's RLS tenant context (the request or
    claimed-job tenant, which RLS ``WITH CHECK`` requires anyway); the single ``owner_tid`` of the
    visible Databricks connection(s) referencing the connection id or claiming the workspace;
    otherwise the explicit value or the legacy ``default`` (logged, never silently guessed).
    """
    if _is_real_tenant(explicit):
        return str(explicit).strip()
    if isinstance(session, Session):
        return resolve_owning_tenant_sync(
            session, workspace_id=workspace_id, connection_id=connection_id, explicit=explicit
        )
    context_tenant = None
    owners: set[str] = set()
    try:
        if session.get_bind().dialect.name == "postgresql":
            context_tenant = (await session.execute(text(_CONTEXT_TENANT_SQL))).scalar()
        if not _is_real_tenant(context_tenant):
            rows = (await session.execute(_owner_rows_stmt())).all()
            owners = owners_from_connection_rows(
                rows, workspace_id=workspace_id, connection_id=connection_id
            )
    except SQLAlchemyError as exc:
        logger.warning("tenant_owner_lookup_failed", error_type=type(exc).__name__)
    return _pick_owner(
        explicit=explicit, context_tenant=context_tenant, owners=owners, workspace_id=workspace_id
    )


@dataclass(frozen=True)
class _GroupedRow:
    usage_unit: str | None
    cost_basis: str | None
    match_status: str | None
    record_type: str | None
    pricing_matched: bool
    currency: str | None
    sku_name: str | None
    sum_qty: Decimal
    sum_cost: Decimal | None
    cnt: int


def _aggregate_grouped_rows(rows: Sequence[_GroupedRow]) -> FinancialAggregate:
    """Aggregate SQL GROUP BY rows into FinancialAggregate with exact aggregate_billing_rows parity."""
    if not rows:
        return FinancialAggregate(
            total_cost=None,
            dbu_cost=None,
            non_dbu_cost=None,
            total_dbu=None,
            effective_dbu_rate=None,
            allocated_cost=None,
            unallocated_cost=None,
            priced_row_count=0,
            unpriced_row_count=0,
            free_tier_row_count=0,
            total_row_count=0,
            pricing_coverage_ratio=0.0,
        )

    currencies = tuple(
        sorted({str(r.currency) for r in rows if r.pricing_matched and r.currency})
    )
    is_mixed = len(currencies) > 1
    single_currency = currencies[0] if len(currencies) == 1 else None

    usage_by_unit: dict[str, Decimal] = {}
    cost_by_basis: dict[str, Decimal] = {}
    priced_count = 0
    unpriced_count = 0
    free_tier_count = 0
    confirmed_free_count = 0
    total_row_count = 0
    dbu_rows = 0
    dbu_priced = 0

    total_cost_acc = Decimal("0")
    dbu_cost_acc = Decimal("0")
    non_dbu_cost_acc = Decimal("0")
    orig_acc = Decimal("0")
    retract_acc = Decimal("0")
    restate_acc = Decimal("0")
    confirmed_free_dbu_acc = Decimal("0")
    priced_dbu_acc = Decimal("0")
    list_est_acc = Decimal("0")
    provider_reported_acc = Decimal("0")
    invoice_reconciled_acc = Decimal("0")

    has_orig = False
    has_retract = False
    has_restate = False
    has_priced_dbu = False
    has_priced_non_dbu = False
    has_list_est = False
    has_provider_reported = False
    has_invoice_reconciled = False

    for r in rows:
        cnt = int(r.cnt)
        total_row_count += cnt
        unit = (r.usage_unit or "UNKNOWN").upper()
        qty = r.sum_qty
        usage_by_unit[unit] = usage_by_unit.get(unit, Decimal("0")) + qty

        row_match_status = str(r.match_status or "").upper()
        row_cost_basis = str(r.cost_basis or "").upper()
        cost = r.sum_cost
        is_confirmed_free = (
            is_confirmed_free_sku(r.sku_name or "")
            or row_match_status == "CONFIRMED_FREE"
            or row_cost_basis == "CONFIRMED_FREE"
        ) and (cost is None or cost == Decimal("0"))

        if is_confirmed_free:
            free_tier_count += cnt
            confirmed_free_count += cnt
            if unit == "DBU":
                confirmed_free_dbu_acc += qty
                dbu_rows += cnt
                dbu_priced += cnt
            cost_by_basis["CONFIRMED_FREE"] = cost_by_basis.get(
                "CONFIRMED_FREE", Decimal("0")
            ) + Decimal("0")
            continue

        if unit == "DBU":
            dbu_rows += cnt
            if r.pricing_matched:
                dbu_priced += cnt

        if r.pricing_matched and cost is not None and not is_mixed:
            priced_count += cnt
            total_cost_acc += cost
            basis = row_cost_basis or "LIST_PRICE_ESTIMATE"
            cost_by_basis[basis] = cost_by_basis.get(basis, Decimal("0")) + cost

            if basis == "LIST_PRICE_ESTIMATE":
                has_list_est = True
                list_est_acc += cost
            elif basis in ("PROVIDER_REPORTED", "PROVIDER_COST"):
                has_provider_reported = True
                provider_reported_acc += cost
            elif basis == "INVOICE_RECONCILED":
                has_invoice_reconciled = True
                invoice_reconciled_acc += cost

            rtype = str(r.record_type or "ORIGINAL").upper()
            if rtype == "RETRACTION":
                has_retract = True
                retract_acc += cost
            elif rtype == "RESTATEMENT":
                has_restate = True
                restate_acc += cost
            else:
                has_orig = True
                orig_acc += cost

            if unit == "DBU":
                has_priced_dbu = True
                dbu_cost_acc += cost
                priced_dbu_acc += qty
            else:
                has_priced_non_dbu = True
                non_dbu_cost_acc += cost
        else:
            unpriced_count += cnt

    total_dbu = usage_by_unit.get("DBU")
    total_cost = None if (is_mixed or priced_count == 0) else total_cost_acc
    dbu_cost = None if (is_mixed or not has_priced_dbu) else dbu_cost_acc
    non_dbu_cost = None if (is_mixed or not has_priced_non_dbu) else non_dbu_cost_acc
    allocated_cost = None if (is_mixed or priced_count == 0) else Decimal("0")
    unallocated_cost = None if (is_mixed or priced_count == 0) else total_cost_acc

    effective_dbu_rate: Decimal | None = None
    if dbu_cost is not None and total_dbu is not None and total_dbu > Decimal("0"):
        effective_dbu_rate = dbu_cost / total_dbu

    coverage = (
        round(dbu_priced / dbu_rows, 4)
        if dbu_rows > 0
        else (1.0 if (priced_count > 0 or free_tier_count > 0) else 0.0)
    )

    return FinancialAggregate(
        total_cost=total_cost,
        dbu_cost=dbu_cost,
        non_dbu_cost=non_dbu_cost,
        total_dbu=total_dbu,
        effective_dbu_rate=effective_dbu_rate,
        allocated_cost=allocated_cost,
        unallocated_cost=unallocated_cost,
        priced_row_count=priced_count,
        unpriced_row_count=unpriced_count,
        free_tier_row_count=free_tier_count,
        total_row_count=total_row_count,
        pricing_coverage_ratio=coverage,
        usage_by_unit=usage_by_unit,
        cost_by_basis=cost_by_basis,
        original_cost=None if is_mixed or not has_orig else orig_acc,
        retraction_cost=None if is_mixed or not has_retract else retract_acc,
        restatement_cost=None if is_mixed or not has_restate else restate_acc,
        duplicate_rows_excluded=0,
        currencies=currencies,
        single_currency=single_currency,
        is_mixed_currency=is_mixed,
        confirmed_free_dbu=confirmed_free_dbu_acc,
        priced_dbu=priced_dbu_acc,
        confirmed_free_row_count=confirmed_free_count,
        estimated_list_cost=None if is_mixed or not has_list_est else list_est_acc,
        provider_reported_cost=(
            None if is_mixed or not has_provider_reported else provider_reported_acc
        ),
        invoice_reconciled_cost=(
            None if is_mixed or not has_invoice_reconciled else invoice_reconciled_acc
        ),
    )


class SqlRollupService:
    """SQL aggregation and daily cost rollup manager for Databricks FinOps."""

    async def query_sql_summary(
        self,
        session: AsyncSession | Session,
        tenant_id: str,
        workspace_id: str | None = None,
        period: str = "month",
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> FinancialAggregate:
        """Compute FinancialAggregate via SQL SUM/COUNT/GROUP BY over daily rollups or raw usage.

        Queries ``finops_daily_cost_rollups`` first; if the rollup table is missing or has no
        matching rows for the tenant/workspace/window, falls back to ``billing_usage_records``.
        """
        s_date, e_date = _resolve_date_bounds(
            period=period, start_date=start_date, end_date=end_date
        )

        params: dict[str, Any] = {"tenant_id": tenant_id}
        where_clauses = ["tenant_id = :tenant_id"]
        if workspace_id is not None:
            where_clauses.append("workspace_id = :workspace_id")
            params["workspace_id"] = workspace_id
        if s_date is not None:
            where_clauses.append("usage_date >= :start_date")
            params["start_date"] = s_date
        if e_date is not None:
            where_clauses.append("usage_date <= :end_date")
            params["end_date"] = e_date

        where_sql = " AND ".join(where_clauses)

        rollup_sql = f"""
            SELECT
                usage_unit,
                cost_basis,
                match_status,
                record_type,
                pricing_matched,
                currency,
                sku_name,
                COALESCE(SUM(total_usage_quantity), 0) AS sum_qty,
                SUM(total_effective_cost) AS sum_cost,
                COALESCE(SUM(row_count), 0) AS cnt
            FROM finops_daily_cost_rollups
            WHERE {where_sql}
            GROUP BY
                usage_unit,
                cost_basis,
                match_status,
                record_type,
                pricing_matched,
                currency,
                sku_name
        """

        grouped: list[_GroupedRow] = []
        try:
            res = await _execute_sql(session, rollup_sql, params)
            for row in res.fetchall():
                grouped.append(
                    _GroupedRow(
                        usage_unit=row[0],
                        cost_basis=row[1],
                        match_status=row[2],
                        record_type=row[3],
                        pricing_matched=bool(row[4]),
                        currency=row[5],
                        sku_name=row[6],
                        sum_qty=_to_decimal(row[7]),
                        sum_cost=_to_decimal(row[8]) if row[8] is not None else None,
                        cnt=int(row[9] or 0),
                    )
                )
        except SQLAlchemyError as exc:
            logger.debug(
                "finops_rollup_query_fallback",
                tenant_id=tenant_id,
                workspace_id=workspace_id,
                reason=type(exc).__name__,
            )
            grouped = []

        if not grouped:
            raw_sql = f"""
                SELECT
                    usage_unit,
                    cost_basis,
                    match_status,
                    record_type,
                    pricing_matched,
                    currency,
                    sku_name,
                    COALESCE(SUM(usage_quantity), 0) AS sum_qty,
                    SUM(effective_cost) AS sum_cost,
                    COUNT(*) AS cnt
                FROM billing_usage_records
                WHERE {where_sql}
                GROUP BY
                    usage_unit,
                    cost_basis,
                    match_status,
                    record_type,
                    pricing_matched,
                    currency,
                    sku_name
            """
            res = await _execute_sql(session, raw_sql, params)
            for row in res.fetchall():
                grouped.append(
                    _GroupedRow(
                        usage_unit=row[0],
                        cost_basis=row[1],
                        match_status=row[2],
                        record_type=row[3],
                        pricing_matched=bool(row[4]),
                        currency=row[5],
                        sku_name=row[6],
                        sum_qty=_to_decimal(row[7]),
                        sum_cost=_to_decimal(row[8]) if row[8] is not None else None,
                        cnt=int(row[9] or 0),
                    )
                )

        return _aggregate_grouped_rows(grouped)

    async def refresh_rollups_for_workspace(
        self,
        session: AsyncSession | Session,
        tenant_id: str | None,
        workspace_id: str,
    ) -> int:
        """Idempotently rebuild ``finops_daily_cost_rollups`` for one tenant workspace.

        A missing or legacy ``default`` tenant is resolved to the workspace's owning tenant
        (RLS context, else the owning Databricks connection) so rollups are never stamped
        ``default`` when the owner is known. Calculations are unchanged.
        """
        tenant_id = await resolve_owning_tenant(
            session, workspace_id=workspace_id, explicit=tenant_id
        )
        params = {"tenant_id": tenant_id, "workspace_id": workspace_id}

        await _execute_sql(
            session,
            "DELETE FROM finops_daily_cost_rollups "
            "WHERE tenant_id = :tenant_id AND workspace_id = :workspace_id",
            params,
        )

        agg_sql = """
            SELECT
                usage_date,
                cloud,
                sku_name,
                billing_origin_product,
                usage_unit,
                record_type,
                cost_basis,
                match_status,
                pricing_matched,
                currency,
                COALESCE(SUM(usage_quantity), 0) AS total_usage_quantity,
                SUM(effective_cost) AS total_effective_cost,
                COUNT(*) AS row_count
            FROM billing_usage_records
            WHERE tenant_id = :tenant_id AND workspace_id = :workspace_id
            GROUP BY
                usage_date,
                cloud,
                sku_name,
                billing_origin_product,
                usage_unit,
                record_type,
                cost_basis,
                match_status,
                pricing_matched,
                currency
        """
        res = await _execute_sql(session, agg_sql, params)
        rows = res.fetchall()
        if not rows:
            return 0

        now_dt = datetime.now(UTC)
        insert_sql = """
            INSERT INTO finops_daily_cost_rollups (
                id,
                tenant_id,
                workspace_id,
                usage_date,
                cloud,
                sku_name,
                billing_origin_product,
                usage_unit,
                record_type,
                cost_basis,
                match_status,
                pricing_matched,
                currency,
                total_usage_quantity,
                total_effective_cost,
                row_count,
                updated_at
            ) VALUES (
                :id,
                :tenant_id,
                :workspace_id,
                :usage_date,
                :cloud,
                :sku_name,
                :billing_origin_product,
                :usage_unit,
                :record_type,
                :cost_basis,
                :match_status,
                :pricing_matched,
                :currency,
                :total_usage_quantity,
                :total_effective_cost,
                :row_count,
                :updated_at
            )
        """
        insert_stmt = text(insert_sql).bindparams(
            bindparam("total_usage_quantity", type_=Numeric(38, 18)),
            bindparam("total_effective_cost", type_=Numeric(38, 18)),
        )
        inserted = 0
        for row in rows:
            await _execute_sql(
                session,
                insert_stmt,
                {
                    "id": str(uuid.uuid4()),
                    "tenant_id": tenant_id,
                    "workspace_id": workspace_id,
                    "usage_date": row[0],
                    "cloud": row[1],
                    "sku_name": row[2],
                    "billing_origin_product": row[3],
                    "usage_unit": row[4],
                    "record_type": row[5],
                    "cost_basis": row[6],
                    "match_status": row[7],
                    "pricing_matched": bool(row[8]),
                    "currency": row[9],
                    "total_usage_quantity": _to_decimal(row[10]),
                    "total_effective_cost": (
                        _to_decimal(row[11]) if row[11] is not None else None
                    ),
                    "row_count": int(row[12] or 0),
                    "updated_at": now_dt,
                },
            )
            inserted += 1

        flush_res = session.flush()
        if inspect.isawaitable(flush_res):
            await flush_res
        return inserted


class TenantSafeFinopsCache:
    """Tenant-isolated TTL in-memory cache with per-key single-flight locking.

    Keys are strict 9-tuples:
    ``(tenant_id, connection_id, workspace_id, period, resource_id, resource_type,
    cost_basis, calculation_version, data_publication_version)``.
    """

    def __init__(self, ttl_seconds: float = 60.0, max_entries: int = 2048) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._entries: dict[FinopsCacheKey, tuple[float, Any]] = {}
        self._sync_guard = threading.Lock()
        self._sync_locks: dict[FinopsCacheKey, threading.Lock] = {}
        self._async_locks: dict[FinopsCacheKey, asyncio.Lock] = {}

    @staticmethod
    def build_key(
        *,
        tenant_id: str,
        connection_id: str,
        workspace_id: str | None = None,
        period: str = "month",
        resource_id: str | None = None,
        resource_type: str | None = None,
        cost_basis: str = "LIST_PRICE_ESTIMATE",
        calculation_version: str = "v2.0.0-canonical",
        data_publication_version: str = "v1",
    ) -> FinopsCacheKey:
        """Build a canonical 9-tuple cache key."""
        return (
            tenant_id or "default",
            connection_id,
            workspace_id,
            period,
            resource_id,
            resource_type,
            cost_basis,
            calculation_version,
            data_publication_version,
        )

    def get(self, key: FinopsCacheKey) -> Any | None:
        """Return cached value if present and unexpired, else None."""
        with self._sync_guard:
            item = self._entries.get(key)
            if item is None:
                return None
            expires_at, value = item
            if time.monotonic() >= expires_at:
                self._entries.pop(key, None)
                return None
            return value

    def set(self, key: FinopsCacheKey, value: Any) -> None:
        """Store value in cache under key with configured TTL."""
        with self._sync_guard:
            if len(self._entries) >= self.max_entries and key not in self._entries:
                now = time.monotonic()
                expired = [k for k, (exp, _) in self._entries.items() if now >= exp]
                for k in expired:
                    self._entries.pop(k, None)
                if len(self._entries) >= self.max_entries:
                    oldest_key = next(iter(self._entries))
                    self._entries.pop(oldest_key, None)
            self._entries[key] = (time.monotonic() + self.ttl_seconds, value)

    def invalidate_workspace(self, tenant_id: str, workspace_id: str | None = None) -> int:
        """Invalidate all cache entries for ``tenant_id`` and ``workspace_id``.

        Never touches entries belonging to any other tenant.
        """
        with self._sync_guard:
            to_delete = [
                k
                for k in self._entries
                if k[0] == tenant_id
                and (workspace_id is None or k[2] == workspace_id or k[2] is None)
            ]
            for k in to_delete:
                self._entries.pop(k, None)
            return len(to_delete)

    def clear(self) -> None:
        """Clear all cached entries and locks."""
        with self._sync_guard:
            self._entries.clear()
            self._sync_locks.clear()
            self._async_locks.clear()

    def _get_sync_lock(self, key: FinopsCacheKey) -> threading.Lock:
        with self._sync_guard:
            lock = self._sync_locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._sync_locks[key] = lock
            return lock

    def _get_async_lock(self, key: FinopsCacheKey) -> asyncio.Lock:
        with self._sync_guard:
            lock = self._async_locks.get(key)
            if lock is None:
                lock = asyncio.Lock()
                self._async_locks[key] = lock
            return lock

    def get_or_compute_sync(self, key: FinopsCacheKey, factory: Callable[[], T]) -> T:
        """Return cached value or compute once under a per-key threading lock."""
        cached = self.get(key)
        if cached is not None:
            return cached  # type: ignore[no-any-return]
        lock = self._get_sync_lock(key)
        with lock:
            cached = self.get(key)
            if cached is not None:
                return cached  # type: ignore[no-any-return]
            value = factory()
            self.set(key, value)
            return value

    async def get_or_compute(
        self,
        key: FinopsCacheKey,
        factory: Callable[[], Awaitable[T] | T],
    ) -> T:
        """Return cached value or compute once under a per-key single-flight asyncio.Lock."""
        cached = self.get(key)
        if cached is not None:
            return cached  # type: ignore[no-any-return]
        lock = self._get_async_lock(key)
        async with lock:
            cached = self.get(key)
            if cached is not None:
                return cached  # type: ignore[no-any-return]
            result = factory()
            value = await result if inspect.isawaitable(result) else result
            self.set(key, value)
            return value  # type: ignore[return-value]
