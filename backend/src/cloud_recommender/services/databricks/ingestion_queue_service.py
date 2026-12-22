"""Persistent PostgreSQL leased job queue, batch staging, and source-aware scheduler (Phase 05.2-05.3).

Implements Architecture v4 invariants:
- F05: Lease generation fencing (requested_generation vs claimed_generation), atomic publish check
- F06: Staged batch manifest verification before atomic publish (no partial replacement)
- F08: Source-aware refresh intervals and watermark tracking
- F16: Per-connection budget guardrails and SQL approval enforcement
- F21: Request coalescing on login / refresh storms + permanent 403 circuit breaking
"""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.db.models import FinopsIngestionBatchModel, FinopsIngestionJobModel
from cloud_recommender.db.session import set_tenant_context


class StreamType(StrEnum):
    """Supported FinOps ingestion streams with distinct schedule semantics."""

    AI_METRICS = "ai_metrics"
    JOB_RUNS = "job_runs"
    INVENTORY = "inventory"
    DATABRICKS_USAGE = "databricks_usage"
    PRICING = "pricing"
    CLOUD_BILLING_EXPORT = "cloud_billing_export"


SOURCE_SCHEDULE_INTERVALS: dict[StreamType, int] = {
    StreamType.AI_METRICS: 300,
    StreamType.JOB_RUNS: 900,
    StreamType.INVENTORY: 3600,
    StreamType.DATABRICKS_USAGE: 3600,
    StreamType.PRICING: 86400,
    StreamType.CLOUD_BILLING_EXPORT: 43200,
}


class ErrorDisposition(StrEnum):
    """Classification of ingestion errors for retry vs circuit-breaking."""

    PERMANENT_FORBIDDEN = "PERMANENT_FORBIDDEN"  # 403: block until credential change/retest
    PERMANENT_AUTH = "PERMANENT_AUTH"  # 401: block until re-auth
    TRANSIENT_RETRYABLE = "TRANSIENT_RETRYABLE"  # 429/5xx/network


def classify_ingestion_error(status_code: int | None, error_message: str = "") -> ErrorDisposition:
    """Classify provider HTTP/SDK errors so permanent 403s are never blindly retried."""
    if status_code == 403 or "FORBIDDEN" in error_message.upper():
        return ErrorDisposition.PERMANENT_FORBIDDEN
    if status_code == 401 or "UNAUTHORIZED" in error_message.upper():
        return ErrorDisposition.PERMANENT_AUTH
    return ErrorDisposition.TRANSIENT_RETRYABLE


@dataclass(frozen=True)
class ClaimedJob:
    """Immutable lease handle returned to a worker."""

    job_id: uuid.UUID
    tenant_id: str
    connection_id: str
    workspace_id: str
    stream: str
    claimed_generation: int
    lease_owner: str
    lease_expires_at: datetime


