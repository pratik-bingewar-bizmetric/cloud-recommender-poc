"""Automated API Ingestion Adapter for Databricks & Multi-Cloud FinOps (Phase 05.2).

Implements Architecture v4 invariants:
- Independent per-provider capability discovery (AWS Databricks vs Azure Databricks vs
  native AWS/Bedrock vs native Azure/OpenAI) with zero cross-provider 403 contamination.
- Historical backfill (configurable duration) and incremental ingestion from persisted
  checkpoints with overlapping lookback windows.
- Resumable cursor pagination with atomic batch staging via ``IngestionQueueService``
  (``stage_batch`` + ``publish_and_complete``).
- Checkpoint advancement ONLY after atomic batch publish succeeds.
- Deterministic SKU pricing via ``resolve_effective_sku_price`` and stable idempotency
  keys via ``charge_identity_key``, preserving signed ORIGINAL/RETRACTION/RESTATEMENT rows.
- Permanent 403/401 circuit breaking (no retry storm), bounded 429/5xx retry, and
  connection-level ingestion budget enforcement.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any, Protocol

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.db.models import (
    DatabricksDbuUsageRecordModel,
    DatabricksIngestionCheckpointModel,
    FinopsIngestionJobModel,
)
from cloud_recommender.db.session import set_tenant_context
from cloud_recommender.schemas.billing_ingestion import BillingPriceRecord, BillingUsageRecord
from cloud_recommender.services.databricks.billing_sql import parse_timestamp
from cloud_recommender.services.databricks.financial_calculations import (
    charge_identity_key,
    resolve_effective_sku_price,
)
from cloud_recommender.services.databricks.ingestion_queue_service import (
    ClaimedJob,
    ErrorDisposition,
    IngestionQueueService,
    StreamType,
    classify_ingestion_error,
)
from cloud_recommender.services.databricks.sql_rollup_service import (
    LEGACY_DEFAULT_TENANT,
    owners_from_connection_rows,
)

logger = structlog.get_logger(__name__)


class TenantOwnershipError(ValueError):
    """A claimed job is not owned by a real tenant, or its connection belongs to another tenant.

    Raised before any provider call or write so new Databricks data is never stamped with the
    legacy ``default`` tenant or a tenant that does not own the connection (Phase 05.8-H.2).
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


async def verify_claimed_job_tenant(session: AsyncSession, claimed: ClaimedJob) -> str:
    """Return the tenant that owns ``claimed`` or raise ``TenantOwnershipError``.

    The claimed job's tenant is authoritative (it is the RLS context for all writes). It must be a
    real tenant, and any visible Databricks connection referenced by the job's connection id must
    be owned by that tenant.
    """
    tenant = (claimed.tenant_id or "").strip()
    if not tenant or tenant.lower() == LEGACY_DEFAULT_TENANT:
        raise TenantOwnershipError(
            "LEGACY_DEFAULT_TENANT_JOB",
            "Refusing to ingest a job owned by the legacy 'default' tenant; re-enqueue it under "
            "the owning tenant of the connection.",
        )
    from cloud_recommender.db.models import CloudConnectionModel

    rows = (
        await session.execute(
            select(
                CloudConnectionModel.id,
                CloudConnectionModel.owner_tid,
                CloudConnectionModel.scope_id,
                CloudConnectionModel.integration_config,
            ).where(
                CloudConnectionModel.provider == "databricks",
                CloudConnectionModel.archived_at.is_(None),
            )
        )
    ).all()
    # Only an explicit connection-id reference is authoritative here: several tenants may
    # legitimately connect the same workspace, so a workspace claim alone is not a mismatch.
    owners = owners_from_connection_rows(
        rows,
        workspace_id=claimed.workspace_id,
        connection_id=claimed.connection_id,
        fallback_to_workspace=False,
    )
    if owners and tenant.lower() not in {o.lower() for o in owners}:
        raise TenantOwnershipError(
            "CONNECTION_TENANT_MISMATCH",
            "The claimed job's tenant does not own the referenced Databricks connection.",
        )
    return tenant


class ProviderKind(StrEnum):
    """Independent cloud/platform providers evaluated during capability discovery."""

    AWS_DATABRICKS = "aws_databricks"
    AZURE_DATABRICKS = "azure_databricks"
    NATIVE_AWS_BEDROCK = "native_aws_bedrock"
    NATIVE_AZURE_OPENAI = "native_azure_openai"


class CapabilityStatus(StrEnum):
    """Per-provider capability probe result."""

    AVAILABLE = "AVAILABLE"
    BLOCKED_403 = "BLOCKED_403"
    UNAUTHENTICATED_401 = "UNAUTHENTICATED_401"
    TRANSIENT_ERROR = "TRANSIENT_ERROR"
    NOT_CONFIGURED = "NOT_CONFIGURED"


class IngestionHttpError(Exception):
    """Structured HTTP/SDK error raised by paginated source fetchers or capability probes."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.retry_after_seconds = retry_after_seconds


@dataclass(frozen=True)
class ProviderCapabilityProbe:
    """Result of probing a single provider's API/credential capability."""

    provider: ProviderKind
    connection_id: str
    workspace_id: str
    status: CapabilityStatus
    reason: str | None = None
    probed_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True)
class CapabilityDiscoveryResult:
    """Aggregated independent capability discovery results for a tenant."""

    tenant_id: str
    capabilities: dict[ProviderKind, ProviderCapabilityProbe]

    def is_available(self, provider: ProviderKind) -> bool:
        probe = self.capabilities.get(provider)
        return probe is not None and probe.status == CapabilityStatus.AVAILABLE

    def blocked_providers(self) -> list[ProviderKind]:
        return [
            p
            for p, probe in self.capabilities.items()
            if probe.status in (CapabilityStatus.BLOCKED_403, CapabilityStatus.UNAUTHENTICATED_401)
        ]


@dataclass(frozen=True)
class IngestedPage:
    """Single page returned by a paginated billing/usage fetcher."""

    records: list[BillingUsageRecord]
    next_cursor: str | None = None
    page_index: int = 0
    total_expected_pages: int | None = None
    cost_units: int = 1


class PaginatedBillingFetcher(Protocol):
    """Protocol for paginated provider usage fetchers."""

    async def fetch_page(
        self,
        *,
        connection_id: str,
        workspace_id: str,
        window_start: datetime,
        window_end: datetime,
        cursor: str | None,
    ) -> IngestedPage: ...


@dataclass(frozen=True)
class IngestionRunOutcome:
    """Outcome summary for one automated ingestion adapter execution."""

    job_id: str
    status: str
    mode: str
    window_start: datetime
    window_end: datetime
    pages_received: int
    expected_pages: int
    records_ingested: int
    duplicates_skipped: int
    budget_units_spent: int
    checkpoint_advanced: bool
    last_cursor: str | None = None
    error_code: str | None = None
    error_message: str | None = None


def _status_code_from_exc(exc: Exception) -> int | None:
    if isinstance(exc, IngestionHttpError):
        return exc.status_code
    raw = getattr(exc, "status_code", None)
    return int(raw) if isinstance(raw, int) else None


