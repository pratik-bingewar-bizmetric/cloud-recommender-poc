"""Tenant connection discovery and job-handler wiring for the deployable FinOps worker.

Two provider modes:

* ``fake``  - the env-gated instrumented fake provider (``services/testing/fake_provider.py``),
  allowed only with ``FINOPS_FAKE_PROVIDER_ENABLED=1`` and ``APP_ENV`` testing/development.
* ``databricks`` - the real path: ``DatabricksIngestionAdapter.ingest_claimed_job`` driven by a
  per-connection ``DatabricksBillingUsageFetcher`` (``system.billing.usage`` through the existing
  read-only, approval-gated ``DatabricksSqlService``). Paid SQL never runs unattended: without a
  signed approval token the fetch fails fast as 403 ``SQL_APPROVAL_REQUIRED`` (job is blocked,
  not retried) and nothing reaches the warehouse.

Every database access here runs under the claimed/selected tenant's RLS context.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.db.models import CloudConnectionModel
from cloud_recommender.db.session import set_tenant_context
from cloud_recommender.services.databricks.databricks_ingestion_adapter import (
    DatabricksIngestionAdapter,
    IngestedPage,
    IngestionHttpError,
    IngestionRunOutcome,
)
from cloud_recommender.services.databricks.ingestion_queue_service import (
    ClaimedJob,
    IngestionQueueService,
    StreamType,
)
from cloud_recommender.workers.health import sanitize

logger = structlog.get_logger(__name__)

PROVIDER_MODE_FAKE = "fake"
PROVIDER_MODE_DATABRICKS = "databricks"

# Streams the real (unattended) path can fetch. Others are never scheduled in databricks mode.
REAL_FETCHABLE_STREAMS: frozenset[StreamType] = frozenset({StreamType.DATABRICKS_USAGE})
FAKE_DEFAULT_STREAMS: tuple[StreamType, ...] = (StreamType.AI_METRICS,)
USAGE_PAGE_ROW_LIMIT = 50_000

JobHandler = Callable[[AsyncSession, ClaimedJob], Awaitable[IngestionRunOutcome | str]]
ApprovalTokenProvider = Callable[[ClaimedJob | None, str, str, str], Awaitable[str | None]]


@dataclass(frozen=True)
class SchedulableConnection:
    tenant_id: str
    connection_id: str
    workspace_id: str
    streams: tuple[StreamType, ...]
    sql_approved: bool


def resolve_provider_mode(environ: dict[str, str] | None = None) -> str:
    """``fake`` only when explicitly enabled in a non-production env; otherwise ``databricks``."""
    from cloud_recommender.services.testing.fake_provider import fake_provider_enabled

    env = os.environ if environ is None else environ
    if env.get("APP_ENV", "").strip().lower() == "production":
        return PROVIDER_MODE_DATABRICKS
    return PROVIDER_MODE_FAKE if fake_provider_enabled(env) else PROVIDER_MODE_DATABRICKS  # type: ignore[arg-type]


def _parse_streams(raw: Any) -> list[StreamType]:
    out: list[StreamType] = []
    if isinstance(raw, list | tuple):
        for item in raw:
            try:
                out.append(StreamType(str(item)))
            except ValueError:
                continue
    return out


def select_streams(cfg: dict[str, Any], provider_mode: str) -> tuple[list[StreamType], bool]:
    """Streams to schedule for one connection and whether paid SQL ingestion is approved.

    ``integration_config.worker_streams`` narrows the set; databricks mode only schedules streams
    with an unattended fetcher, and ``databricks_usage`` only when
    ``integration_config.sql_ingestion_approved`` is exactly ``true``.
    """
    sql_approved = cfg.get("sql_ingestion_approved") is True
    configured = _parse_streams(cfg.get("worker_streams"))
    if provider_mode == PROVIDER_MODE_FAKE:
        streams = configured or list(FAKE_DEFAULT_STREAMS)
    else:
        streams = [
            s for s in (configured or [StreamType.DATABRICKS_USAGE]) if s in REAL_FETCHABLE_STREAMS
        ]
    streams = [s for s in streams if s != StreamType.DATABRICKS_USAGE or sql_approved]
    return list(dict.fromkeys(streams)), sql_approved


async def list_tenant_connections(
    session: AsyncSession, tenant_id: str, *, provider_mode: str
) -> list[SchedulableConnection]:
    """Enabled Databricks connections of ONE tenant (RLS-scoped) with the streams to schedule."""
    await set_tenant_context(session, tenant_id)
    rows = (
        (
            await session.execute(
                select(CloudConnectionModel).where(
                    CloudConnectionModel.owner_tid == tenant_id,
                    CloudConnectionModel.provider == "databricks",
                )
            )
        )
        .scalars()
        .all()
    )
    out: list[SchedulableConnection] = []
    for row in rows:
        if getattr(row, "disabled_at", None) is not None or str(row.status).lower() in (
            "disabled",
            "archived",
            "deleted",
        ):
            continue
        cfg = row.integration_config or {}
        workspace_id = str(cfg.get("workspace_id") or row.scope_id or "").strip()
        if not workspace_id:
            continue
        streams, sql_approved = select_streams(cfg, provider_mode)
        if streams:
            out.append(
                SchedulableConnection(
                    tenant_id=tenant_id,
                    connection_id=str(row.id),
                    workspace_id=workspace_id,
                    streams=tuple(dict.fromkeys(streams)),
                    sql_approved=sql_approved,
                )
            )
    return out


async def _no_standing_approval(
    _claimed: ClaimedJob | None, _sql: str, _start: str, _end: str
) -> str | None:
    return None


class DatabricksBillingUsageFetcher:
    """``PaginatedBillingFetcher`` over ``system.billing.usage`` via ``DatabricksSqlService``.

    One bounded page per window (``LIMIT``); a full page is treated as truncation and refused so a
    partial window is never published. Blocking SDK calls run in a thread.
    """

    def __init__(
        self,
        sql_service: Any,
        *,
        approval_token_provider: ApprovalTokenProvider = _no_standing_approval,
        claimed: ClaimedJob | None = None,
        row_limit: int = USAGE_PAGE_ROW_LIMIT,
    ) -> None:
        self._sql = sql_service
        self._approval = approval_token_provider
        self._claimed = claimed
        self._limit = row_limit

    async def fetch_page(
        self,
        *,
        connection_id: str,
        workspace_id: str,
        window_start: datetime,
        window_end: datetime,
        cursor: str | None,
    ) -> IngestedPage:
        from cloud_recommender.services.databricks.billing_ingestion_service import (
            BillingIngestionService,
        )
        from cloud_recommender.services.databricks.billing_sql import build_usage_query

        _ = connection_id, cursor
        start_d: date = window_start.date()
        end_d: date = window_end.date()
        sql = build_usage_query(workspace_id, start_d, end_d, self._limit)
        token = await self._approval(self._claimed, sql, start_d.isoformat(), end_d.isoformat())
        if not token:
            # 403 => permanent: the adapter fails fast and the queue blocks the job (no retries).
            raise IngestionHttpError(
                "SQL_APPROVAL_REQUIRED: unattended system.billing.usage ingestion needs a signed "
                "human approval token; no statement was sent (FORBIDDEN).",
                status_code=403,
            )
        rows = await asyncio.to_thread(
            lambda: self._sql.execute_read_only_statement(
                sql,
                system_tables=["system.billing.usage"],
                is_approved=True,
                approval_token=token,
                date_start=start_d.isoformat(),
                date_end=end_d.isoformat(),
            )
        )
        if len(rows) >= self._limit:
            raise IngestionHttpError(
                f"Usage window returned the row limit ({self._limit}); refusing a truncated publish.",
                status_code=413,
            )
        records = [
            r for r in (BillingIngestionService._row_to_usage_record(row) for row in rows) if r
        ]
        return IngestedPage(records=records, next_cursor=None, page_index=0, total_expected_pages=1)


SqlServiceFactory = Callable[[dict[str, Any], dict[str, Any]], Any]


def _default_sql_service_factory(creds: dict[str, Any], cfg: dict[str, Any]) -> Any:
    from cloud_recommender.services.databricks.sql_client import DatabricksSqlService

    return DatabricksSqlService(
        host=str(cfg.get("workspace_url") or ""),
        warehouse_id=str(cfg.get("warehouse_id") or ""),
        workspace_id=str(cfg.get("workspace_id") or creds.get("scope_id") or ""),
        cloud=str(cfg.get("cloud") or "") or None,
        auth_type="pat",
        token=str(creds.get("token") or "") or None,
    )


def build_databricks_job_handler(
    queue_service: IngestionQueueService,
    adapter: DatabricksIngestionAdapter,
    *,
    sql_service_factory: SqlServiceFactory = _default_sql_service_factory,
    approval_token_provider: ApprovalTokenProvider = _no_standing_approval,
    credential_resolver: Callable[..., Awaitable[dict[str, Any]]] | None = None,
) -> JobHandler:
    """Real job handler: per-connection credentials + fetcher, executed by the shared adapter."""

    async def _handler(session: AsyncSession, claimed: ClaimedJob) -> IngestionRunOutcome | str:
        await set_tenant_context(session, claimed.tenant_id)
        try:
            stream = StreamType(claimed.stream)
        except ValueError:
            stream = None
        if stream not in REAL_FETCHABLE_STREAMS:
            return await queue_service.fail_job(
                session,
                claimed,
                status_code=None,
                error_message=f"No unattended provider fetcher for stream '{claimed.stream}'.",
            )
        try:
            parsed = uuid.UUID(claimed.connection_id)
        except ValueError:
            parsed = None
        row = None
        if parsed is not None:
            row = (
                await session.execute(
                    select(CloudConnectionModel).where(
                        CloudConnectionModel.id == parsed,
                        CloudConnectionModel.owner_tid == claimed.tenant_id,
                    )
                )
            ).scalar_one_or_none()
        if row is None:
            return await queue_service.fail_job(
                session, claimed, status_code=403, error_message="Connection not found (FORBIDDEN)."
            )
        resolver = credential_resolver
        if resolver is None:
            from cloud_recommender.services.databricks.worker_daemon import (
                resolve_connection_credentials_for_worker,
            )

            resolver = resolve_connection_credentials_for_worker
        try:
            creds = await resolver(
                session, tenant_id=claimed.tenant_id, connection_id=claimed.connection_id
            )
        except PermissionError as exc:
            return await queue_service.fail_job(
                session, claimed, status_code=403, error_message=sanitize(exc)
            )
        except Exception as exc:  # decrypt/config failures: never log the secret material
            logger.warning(
                "worker_credential_resolution_failed",
                tenant_id=claimed.tenant_id,
                job_id=str(claimed.job_id),
                error_type=type(exc).__name__,
            )
            return await queue_service.fail_job(
                session, claimed, status_code=401, error_message="Credential resolution failed."
            )
        cfg = dict(row.integration_config or {})
        cfg.setdefault("workspace_id", claimed.workspace_id)
        fetcher = DatabricksBillingUsageFetcher(
            sql_service_factory(creds, cfg),
            approval_token_provider=approval_token_provider,
            claimed=claimed,
        )
        return await adapter.ingest_claimed_job(session, claimed, fetcher)

    return _handler


def build_job_handler(provider_mode: str, queue_service: IngestionQueueService) -> JobHandler:
    if provider_mode == PROVIDER_MODE_FAKE:
        from cloud_recommender.services.testing.fake_provider import build_fake_provider_handler

        return build_fake_provider_handler(queue_service)  # type: ignore[no-any-return]
    adapter = DatabricksIngestionAdapter(queue_service=queue_service)
    return build_databricks_job_handler(queue_service, adapter)