class IngestionQueueService:
    """PostgreSQL-backed leased job queue with generation fencing and batch staging."""

    def __init__(self, lease_seconds: int = 120) -> None:
        self.lease_seconds = lease_seconds

    async def enqueue_or_coalesce(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        connection_id: str,
        workspace_id: str,
        stream: StreamType,
        budget_limit_units: int = 100,
        sql_approved: bool = True,
        now: datetime | None = None,
    ) -> FinopsIngestionJobModel:
        """Enqueue a refresh job or coalesce into an existing active job (F21)."""
        if stream == StreamType.DATABRICKS_USAGE and not sql_approved:
            raise PermissionError("SQL warehouse usage ingestion requires explicit human approval.")

        await set_tenant_context(session, tenant_id)
        ref_now = now or datetime.now(UTC)

        stmt = (
            select(FinopsIngestionJobModel)
            .where(
                FinopsIngestionJobModel.tenant_id == tenant_id,
                FinopsIngestionJobModel.connection_id == connection_id,
                FinopsIngestionJobModel.workspace_id == workspace_id,
                FinopsIngestionJobModel.stream == stream.value,
            )
            .with_for_update()
        )
        existing = (await session.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            if existing.status == "BLOCKED_PERMISSION":
                return existing
            existing.requested_generation += 1
            if existing.status in ("COMPLETED", "DEAD_LETTER"):
                existing.status = "QUEUED"
                existing.attempts = 0
                existing.next_run_at = ref_now
            existing.updated_at = ref_now
            await session.flush()
            return existing

        job = FinopsIngestionJobModel(
            tenant_id=tenant_id,
            connection_id=connection_id,
            workspace_id=workspace_id,
            stream=stream.value,
            status="QUEUED",
            requested_generation=1,
            claimed_generation=0,
            next_run_at=ref_now,
            budget_limit_units=budget_limit_units,
            budget_used_units=0,
            created_at=ref_now,
            updated_at=ref_now,
        )
        session.add(job)
        await session.flush()
        return job

    async def claim_next_job(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        worker_id: str,
        now: datetime | None = None,
    ) -> ClaimedJob | None:
        """Claim an eligible job using FOR UPDATE SKIP LOCKED and increment lease generation."""
        await set_tenant_context(session, tenant_id)
        ref_now = now or datetime.now(UTC)
        lease_exp = ref_now + timedelta(seconds=self.lease_seconds)

        stmt = (
            select(FinopsIngestionJobModel)
            .where(
                FinopsIngestionJobModel.tenant_id == tenant_id,
                FinopsIngestionJobModel.next_run_at <= ref_now,
                FinopsIngestionJobModel.attempts < FinopsIngestionJobModel.max_attempts,
                FinopsIngestionJobModel.budget_used_units
                < FinopsIngestionJobModel.budget_limit_units,
                or_(
                    FinopsIngestionJobModel.status == "QUEUED",
                    and_(
                        FinopsIngestionJobModel.status == "RUNNING",
                        FinopsIngestionJobModel.lease_expires_at < ref_now,
                    ),
                ),
            )
            .order_by(FinopsIngestionJobModel.next_run_at.asc())
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        job = (await session.execute(stmt)).scalar_one_or_none()
        if job is None:
            return None

        job.status = "RUNNING"
        job.claimed_generation += 1
        job.attempts += 1
        job.lease_owner = worker_id
        job.lease_expires_at = lease_exp
        job.updated_at = ref_now
        await session.flush()

        return ClaimedJob(
            job_id=job.id,
            tenant_id=job.tenant_id,
            connection_id=job.connection_id,
            workspace_id=job.workspace_id,
            stream=job.stream,
            claimed_generation=job.claimed_generation,
            lease_owner=worker_id,
            lease_expires_at=lease_exp,
        )

    async def renew_lease(
        self,
        session: AsyncSession,
        claimed: ClaimedJob,
        *,
        now: datetime | None = None,
    ) -> bool:
        """Renew lease only if generation and owner still match (fencing)."""
        await set_tenant_context(session, claimed.tenant_id)
        ref_now = now or datetime.now(UTC)
        stmt = (
            select(FinopsIngestionJobModel)
            .where(FinopsIngestionJobModel.id == claimed.job_id)
            .with_for_update()
        )
        job = (await session.execute(stmt)).scalar_one_or_none()
        if (
            job is None
            or job.status != "RUNNING"
            or job.claimed_generation != claimed.claimed_generation
            or job.lease_owner != claimed.lease_owner
        ):
            return False
        job.lease_expires_at = ref_now + timedelta(seconds=self.lease_seconds)
        job.updated_at = ref_now
        await session.flush()
        return True

    async def stage_batch(
        self,
        session: AsyncSession,
        claimed: ClaimedJob,
        *,
        expected_pages: int,
        received_pages: int,
        record_count: int,
        checksum: str,
        cursor_token: str | None = None,
        now: datetime | None = None,
    ) -> FinopsIngestionBatchModel:
        """Stage a paginated ingestion batch before atomic publish (F06)."""
        await set_tenant_context(session, claimed.tenant_id)
        ref_now = now or datetime.now(UTC)
        batch = FinopsIngestionBatchModel(
            tenant_id=claimed.tenant_id,
            job_id=claimed.job_id,
            connection_id=claimed.connection_id,
            workspace_id=claimed.workspace_id,
            stream=claimed.stream,
            cursor_token=cursor_token,
            expected_pages=expected_pages,
            received_pages=received_pages,
            record_count=record_count,
            checksum=checksum,
            status="STAGED",
            created_at=ref_now,
        )
        session.add(batch)
        await session.flush()
        return batch

    async def publish_and_complete(
        self,
        session: AsyncSession,
        claimed: ClaimedJob,
        batch: FinopsIngestionBatchModel,
        *,
        budget_units_spent: int = 1,
        now: datetime | None = None,
    ) -> str:
        """Atomically verify fencing + batch completeness, publish, and advance job state.

        Returns final job status (``COMPLETED`` or ``QUEUED`` if a newer request arrived).
        """
        await set_tenant_context(session, claimed.tenant_id)
        ref_now = now or datetime.now(UTC)

        if batch.received_pages < batch.expected_pages:
            raise ValueError(
                f"Incomplete batch manifest ({batch.received_pages}/{batch.expected_pages}); refusing atomic publish."
            )

        stmt = (
            select(FinopsIngestionJobModel)
            .where(FinopsIngestionJobModel.id == claimed.job_id)
            .with_for_update()
        )
        job = (await session.execute(stmt)).scalar_one_or_none()
        if (
            job is None
            or job.status != "RUNNING"
            or job.claimed_generation != claimed.claimed_generation
            or job.lease_owner != claimed.lease_owner
            or (job.lease_expires_at is not None and job.lease_expires_at < ref_now)
        ):
            raise PermissionError(
                "Fencing check failed: stale lease generation or expired ownership."
            )

        batch.status = "PUBLISHED"
        batch.published_at = ref_now
        job.budget_used_units += budget_units_spent
        job.lease_owner = None
        job.lease_expires_at = None
        job.last_error_code = None
        job.last_error_message = None
        job.updated_at = ref_now

        if job.requested_generation > job.claimed_generation:
            job.status = "QUEUED"
            job.next_run_at = ref_now
        else:
            job.status = "COMPLETED"
            interval = SOURCE_SCHEDULE_INTERVALS.get(StreamType(job.stream), 3600)
            job.next_run_at = ref_now + timedelta(seconds=interval)

        await session.flush()
        return job.status

    async def fail_job(
        self,
        session: AsyncSession,
        claimed: ClaimedJob,
        *,
        status_code: int | None,
        error_message: str,
        now: datetime | None = None,
    ) -> str:
        """Record failure with permanent-403 circuit breaker or bounded jittered retry."""
        await set_tenant_context(session, claimed.tenant_id)
        ref_now = now or datetime.now(UTC)
        stmt = (
            select(FinopsIngestionJobModel)
            .where(FinopsIngestionJobModel.id == claimed.job_id)
            .with_for_update()
        )
        job = (await session.execute(stmt)).scalar_one_or_none()
        if job is None or job.claimed_generation != claimed.claimed_generation:
            return "STALE_IGNORED"

        disposition = classify_ingestion_error(status_code, error_message)
        job.lease_owner = None
        job.lease_expires_at = None
        job.last_error_code = disposition.value
        job.last_error_message = error_message[:500]
        job.updated_at = ref_now

        if disposition in (ErrorDisposition.PERMANENT_FORBIDDEN, ErrorDisposition.PERMANENT_AUTH):
            job.status = "BLOCKED_PERMISSION"
        elif job.attempts >= job.max_attempts:
            job.status = "DEAD_LETTER"
        else:
            backoff = min(3600, (2**job.attempts) * 15 + random.randint(1, 10))
            job.status = "QUEUED"
            job.next_run_at = ref_now + timedelta(seconds=backoff)

        await session.flush()
        return job.status