def _checkpoint_domain(stream: StreamType) -> str:
    return f"finops_ingestion:{stream.value}"


def _parse_checkpoint_notes(notes: str | None) -> dict[str, Any]:
    if not notes:
        return {}
    try:
        parsed = json.loads(notes)
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


async def _default_sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)


class DatabricksIngestionAdapter:
    """Automated paginated ingestion adapter with checkpoints, atomic staging, and 403 isolation."""

    def __init__(
        self,
        queue_service: IngestionQueueService | None = None,
        *,
        backfill_days: int = 30,
        lookback_hours: int = 24,
        max_page_retries: int = 3,
        base_backoff_seconds: float = 0.25,
        sleep_fn: Callable[[float], Awaitable[None]] = _default_sleep,
    ) -> None:
        self.queue_service = queue_service or IngestionQueueService()
        self.backfill_days = backfill_days
        self.lookback_hours = lookback_hours
        self.max_page_retries = max_page_retries
        self.base_backoff_seconds = base_backoff_seconds
        self._sleep_fn = sleep_fn

    async def discover_capabilities(
        self,
        *,
        tenant_id: str,
        probes: dict[
            ProviderKind,
            tuple[str, str, Callable[[], Awaitable[None]]],
        ],
        now: datetime | None = None,
    ) -> CapabilityDiscoveryResult:
        """Probe each provider independently without cross-provider error propagation.

        A 403 PAT blocker on ``AZURE_DATABRICKS`` marks only ``AZURE_DATABRICKS`` as
        ``BLOCKED_403``; ``AWS_DATABRICKS``, ``NATIVE_AWS_BEDROCK``, and
        ``NATIVE_AZURE_OPENAI`` remain independently evaluated.
        """
        ref_now = now or datetime.now(UTC)
        results: dict[ProviderKind, ProviderCapabilityProbe] = {}

        for provider, (connection_id, workspace_id, probe_fn) in probes.items():
            try:
                await probe_fn()
                results[provider] = ProviderCapabilityProbe(
                    provider=provider,
                    connection_id=connection_id,
                    workspace_id=workspace_id,
                    status=CapabilityStatus.AVAILABLE,
                    probed_at=ref_now,
                )
            except Exception as exc:  # noqa: BLE001 - isolate every provider probe
                code = _status_code_from_exc(exc)
                disposition = classify_ingestion_error(code, str(exc))
                if disposition == ErrorDisposition.PERMANENT_FORBIDDEN:
                    cap_status = CapabilityStatus.BLOCKED_403
                elif disposition == ErrorDisposition.PERMANENT_AUTH:
                    cap_status = CapabilityStatus.UNAUTHENTICATED_401
                else:
                    cap_status = CapabilityStatus.TRANSIENT_ERROR

                logger.warning(
                    "provider_capability_probe_failed",
                    tenant_id=tenant_id,
                    provider=provider.value,
                    connection_id=connection_id,
                    status=cap_status.value,
                    status_code=code,
                )
                results[provider] = ProviderCapabilityProbe(
                    provider=provider,
                    connection_id=connection_id,
                    workspace_id=workspace_id,
                    status=cap_status,
                    reason=str(exc)[:300],
                    probed_at=ref_now,
                )

        return CapabilityDiscoveryResult(tenant_id=tenant_id, capabilities=results)

    async def get_checkpoint(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        connection_id: str,
        workspace_id: str,
        stream: StreamType,
    ) -> DatabricksIngestionCheckpointModel | None:
        """Fetch persisted checkpoint for a tenant/connection/workspace/stream."""
        await set_tenant_context(session, tenant_id)
        stmt = select(DatabricksIngestionCheckpointModel).where(
            DatabricksIngestionCheckpointModel.tenant_id == tenant_id,
            DatabricksIngestionCheckpointModel.connection_id == connection_id,
            DatabricksIngestionCheckpointModel.workspace_id == workspace_id,
            DatabricksIngestionCheckpointModel.domain == _checkpoint_domain(stream),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    def compute_window(
        self,
        checkpoint: DatabricksIngestionCheckpointModel | None,
        *,
        now: datetime | None = None,
        backfill_days: int | None = None,
        lookback_hours: int | None = None,
    ) -> tuple[str, datetime, datetime, str | None]:
        """Compute (mode, window_start, window_end, resume_cursor) from persisted checkpoint."""
        ref_now = now or datetime.now(UTC)
        days = self.backfill_days if backfill_days is None else backfill_days
        overlap_h = self.lookback_hours if lookback_hours is None else lookback_hours

        if checkpoint is None:
            return (
                "BACKFILL",
                ref_now - timedelta(days=days),
                ref_now,
                None,
            )

        notes = _parse_checkpoint_notes(checkpoint.notes)
        watermark_raw = notes.get("watermark_end")
        resume_cursor = notes.get("resume_cursor")
        if isinstance(watermark_raw, str) and watermark_raw:
            watermark_dt = datetime.fromisoformat(watermark_raw.replace("Z", "+00:00")).astimezone(
                UTC
            )
            window_start = watermark_dt - timedelta(hours=overlap_h)
            return ("INCREMENTAL", window_start, ref_now, resume_cursor)

        return (
            "BACKFILL",
            ref_now - timedelta(days=days),
            ref_now,
            resume_cursor,
        )

    async def _fetch_page_with_retry(
        self,
        fetcher: PaginatedBillingFetcher,
        *,
        connection_id: str,
        workspace_id: str,
        window_start: datetime,
        window_end: datetime,
        cursor: str | None,
    ) -> IngestedPage:
        """Fetch one page with bounded 429/5xx retry and immediate 403/401 fail-fast."""
        attempt = 0
        while True:
            try:
                return await fetcher.fetch_page(
                    connection_id=connection_id,
                    workspace_id=workspace_id,
                    window_start=window_start,
                    window_end=window_end,
                    cursor=cursor,
                )
            except Exception as exc:
                code = _status_code_from_exc(exc)
                disposition = classify_ingestion_error(code, str(exc))
                if disposition in (
                    ErrorDisposition.PERMANENT_FORBIDDEN,
                    ErrorDisposition.PERMANENT_AUTH,
                ):
                    # Never retry permanent 403/401 errors.
                    raise
                if attempt >= self.max_page_retries:
                    raise
                retry_after = (
                    exc.retry_after_seconds
                    if isinstance(exc, IngestionHttpError) and exc.retry_after_seconds is not None
                    else self.base_backoff_seconds * (2**attempt)
                )
                attempt += 1
                await self._sleep_fn(retry_after)

    async def ingest_claimed_job(
        self,
        session: AsyncSession,
        claimed: ClaimedJob,
        fetcher: PaginatedBillingFetcher,
        *,
        price_catalog: dict[tuple[str, str, str], BillingPriceRecord] | None = None,
        backfill_days: int | None = None,
        lookback_hours: int | None = None,
        now: datetime | None = None,
    ) -> IngestionRunOutcome:
        """Execute paginated ingestion for a claimed job with atomic staging and checkpointing."""
        await set_tenant_context(session, claimed.tenant_id)
        await verify_claimed_job_tenant(session, claimed)
        ref_now = now or datetime.now(UTC)
        stream = StreamType(claimed.stream)

        job_stmt = select(FinopsIngestionJobModel).where(
            FinopsIngestionJobModel.id == claimed.job_id
        )
        job = (await session.execute(job_stmt)).scalar_one_or_none()
        if job is None:
            raise ValueError(f"Claimed job {claimed.job_id} not found.")

        checkpoint = await self.get_checkpoint(
            session,
            tenant_id=claimed.tenant_id,
            connection_id=claimed.connection_id,
            workspace_id=claimed.workspace_id,
            stream=stream,
        )
        mode, window_start, window_end, resume_cursor = self.compute_window(
            checkpoint,
            now=ref_now,
            backfill_days=backfill_days,
            lookback_hours=lookback_hours,
        )

        remaining_budget = max(0, job.budget_limit_units - job.budget_used_units)
        if remaining_budget <= 0:
            status = await self.queue_service.fail_job(
                session,
                claimed,
                status_code=429,
                error_message="Connection ingestion budget exhausted.",
                now=ref_now,
            )
            return IngestionRunOutcome(
                job_id=str(claimed.job_id),
                status=status,
                mode=mode,
                window_start=window_start,
                window_end=window_end,
                pages_received=0,
                expected_pages=0,
                records_ingested=0,
                duplicates_skipped=0,
                budget_units_spent=0,
                checkpoint_advanced=False,
                last_cursor=resume_cursor,
                error_code="BUDGET_EXHAUSTED",
                error_message="Connection ingestion budget exhausted.",
            )

        collected_records: list[BillingUsageRecord] = []
        pages_received = 0
        expected_pages = 1
        budget_spent = 0
        cursor = resume_cursor
        last_completed_cursor = resume_cursor

        try:
            while True:
                if budget_spent + 1 > remaining_budget:
                    raise IngestionHttpError(
                        f"Connection ingestion budget exceeded ({budget_spent}/{remaining_budget}).",
                        status_code=429,
                    )

                page = await self._fetch_page_with_retry(
                    fetcher,
                    connection_id=claimed.connection_id,
                    workspace_id=claimed.workspace_id,
                    window_start=window_start,
                    window_end=window_end,
                    cursor=cursor,
                )
                pages_received += 1
                budget_spent += max(1, page.cost_units)
                if page.total_expected_pages is not None and page.total_expected_pages > 0:
                    expected_pages = max(expected_pages, page.total_expected_pages)
                collected_records.extend(page.records)
                last_completed_cursor = page.next_cursor

                if page.next_cursor is None:
                    break
                if page.next_cursor == cursor:
                    raise ValueError("Pagination cursor stalled without advancing.")
                cursor = page.next_cursor

            if pages_received < expected_pages:
                # Stage incomplete batch so audit trail exists, then refuse publish.
                incomplete_batch = await self.queue_service.stage_batch(
                    session,
                    claimed,
                    expected_pages=expected_pages,
                    received_pages=pages_received,
                    record_count=len(collected_records),
                    checksum=self._compute_checksum(collected_records),
                    cursor_token=last_completed_cursor,
                    now=ref_now,
                )
                try:
                    await self.queue_service.publish_and_complete(
                        session,
                        claimed,
                        incomplete_batch,
                        budget_units_spent=budget_spent,
                        now=ref_now,
                    )
                except ValueError as incomplete_err:
                    status = await self.queue_service.fail_job(
                        session,
                        claimed,
                        status_code=503,
                        error_message=str(incomplete_err),
                        now=ref_now,
                    )
                    return IngestionRunOutcome(
                        job_id=str(claimed.job_id),
                        status=status,
                        mode=mode,
                        window_start=window_start,
                        window_end=window_end,
                        pages_received=pages_received,
                        expected_pages=expected_pages,
                        records_ingested=0,
                        duplicates_skipped=0,
                        budget_units_spent=budget_spent,
                        checkpoint_advanced=False,
                        last_cursor=last_completed_cursor,
                        error_code="INCOMPLETE_BATCH",
                        error_message=str(incomplete_err),
                    )

        except Exception as exc:
            code = _status_code_from_exc(exc)
            # If any partial pages were received before interruption, stage them as unpublishable
            # and do NOT advance checkpoint or persist partial usage rows.
            if pages_received > 0:
                await self.queue_service.stage_batch(
                    session,
                    claimed,
                    expected_pages=max(expected_pages, pages_received + 1),
                    received_pages=pages_received,
                    record_count=len(collected_records),
                    checksum=self._compute_checksum(collected_records),
                    cursor_token=last_completed_cursor,
                    now=ref_now,
                )
            status = await self.queue_service.fail_job(
                session,
                claimed,
                status_code=code,
                error_message=str(exc),
                now=ref_now,
            )
            return IngestionRunOutcome(
                job_id=str(claimed.job_id),
                status=status,
                mode=mode,
                window_start=window_start,
                window_end=window_end,
                pages_received=pages_received,
                expected_pages=max(expected_pages, pages_received + 1) if pages_received > 0 else 0,
                records_ingested=0,
                duplicates_skipped=0,
                budget_units_spent=budget_spent,
                checkpoint_advanced=False,
                last_cursor=last_completed_cursor,
                error_code=classify_ingestion_error(code, str(exc)).value,
                error_message=str(exc)[:500],
            )

        # Deduplicate & price deterministically, then persist + stage + publish atomically.
        deduped_records, dup_in_batch = self._deduplicate_and_price(
            collected_records,
            price_catalog=price_catalog,
        )
        checksum = self._compute_checksum(deduped_records)
        batch = await self.queue_service.stage_batch(
            session,
            claimed,
            expected_pages=expected_pages,
            received_pages=pages_received,
            record_count=len(deduped_records),
            checksum=checksum,
            cursor_token=None,
            now=ref_now,
        )

        inserted_count, db_dups = await self._persist_usage_records(
            session,
            tenant_id=claimed.tenant_id,
            connection_id=claimed.connection_id,
            workspace_id=claimed.workspace_id,
            records=deduped_records,
            now=ref_now,
        )

        final_status = await self.queue_service.publish_and_complete(
            session,
            claimed,
            batch,
            budget_units_spent=budget_spent,
            now=ref_now,
        )

        await self._advance_checkpoint(
            session,
            tenant_id=claimed.tenant_id,
            connection_id=claimed.connection_id,
            workspace_id=claimed.workspace_id,
            stream=stream,
            mode=mode,
            window_start=window_start,
            window_end=window_end,
            records_count=inserted_count,
            batch_id=str(batch.id),
            now=ref_now,
        )

        return IngestionRunOutcome(
            job_id=str(claimed.job_id),
            status=final_status,
            mode=mode,
            window_start=window_start,
            window_end=window_end,
            pages_received=pages_received,
            expected_pages=expected_pages,
            records_ingested=inserted_count,
            duplicates_skipped=dup_in_batch + db_dups,
            budget_units_spent=budget_spent,
            checkpoint_advanced=True,
            last_cursor=None,
        )

    def _deduplicate_and_price(
        self,
        records: Sequence[BillingUsageRecord],
        *,
        price_catalog: dict[tuple[str, str, str], BillingPriceRecord] | None = None,
    ) -> tuple[list[BillingUsageRecord], int]:
        seen: set[str] = set()
        unique: list[BillingUsageRecord] = []
        dups = 0
        catalog = price_catalog or {}

        for rec in records:
            key = charge_identity_key(rec)
            if key in seen:
                dups += 1
                continue
            seen.add(key)

            price_rec = catalog.get(
                (rec.cloud.lower(), rec.sku_name.upper(), rec.usage_unit.upper())
            )
            priced = resolve_effective_sku_price(
                usage_quantity=rec.usage_quantity,
                sku_name=rec.sku_name,
                price_record=price_rec,
                existing_effective_cost=rec.effective_cost,
            )
            updated = rec.model_copy(
                update={
                    "effective_cost": priced.effective_cost,
                    "pricing_matched": priced.pricing_matched,
                    "record_type": (rec.record_type or "ORIGINAL").upper(),
                }
            )
            unique.append(updated)

        return unique, dups

    def _compute_checksum(self, records: Sequence[BillingUsageRecord]) -> str:
        keys = sorted(charge_identity_key(r) for r in records)
        payload = "\n".join(keys).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    async def _persist_usage_records(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        connection_id: str,
        workspace_id: str,
        records: Sequence[BillingUsageRecord],
        now: datetime,
    ) -> tuple[int, int]:
        """Idempotently persist signed ORIGINAL/RETRACTION/RESTATEMENT records."""
        if not records:
            return 0, 0

        bind = session.get_bind()
        dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
        rows_payload: list[dict[str, Any]] = []

        for rec in records:
            start_dt = parse_timestamp(rec.usage_start_time) or now
            end_dt = parse_timestamp(rec.usage_end_time) or start_dt
            record_type = (rec.record_type or "ORIGINAL").upper()
            meta = {
                "billing_origin_product": rec.billing_origin_product,
                "custom_tags": rec.custom_tags,
                "effective_cost": str(rec.effective_cost)
                if rec.effective_cost is not None
                else None,
                "pricing_matched": rec.pricing_matched,
                "currency": rec.currency,
                "charge_identity_key": charge_identity_key(rec),
            }
            rows_payload.append(
                {
                    "tenant_id": tenant_id,
                    "connection_id": connection_id,
                    "account_id": rec.account_id or "",
                    "workspace_id": workspace_id,
                    "usage_record_id": rec.record_id,
                    "sku_name": rec.sku_name,
                    "usage_unit": rec.usage_unit,
                    "usage_quantity": rec.usage_quantity,
                    "usage_start_time": start_dt,
                    "usage_end_time": end_dt,
                    "cloud_provider": rec.cloud.lower(),
                    "billing_origin": rec.billing_origin_product,
                    "job_id": str(rec.usage_metadata.get("job_id"))
                    if rec.usage_metadata.get("job_id") is not None
                    else None,
                    "run_id": str(rec.usage_metadata.get("run_id"))
                    if rec.usage_metadata.get("run_id") is not None
                    else None,
                    "cluster_id": str(rec.usage_metadata.get("cluster_id"))
                    if rec.usage_metadata.get("cluster_id") is not None
                    else None,
                    "warehouse_id": str(rec.usage_metadata.get("warehouse_id"))
                    if rec.usage_metadata.get("warehouse_id") is not None
                    else None,
                    "record_type": record_type,
                    "correction_of_record_id": rec.record_id
                    if record_type in ("RETRACTION", "RESTATEMENT")
                    else None,
                    "metadata_json": meta,
                    "ingested_at": now,
                }
            )

        if dialect_name == "postgresql":
            stmt = (
                pg_insert(DatabricksDbuUsageRecordModel)
                .values(rows_payload)
                .on_conflict_do_nothing(constraint="uq_dbx_dbu_usage_scope")
                .returning(DatabricksDbuUsageRecordModel.id)
            )
            inserted_ids = (await session.execute(stmt)).scalars().all()
            inserted_count = len(inserted_ids)
            return inserted_count, len(rows_payload) - inserted_count

        # Fallback for non-PostgreSQL unit test dialects
        inserted_count = 0
        for row in rows_payload:
            exists_stmt = select(DatabricksDbuUsageRecordModel.id).where(
                DatabricksDbuUsageRecordModel.tenant_id == row["tenant_id"],
                DatabricksDbuUsageRecordModel.connection_id == row["connection_id"],
                DatabricksDbuUsageRecordModel.workspace_id == row["workspace_id"],
                DatabricksDbuUsageRecordModel.usage_record_id == row["usage_record_id"],
                DatabricksDbuUsageRecordModel.record_type == row["record_type"],
            )
            if (await session.execute(exists_stmt)).scalar_one_or_none() is None:
                session.add(DatabricksDbuUsageRecordModel(**row))
                inserted_count += 1
        await session.flush()
        return inserted_count, len(rows_payload) - inserted_count

    async def _advance_checkpoint(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        connection_id: str,
        workspace_id: str,
        stream: StreamType,
        mode: str,
        window_start: datetime,
        window_end: datetime,
        records_count: int,
        batch_id: str,
        now: datetime,
    ) -> DatabricksIngestionCheckpointModel:
        """Advance persisted checkpoint ONLY after atomic batch publish succeeds."""
        domain = _checkpoint_domain(stream)
        existing = await self.get_checkpoint(
            session,
            tenant_id=tenant_id,
            connection_id=connection_id,
            workspace_id=workspace_id,
            stream=stream,
        )
        notes_payload = json.dumps(
            {
                "mode": mode,
                "watermark_end": window_end.astimezone(UTC).isoformat(),
                "last_batch_id": batch_id,
                "resume_cursor": None,
            }
        )
        obs_window = (
            f"{window_start.astimezone(UTC).isoformat()}..{window_end.astimezone(UTC).isoformat()}"
        )

        if existing is not None:
            existing.status = "PUBLISHED"
            existing.records_count = records_count
            existing.observation_window = obs_window
            existing.notes = notes_payload
            existing.last_refreshed_at = now
            await session.flush()
            return existing

        cp = DatabricksIngestionCheckpointModel(
            tenant_id=tenant_id,
            connection_id=connection_id,
            workspace_id=workspace_id,
            domain=domain,
            status="PUBLISHED",
            records_count=records_count,
            observation_window=obs_window,
            notes=notes_payload,
            last_refreshed_at=now,
        )
        session.add(cp)
        await session.flush()
        return cp

    async def discover_system_table_capabilities(
        self,
        *,
        tenant_id: str,
        connection_id: str,
        workspace_id: str,
        table_probes: Mapping[str, Callable[[], Awaitable[None]]] | None = None,
        now: datetime | None = None,
    ) -> SystemTableDiscoveryResult:
        """Probe all 13 registered Databricks system tables independently.

        A 403/permission error on ``system.billing.attributed_cost`` marks only that
        table ``PERMISSION_BLOCKED``, and a 404/not-found on
        ``system.billing_by_principal.attributed_cost`` marks only that table
        ``UNAVAILABLE``. Authorized streams remain ``AVAILABLE``.
        """
        ref_now = now or datetime.now(UTC)
        probes = table_probes or {}
        results: dict[str, TableCapabilityProbe] = {}

        for table_name, meta in DATABRICKS_TABLE_REGISTRY.items():
            mandatory = bool(meta["mandatory"])
            probe_fn = probes.get(table_name)
            if probe_fn is None:
                default_status: TableCapabilityStatus = meta["default_status"]
                results[table_name] = TableCapabilityProbe(
                    table_name=table_name,
                    mandatory=mandatory,
                    domain=str(meta["domain"]),
                    status=default_status,
                    reason=(
                        "Optional attribution table not granted"
                        if default_status == TableCapabilityStatus.PERMISSION_BLOCKED
                        else (
                            "Optional table unavailable in workspace"
                            if default_status == TableCapabilityStatus.UNAVAILABLE
                            else None
                        )
                    ),
                    probed_at=ref_now,
                )
                continue

            try:
                await probe_fn()
                results[table_name] = TableCapabilityProbe(
                    table_name=table_name,
                    mandatory=mandatory,
                    domain=str(meta["domain"]),
                    status=TableCapabilityStatus.AVAILABLE,
                    probed_at=ref_now,
                )
            except Exception as exc:  # noqa: BLE001 - isolate every table probe
                code = _status_code_from_exc(exc)
                msg = str(exc)
                lower_msg = msg.lower()
                if code == 403 or "permission" in lower_msg or "unauthorized" in lower_msg:
                    status = TableCapabilityStatus.PERMISSION_BLOCKED
                elif (
                    code == 404
                    or "not found" in lower_msg
                    or "table_or_view_not_found" in lower_msg
                    or "unavailable" in lower_msg
                ):
                    status = TableCapabilityStatus.UNAVAILABLE
                else:
                    status = TableCapabilityStatus.TRANSIENT_ERROR

                logger.warning(
                    "system_table_capability_probe_failed",
                    tenant_id=tenant_id,
                    connection_id=connection_id,
                    workspace_id=workspace_id,
                    table_name=table_name,
                    status=status.value,
                    status_code=code,
                )
                results[table_name] = TableCapabilityProbe(
                    table_name=table_name,
                    mandatory=mandatory,
                    domain=str(meta["domain"]),
                    status=status,
                    reason=msg[:300],
                    probed_at=ref_now,
                )

        return SystemTableDiscoveryResult(
            tenant_id=tenant_id,
            connection_id=connection_id,
            workspace_id=workspace_id,
            tables=results,
        )

    def ingest_historical_ai_tokens(
        self,
        *,
        endpoint_usage_rows: Sequence[dict[str, Any]],
        served_entities_rows: Sequence[dict[str, Any]],
        window_start: datetime | None = None,
        window_end: datetime | None = None,
        ai_dbu_rows: Sequence[BillingUsageRecord] = (),
        now: datetime | None = None,
    ) -> HistoricalAiTokenResult:
        """Ingest historical AI token usage with interval-safe served_entities join."""
        return ingest_historical_ai_tokens(
            endpoint_usage_rows=endpoint_usage_rows,
            served_entities_rows=served_entities_rows,
            window_start=window_start,
            window_end=window_end,
            ai_dbu_rows=ai_dbu_rows,
            now=now,
        )

    def summarize_query_history(
        self,
        query_rows: Sequence[dict[str, Any]],
    ) -> QueryHistorySummary:
        """Aggregate SQL query intelligence without retaining raw SQL text or parameters."""
        return summarize_query_history(query_rows)

    def generate_serverless_optimization_hooks(
        self,
        usage_rows: Sequence[BillingUsageRecord],
        *,
        node_timeline_rows: Sequence[dict[str, Any]] = (),
        warehouse_events_rows: Sequence[dict[str, Any]] = (),
        query_summary: QueryHistorySummary | dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Generate serverless/Genie/AI/Warehouse optimization hooks without CPU/memory fabrication."""
        return generate_serverless_optimization_hooks(
            usage_rows,
            node_timeline_rows=node_timeline_rows,
            warehouse_events_rows=warehouse_events_rows,
            query_summary=query_summary,
        )


# ---------------------------------------------------------------------------
# Phase 05.8a: System Table Registry, Historical AI Tokens, SQL Intelligence,
# and Serverless Optimization Hooks
# ---------------------------------------------------------------------------


class TableCapabilityStatus(StrEnum):
    """Independent per-table capability state for Databricks system tables."""

    AVAILABLE = "AVAILABLE"
    PERMISSION_BLOCKED = "PERMISSION_BLOCKED"
    UNAVAILABLE = "UNAVAILABLE"
    TRANSIENT_ERROR = "TRANSIENT_ERROR"


MANDATORY_DATABRICKS_TABLES: tuple[str, ...] = (
    "system.billing.usage",
    "system.billing.list_prices",
    "system.serving.endpoint_usage",
    "system.serving.served_entities",
    "system.ai_gateway.usage",
    "system.ai_gateway.external_model_spend",
    "system.compute.node_timeline",
    "system.compute.warehouse_events",
    "system.lakeflow.job_run_timeline",
    "system.lakeflow.job_task_run_timeline",
    "system.query.history",
)

OPTIONAL_DATABRICKS_TABLES: dict[str, TableCapabilityStatus] = {
    "system.billing.attributed_cost": TableCapabilityStatus.PERMISSION_BLOCKED,
    "system.billing_by_principal.attributed_cost": TableCapabilityStatus.UNAVAILABLE,
}

DATABRICKS_TABLE_REGISTRY: dict[str, dict[str, Any]] = {
    "system.billing.usage": {
        "mandatory": True,
        "domain": "billing",
        "default_status": TableCapabilityStatus.AVAILABLE,
    },
    "system.billing.list_prices": {
        "mandatory": True,
        "domain": "billing",
        "default_status": TableCapabilityStatus.AVAILABLE,
    },
    "system.serving.endpoint_usage": {
        "mandatory": True,
        "domain": "serving",
        "default_status": TableCapabilityStatus.AVAILABLE,
    },
    "system.serving.served_entities": {
        "mandatory": True,
        "domain": "serving",
        "default_status": TableCapabilityStatus.AVAILABLE,
    },
    "system.ai_gateway.usage": {
        "mandatory": True,
        "domain": "ai_gateway",
        "default_status": TableCapabilityStatus.AVAILABLE,
    },
    "system.ai_gateway.external_model_spend": {
        "mandatory": True,
        "domain": "ai_gateway",
        "default_status": TableCapabilityStatus.AVAILABLE,
    },
    "system.compute.node_timeline": {
        "mandatory": True,
        "domain": "compute",
        "default_status": TableCapabilityStatus.AVAILABLE,
    },
    "system.compute.warehouse_events": {
        "mandatory": True,
        "domain": "compute",
        "default_status": TableCapabilityStatus.AVAILABLE,
    },
    "system.lakeflow.job_run_timeline": {
        "mandatory": True,
        "domain": "lakeflow",
        "default_status": TableCapabilityStatus.AVAILABLE,
    },
    "system.lakeflow.job_task_run_timeline": {
        "mandatory": True,
        "domain": "lakeflow",
        "default_status": TableCapabilityStatus.AVAILABLE,
    },
    "system.query.history": {
        "mandatory": True,
        "domain": "query",
        "default_status": TableCapabilityStatus.AVAILABLE,
    },
    "system.billing.attributed_cost": {
        "mandatory": False,
        "domain": "billing",
        "default_status": TableCapabilityStatus.PERMISSION_BLOCKED,
    },
    "system.billing_by_principal.attributed_cost": {
        "mandatory": False,
        "domain": "billing",
        "default_status": TableCapabilityStatus.UNAVAILABLE,
    },
}


@dataclass(frozen=True)
class TableCapabilityProbe:
    """Result of probing a single Databricks system table."""

    table_name: str
    mandatory: bool
    domain: str
    status: TableCapabilityStatus
    reason: str | None = None
    probed_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True)
class SystemTableDiscoveryResult:
    """Independent capability discovery result across all registered Databricks system tables."""

    tenant_id: str
    connection_id: str
    workspace_id: str
    tables: dict[str, TableCapabilityProbe]

    def is_table_available(self, table_name: str) -> bool:
        probe = self.tables.get(table_name)
        return probe is not None and probe.status == TableCapabilityStatus.AVAILABLE

    def available_tables(self) -> list[str]:
        return [
            name
            for name, probe in self.tables.items()
            if probe.status == TableCapabilityStatus.AVAILABLE
        ]

    def blocked_tables(self) -> list[str]:
        return [
            name
            for name, probe in self.tables.items()
            if probe.status == TableCapabilityStatus.PERMISSION_BLOCKED
        ]

    def unavailable_tables(self) -> list[str]:
        return [
            name
            for name, probe in self.tables.items()
            if probe.status == TableCapabilityStatus.UNAVAILABLE
        ]


@dataclass(frozen=True)
class HistoricalAiTokenResult:
    """Joined historical AI token telemetry with empty-window & cost-isolation metadata."""

    records: list[dict[str, Any]]
    total_historical_records: int
    recent_window_records: int
    total_input_tokens: int
    total_output_tokens: int
    total_tokens: int
    latest_activity_at: str | None
    is_recent_window_empty: bool
    view_last_active_period: dict[str, Any]
    serving_dbu_cost: Decimal | None
    unrelated_ai_dbu_cost: Decimal | None
    cost_per_1m_tokens: Decimal | None


def _coerce_utc_dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str) and value.strip():
        return parse_timestamp(value.strip())
    return None


def _match_served_entity(
    usage_row: dict[str, Any],
    indexed_entities: dict[tuple[str, str, str], list[dict[str, Any]]],
) -> dict[str, Any] | None:
    key = (
        str(usage_row.get("account_id") or ""),
        str(usage_row.get("workspace_id") or ""),
        str(usage_row.get("served_entity_id") or ""),
    )
    candidates = indexed_entities.get(key)
    if not candidates:
        return None

    req_dt = _coerce_utc_dt(
        usage_row.get("request_time")
        or usage_row.get("timestamp")
        or usage_row.get("usage_start_time")
    )
    if req_dt is None:
        return candidates[-1]

    best: dict[str, Any] | None = None
    best_from: datetime | None = None
    for ent in candidates:
        valid_from = _coerce_utc_dt(
            ent.get("change_time") or ent.get("valid_from") or ent.get("start_time")
        )
        valid_to = _coerce_utc_dt(
            ent.get("valid_to") or ent.get("end_time") or ent.get("delete_time")
        )
        if valid_from is not None and req_dt < valid_from:
            continue
        if valid_to is not None and req_dt >= valid_to:
            continue
        if best is None or (
            valid_from is not None and (best_from is None or valid_from > best_from)
        ):
            best = ent
            best_from = valid_from
    return best


def ingest_historical_ai_tokens(
    *,
    endpoint_usage_rows: Sequence[dict[str, Any]],
    served_entities_rows: Sequence[dict[str, Any]],
    window_start: datetime | None = None,
    window_end: datetime | None = None,
    ai_dbu_rows: Sequence[BillingUsageRecord] = (),
    now: datetime | None = None,
) -> HistoricalAiTokenResult:
    """Join ``endpoint_usage`` with ``served_entities`` without duplicate amplification.

    - Joins on ``(account_id, workspace_id, served_entity_id)`` and validity interval,
      selecting at most one ``served_entities`` version per usage event.
    - Tracks ``latest_activity_at`` and ``view_last_active_period`` metadata when the
      recent 30-day window is empty.
    - Never divides unrelated AI DBU spend (e.g. Genie or AI Functions) by historical
      Model Serving token counts.
    """
    ref_now = now or datetime.now(UTC)
    w_end = window_end or ref_now
    w_start = window_start or (w_end - timedelta(days=30))

    indexed_entities: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for ent in served_entities_rows:
        key = (
            str(ent.get("account_id") or ""),
            str(ent.get("workspace_id") or ""),
            str(ent.get("served_entity_id") or ""),
        )
        indexed_entities.setdefault(key, []).append(ent)

    seen_req_ids: set[str] = set()
    joined: list[dict[str, Any]] = []
    recent_count = 0
    total_in = 0
    total_out = 0
    activity_times: list[datetime] = []

    for row in endpoint_usage_rows:
        req_id = str(row.get("databricks_request_id") or row.get("request_id") or "")
        if req_id:
            if req_id in seen_req_ids:
                continue
            seen_req_ids.add(req_id)

        req_dt = _coerce_utc_dt(
            row.get("request_time") or row.get("timestamp") or row.get("usage_start_time")
        )
        if req_dt is not None:
            activity_times.append(req_dt)
            if w_start <= req_dt <= w_end:
                recent_count += 1

        matched_entity = _match_served_entity(row, indexed_entities)
        in_tok = int(row.get("input_token_count") or row.get("input_tokens") or 0)
        out_tok = int(row.get("output_token_count") or row.get("output_tokens") or 0)
        total_in += in_tok
        total_out += out_tok

        joined.append(
            {
                "account_id": str(row.get("account_id") or ""),
                "workspace_id": str(row.get("workspace_id") or ""),
                "served_entity_id": str(row.get("served_entity_id") or ""),
                "request_id": req_id or None,
                "request_time": req_dt.isoformat() if req_dt is not None else None,
                "endpoint_name": (
                    matched_entity.get("endpoint_name")
                    if matched_entity is not None
                    else row.get("endpoint_name")
                ),
                "entity_name": (
                    matched_entity.get("entity_name")
                    if matched_entity is not None
                    else row.get("entity_name")
                ),
                "entity_version": (
                    matched_entity.get("entity_version") if matched_entity is not None else None
                ),
                "foundation_model": (
                    matched_entity.get("foundation_model") if matched_entity is not None else None
                ),
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "total_tokens": in_tok + out_tok,
            }
        )

    latest_dt = max(activity_times) if activity_times else None
    is_recent_empty = recent_count == 0 and len(joined) > 0
    if is_recent_empty and latest_dt is not None:
        last_period_start = latest_dt - timedelta(days=30)
        view_last_active_period: dict[str, Any] = {
            "available": True,
            "label": "View Last Active Period",
            "latest_activity_at": latest_dt.isoformat(),
            "recommended_window_start": last_period_start.isoformat(),
            "recommended_window_end": latest_dt.isoformat(),
        }
    else:
        view_last_active_period = {
            "available": False,
            "label": "View Last Active Period",
            "latest_activity_at": latest_dt.isoformat() if latest_dt is not None else None,
        }

    # Strictly isolate Model Serving DBU spend from unrelated AI DBU spend (Genie / AI Functions).
    serving_cost_acc = Decimal("0")
    has_serving_cost = False
    unrelated_cost_acc = Decimal("0")
    has_unrelated_cost = False

    for dbu in ai_dbu_rows:
        if dbu.effective_cost is None:
            continue
        sku_upper = (dbu.sku_name or "").upper()
        origin_upper = (dbu.billing_origin_product or "").upper()
        is_unrelated = (
            "GENIE" in sku_upper
            or "GENIE" in origin_upper
            or "AI_FUNCTIONS" in sku_upper
            or "AI_FUNCTIONS" in origin_upper
            or "AI_FUNCTION" in sku_upper
        )
        if is_unrelated:
            has_unrelated_cost = True
            unrelated_cost_acc += dbu.effective_cost
        elif "SERVING" in sku_upper or "SERVING" in origin_upper or "MODEL_SERVING" in origin_upper:
            has_serving_cost = True
            serving_cost_acc += dbu.effective_cost

    total_tokens = total_in + total_out
    serving_dbu_cost = serving_cost_acc if has_serving_cost else None
    unrelated_ai_dbu_cost = unrelated_cost_acc if has_unrelated_cost else None
    cost_per_1m_tokens: Decimal | None = None
    if serving_dbu_cost is not None and total_tokens > 0:
        cost_per_1m_tokens = (serving_dbu_cost * Decimal("1000000")) / Decimal(total_tokens)

    return HistoricalAiTokenResult(
        records=joined,
        total_historical_records=len(joined),
        recent_window_records=recent_count,
        total_input_tokens=total_in,
        total_output_tokens=total_out,
        total_tokens=total_tokens,
        latest_activity_at=latest_dt.isoformat() if latest_dt is not None else None,
        is_recent_window_empty=is_recent_empty,
        view_last_active_period=view_last_active_period,
        serving_dbu_cost=serving_dbu_cost,
        unrelated_ai_dbu_cost=unrelated_ai_dbu_cost,
        cost_per_1m_tokens=cost_per_1m_tokens,
    )


@dataclass(frozen=True)
class QueryHistorySummary:
    """Aggregated SQL query intelligence without raw SQL text or query parameters."""

    total_queries: int
    succeeded_count: int
    failed_count: int
    canceled_count: int
    success_rate: float
    failure_rate: float
    cancellation_rate: float
    duration_p50_ms: float | None
    duration_p95_ms: float | None
    duration_p99_ms: float | None
    total_waiting_at_capacity_ms: float
    avg_waiting_at_capacity_ms: float | None
    queries_with_compute_wait: int
    total_spilled_bytes: int
    queries_with_spill: int
    cache_hit_ratio: float | None
    repeated_failures: list[dict[str, Any]]
    raw_sql_stored: bool = False


def _percentile(sorted_values: list[float], pct: float) -> float | None:
    if not sorted_values:
        return None
    if len(sorted_values) == 1:
        return round(sorted_values[0], 2)
    rank = (pct / 100.0) * (len(sorted_values) - 1)
    low = int(rank)
    high = min(low + 1, len(sorted_values) - 1)
    frac = rank - low
    val = sorted_values[low] + frac * (sorted_values[high] - sorted_values[low])
    return round(val, 2)


def summarize_query_history(query_rows: Sequence[dict[str, Any]]) -> QueryHistorySummary:
    """Aggregate ``system.query.history`` metrics without storing raw SQL text or parameters."""
    if not query_rows:
        return QueryHistorySummary(
            total_queries=0,
            succeeded_count=0,
            failed_count=0,
            canceled_count=0,
            success_rate=0.0,
            failure_rate=0.0,
            cancellation_rate=0.0,
            duration_p50_ms=None,
            duration_p95_ms=None,
            duration_p99_ms=None,
            total_waiting_at_capacity_ms=0.0,
            avg_waiting_at_capacity_ms=None,
            queries_with_compute_wait=0,
            total_spilled_bytes=0,
            queries_with_spill=0,
            cache_hit_ratio=None,
            repeated_failures=[],
            raw_sql_stored=False,
        )

    succeeded = 0
    failed = 0
    canceled = 0
    durations_ms: list[float] = []
    wait_ms_values: list[float] = []
    queries_with_wait = 0
    total_spilled = 0
    queries_with_spill = 0
    read_cache_bytes = 0
    read_remote_bytes = 0
    result_cache_hits = 0
    failure_groups: dict[tuple[str, str, str], int] = {}

    for row in query_rows:
        status = str(row.get("execution_status") or row.get("status") or "").upper()
        if status in ("FINISHED", "SUCCEEDED", "SUCCESS"):
            succeeded += 1
        elif status in ("FAILED", "ERROR"):
            failed += 1
            wh = str(row.get("warehouse_id") or "unknown")
            stype = str(row.get("statement_type") or "UNKNOWN").upper()
            err_sig = str(row.get("error_code") or row.get("error_message") or "UNKNOWN_ERROR")[
                :120
            ]
            # Strip any accidental SQL fragments; only keep compact error classification.
            failure_groups[(wh, stype, err_sig)] = failure_groups.get((wh, stype, err_sig), 0) + 1
        elif status in ("CANCELED", "CANCELLED"):
            canceled += 1

        dur = row.get("total_duration_ms")
        if dur is None:
            dur = row.get("execution_duration_ms")
        if dur is not None:
            durations_ms.append(float(dur))

        wait = row.get("waiting_at_capacity_duration_ms")
        if wait is None:
            wait = row.get("waiting_for_compute_duration_ms")
        if wait is not None:
            wait_f = float(wait)
            wait_ms_values.append(wait_f)
            if wait_f > 0:
                queries_with_wait += 1

        spill = int(row.get("spilled_local_bytes") or 0)
        if spill > 0:
            total_spilled += spill
            queries_with_spill += 1

        read_cache_bytes += int(row.get("read_cache_bytes") or 0)
        read_remote_bytes += int(row.get("read_remote_bytes") or 0)
        if row.get("from_result_cache"):
            result_cache_hits += 1

    total = len(query_rows)
    durations_sorted = sorted(durations_ms)
    total_wait = round(sum(wait_ms_values), 2)
    avg_wait = round(total_wait / len(wait_ms_values), 2) if wait_ms_values else None

    total_read = read_cache_bytes + read_remote_bytes
    if total_read > 0:
        cache_ratio: float | None = round(read_cache_bytes / total_read, 4)
    elif total > 0 and any("from_result_cache" in r for r in query_rows):
        cache_ratio = round(result_cache_hits / total, 4)
    else:
        cache_ratio = None

    repeated = [
        {
            "warehouse_id": wh,
            "statement_type": stype,
            "error_signature": err_sig,
            "failure_count": cnt,
        }
        for (wh, stype, err_sig), cnt in sorted(
            failure_groups.items(), key=lambda item: item[1], reverse=True
        )
        if cnt >= 2
    ]

    return QueryHistorySummary(
        total_queries=total,
        succeeded_count=succeeded,
        failed_count=failed,
        canceled_count=canceled,
        success_rate=round(succeeded / total, 4),
        failure_rate=round(failed / total, 4),
        cancellation_rate=round(canceled / total, 4),
        duration_p50_ms=_percentile(durations_sorted, 50.0),
        duration_p95_ms=_percentile(durations_sorted, 95.0),
        duration_p99_ms=_percentile(durations_sorted, 99.0),
        total_waiting_at_capacity_ms=total_wait,
        avg_waiting_at_capacity_ms=avg_wait,
        queries_with_compute_wait=queries_with_wait,
        total_spilled_bytes=total_spilled,
        queries_with_spill=queries_with_spill,
        cache_hit_ratio=cache_ratio,
        repeated_failures=repeated,
        raw_sql_stored=False,
    )


def generate_serverless_optimization_hooks(
    usage_rows: Sequence[BillingUsageRecord],
    *,
    node_timeline_rows: Sequence[dict[str, Any]] = (),
    warehouse_events_rows: Sequence[dict[str, Any]] = (),
    query_summary: QueryHistorySummary | dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Generate optimization hooks for Serverless, Genie, AI Functions, and SQL Warehouses.

    Invariant: NEVER generate CPU/memory rightsizing recommendations when classic
    ``system.compute.node_timeline`` utilization samples are absent, and NEVER
    fabricate CPU/memory rightsizing for serverless workloads.
    """
    hooks: list[dict[str, Any]] = []
    has_node_timeline = len(node_timeline_rows) > 0

    has_genie = False
    has_ai_functions = False
    has_serverless_sql = False
    has_serverless_compute = False
    has_classic_compute = False

    for rec in usage_rows:
        sku = (rec.sku_name or "").upper()
        origin = (rec.billing_origin_product or "").upper()
        if "GENIE" in sku or "GENIE" in origin:
            has_genie = True
        elif "AI_FUNCTION" in sku or "AI_FUNCTION" in origin:
            has_ai_functions = True
        elif "SQL" in sku and "SERVERLESS" in sku:
            has_serverless_sql = True
        elif "SERVERLESS" in sku or "SERVERLESS" in origin:
            has_serverless_compute = True
        else:
            has_classic_compute = True

    if has_serverless_sql or warehouse_events_rows:
        q_spill = (
            query_summary.queries_with_spill
            if isinstance(query_summary, QueryHistorySummary)
            else int((query_summary or {}).get("queries_with_spill") or 0)
        )
        q_wait = (
            query_summary.queries_with_compute_wait
            if isinstance(query_summary, QueryHistorySummary)
            else int((query_summary or {}).get("queries_with_compute_wait") or 0)
        )
        hooks.append(
            {
                "hook_id": "sql_warehouse_auto_stop_and_scaling",
                "workload_category": "SERVERLESS_SQL_WAREHOUSE",
                "recommendation_type": "WAREHOUSE_AUTO_STOP_AND_SCALING",
                "cpu_memory_rightsizing": False,
                "requires_node_timeline": False,
                "telemetry_basis": ["system.compute.warehouse_events", "system.query.history"],
                "signals": {
                    "warehouse_event_count": len(warehouse_events_rows),
                    "queries_with_spill": q_spill,
                    "queries_with_compute_wait": q_wait,
                },
                "summary": (
                    "Tune SQL warehouse auto-stop timeout, scaling bounds, and spill/queue "
                    "remediation without fabricating node CPU/memory utilization."
                ),
            }
        )

    if has_genie:
        hooks.append(
            {
                "hook_id": "genie_space_usage_governance",
                "workload_category": "GENIE",
                "recommendation_type": "GENIE_USAGE_GOVERNANCE",
                "cpu_memory_rightsizing": False,
                "requires_node_timeline": False,
                "telemetry_basis": ["system.billing.usage", "system.query.history"],
                "summary": (
                    "Monitor Genie confirmed-free vs paid SQL warehouse consumption and curated "
                    "instruction quality; CPU/memory rightsizing is not applicable."
                ),
            }
        )

    if has_ai_functions:
        hooks.append(
            {
                "hook_id": "ai_functions_batching_and_model_tiering",
                "workload_category": "AI_FUNCTIONS",
                "recommendation_type": "AI_FUNCTIONS_PROMPT_BATCHING",
                "cpu_memory_rightsizing": False,
                "requires_node_timeline": False,
                "telemetry_basis": ["system.billing.usage", "system.ai_gateway.usage"],
                "summary": (
                    "Evaluate batching, response caching, and model tiering for AI Functions; "
                    "CPU/memory rightsizing is not applicable."
                ),
            }
        )

    if has_serverless_compute:
        hooks.append(
            {
                "hook_id": "serverless_idle_and_burst_governance",
                "workload_category": "SERVERLESS_COMPUTE",
                "recommendation_type": "SERVERLESS_BURST_GOVERNANCE",
                "cpu_memory_rightsizing": False,
                "requires_node_timeline": False,
                "telemetry_basis": ["system.billing.usage", "system.lakeflow.job_run_timeline"],
                "summary": (
                    "Review serverless DBU burst patterns and idle timeouts; node CPU/memory "
                    "rightsizing is omitted because serverless abstracts host instances."
                ),
            }
        )

    # Classic CPU/memory rightsizing is ONLY emitted when node_timeline samples are actually present.
    if has_classic_compute and has_node_timeline:
        hooks.append(
            {
                "hook_id": "classic_cluster_node_rightsizing",
                "workload_category": "CLASSIC_COMPUTE",
                "recommendation_type": "CLASSIC_CPU_MEMORY_RIGHTSIZING",
                "cpu_memory_rightsizing": True,
                "requires_node_timeline": True,
                "telemetry_basis": ["system.compute.node_timeline"],
                "summary": "Classic cluster utilization samples available for rightsizing.",
            }
        )

    return hooks
