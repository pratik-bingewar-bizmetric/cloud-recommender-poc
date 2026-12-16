"""Background FinOps Worker & Persistent Scheduler Daemon (Phase 05.3).

Implements Architecture v4 invariants:
- Persistent PostgreSQL scheduling per ``StreamType`` via ``IngestionQueueService``.
- Leased job claiming (``claim_next_job``), heartbeat lease renewal (``renew_lease``),
  and strict generation fencing.
- Per-tenant concurrency limits to prevent noisy-neighbor exhaustion.
- Login-triggered stale refresh coalescing (F21).
- Pre-execution credential expiry check (blocks as ``BLOCKED_PERMISSION`` on 401/expired).
- Retention purge hook for aged published batches.
- Graceful shutdown with active-task draining and ``__main__`` CLI entrypoint.
"""

from __future__ import annotations

import asyncio
import signal
import socket
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from cloud_recommender.db.models import FinopsIngestionBatchModel, FinopsIngestionJobModel
from cloud_recommender.db.session import get_session_factory, set_tenant_context
from cloud_recommender.services.databricks.databricks_ingestion_adapter import (
    DatabricksIngestionAdapter,
    IngestionRunOutcome,
    PaginatedBillingFetcher,
)
from cloud_recommender.services.databricks.ingestion_queue_service import (
    SOURCE_SCHEDULE_INTERVALS,
    ClaimedJob,
    IngestionQueueService,
    StreamType,
)

logger = structlog.get_logger(__name__)

JobHandler = Callable[[AsyncSession, ClaimedJob], Awaitable[IngestionRunOutcome | str]]
CredentialCheckFn = Callable[[str, str], Awaitable[tuple[bool, str | None]]]
RetentionPurgeFn = Callable[[AsyncSession, datetime], Awaitable[int]]


@dataclass(frozen=True)
class WorkerDaemonConfig:
    """Configuration for the FinOps background worker & scheduler daemon."""

    worker_id: str = ""
    poll_interval_seconds: float = 5.0
    lease_seconds: int = 120
    lease_renew_interval_seconds: float = 30.0
    max_concurrent_per_tenant: int = 2
    retention_days: int = 30
    retention_interval_seconds: float = 3600.0
    login_stale_threshold_seconds: int = 900

    def resolved_worker_id(self) -> str:
        if self.worker_id:
            return self.worker_id
        return f"finops-worker-{socket.gethostname()}-{uuid.uuid4().hex[:8]}"


class LeaseLostError(PermissionError):
    """Raised when a worker loses lease ownership or generation fencing during execution."""


class FinopsWorkerDaemon:
    """Persistent PostgreSQL-backed FinOps scheduler and worker daemon."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        queue_service: IngestionQueueService | None = None,
        adapter: DatabricksIngestionAdapter | None = None,
        job_handler: JobHandler | None = None,
        fetcher: PaginatedBillingFetcher | None = None,
        credential_check_fn: CredentialCheckFn | None = None,
        retention_purge_fn: RetentionPurgeFn | None = None,
        config: WorkerDaemonConfig | None = None,
    ) -> None:
        self.config = config or WorkerDaemonConfig()
        self.worker_id = self.config.resolved_worker_id()
        self._session_factory = session_factory
        self.queue_service = queue_service or IngestionQueueService(
            lease_seconds=self.config.lease_seconds
        )
        self.adapter = adapter or DatabricksIngestionAdapter(queue_service=self.queue_service)
        self._job_handler = job_handler
        self._fetcher = fetcher
        self._credential_check_fn = credential_check_fn
        self._retention_purge_fn = retention_purge_fn

        self._shutdown_event = asyncio.Event()
        self._tenant_inflight: dict[str, int] = {}
        self._tenant_locks: dict[str, asyncio.Lock] = {}
        self._active_tasks: set[asyncio.Task[None]] = set()
        self._last_retention_run: datetime | None = None

    def _get_session_factory(self) -> async_sessionmaker[AsyncSession]:
        if self._session_factory is None:
            self._session_factory = get_session_factory()
        return self._session_factory

    def _get_tenant_lock(self, tenant_id: str) -> asyncio.Lock:
        lock = self._tenant_locks.get(tenant_id)
        if lock is None:
            lock = asyncio.Lock()
            self._tenant_locks[tenant_id] = lock
        return lock

    def active_count_for_tenant(self, tenant_id: str) -> int:
        return self._tenant_inflight.get(tenant_id, 0)

    def request_shutdown(self) -> None:
        """Signal the daemon loop to stop claiming new work and drain in-flight jobs."""
        self._shutdown_event.set()

    @property
    def is_shutting_down(self) -> bool:
        return self._shutdown_event.is_set()

    async def schedule_due_streams(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        connection_id: str,
        workspace_id: str,
        streams: Sequence[StreamType],
        sql_approved: bool = True,
        now: datetime | None = None,
    ) -> list[FinopsIngestionJobModel]:
        """Ensure persistent schedule entries exist for each StreamType when due."""
        await set_tenant_context(session, tenant_id)
        ref_now = now or datetime.now(UTC)
        scheduled: list[FinopsIngestionJobModel] = []

        for stream in streams:
            stmt = select(FinopsIngestionJobModel).where(
                FinopsIngestionJobModel.tenant_id == tenant_id,
                FinopsIngestionJobModel.connection_id == connection_id,
                FinopsIngestionJobModel.workspace_id == workspace_id,
                FinopsIngestionJobModel.stream == stream.value,
            )
            existing = (await session.execute(stmt)).scalar_one_or_none()
            if existing is None:
                job = await self.queue_service.enqueue_or_coalesce(
                    session,
                    tenant_id=tenant_id,
                    connection_id=connection_id,
                    workspace_id=workspace_id,
                    stream=stream,
                    sql_approved=sql_approved,
                    now=ref_now,
                )
                scheduled.append(job)
                continue

            if existing.status == "COMPLETED" and existing.next_run_at <= ref_now:
                job = await self.queue_service.enqueue_or_coalesce(
                    session,
                    tenant_id=tenant_id,
                    connection_id=connection_id,
                    workspace_id=workspace_id,
                    stream=stream,
                    sql_approved=sql_approved,
                    now=ref_now,
                )
                scheduled.append(job)

        return scheduled

    async def trigger_login_refresh(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        connection_id: str,
        workspace_id: str,
        streams: Sequence[StreamType],
        stale_threshold_seconds: int | None = None,
        sql_approved: bool = True,
        now: datetime | None = None,
    ) -> list[FinopsIngestionJobModel]:
        """Coalesce login-triggered refreshes only for stale streams (F21).

        Fresh streams (updated within ``stale_threshold_seconds``) are skipped.
        Blocked (``BLOCKED_PERMISSION``) streams are never unblocked by login refresh.
        """
        await set_tenant_context(session, tenant_id)
        ref_now = now or datetime.now(UTC)
        threshold = (
            self.config.login_stale_threshold_seconds
            if stale_threshold_seconds is None
            else stale_threshold_seconds
        )
        enqueued: list[FinopsIngestionJobModel] = []

        for stream in streams:
            stmt = select(FinopsIngestionJobModel).where(
                FinopsIngestionJobModel.tenant_id == tenant_id,
                FinopsIngestionJobModel.connection_id == connection_id,
                FinopsIngestionJobModel.workspace_id == workspace_id,
                FinopsIngestionJobModel.stream == stream.value,
            )
            existing = (await session.execute(stmt)).scalar_one_or_none()

            if existing is not None:
                if existing.status == "BLOCKED_PERMISSION":
                    continue
                if existing.status in ("QUEUED", "RUNNING"):
                    # Coalesce into active job (increments requested_generation without duplicate row)
                    job = await self.queue_service.enqueue_or_coalesce(
                        session,
                        tenant_id=tenant_id,
                        connection_id=connection_id,
                        workspace_id=workspace_id,
                        stream=stream,
                        sql_approved=sql_approved,
                        now=ref_now,
                    )
                    enqueued.append(job)
                    continue
                # COMPLETED / DEAD_LETTER: check staleness against updated_at
                interval = min(threshold, SOURCE_SCHEDULE_INTERVALS.get(stream, threshold))
                age_seconds = (ref_now - existing.updated_at).total_seconds()
                if age_seconds < interval:
                    continue

            job = await self.queue_service.enqueue_or_coalesce(
                session,
                tenant_id=tenant_id,
                connection_id=connection_id,
                workspace_id=workspace_id,
                stream=stream,
                sql_approved=sql_approved,
                now=ref_now,
            )
            enqueued.append(job)

        return enqueued

    async def renew_claimed_lease(
        self,
        session: AsyncSession,
        claimed: ClaimedJob,
        *,
        now: datetime | None = None,
    ) -> bool:
        """Renew lease with generation fencing; returns False if fenced/lost."""
        return await self.queue_service.renew_lease(session, claimed, now=now)

    async def run_retention_purge(
        self,
        session: AsyncSession,
        *,
        tenant_id: str | None = None,
        now: datetime | None = None,
    ) -> int:
        """Purge aged PUBLISHED ingestion batches (and run custom retention hook if provided)."""
        ref_now = now or datetime.now(UTC)
        cutoff = ref_now - timedelta(days=self.config.retention_days)
        if tenant_id is not None:
            await set_tenant_context(session, tenant_id)

        if self._retention_purge_fn is not None:
            purged = await self._retention_purge_fn(session, cutoff)
            self._last_retention_run = ref_now
            return purged

        stmt = delete(FinopsIngestionBatchModel).where(
            FinopsIngestionBatchModel.status == "PUBLISHED",
            FinopsIngestionBatchModel.published_at.is_not(None),
            FinopsIngestionBatchModel.published_at < cutoff,
        )
        if tenant_id is not None:
            stmt = stmt.where(FinopsIngestionBatchModel.tenant_id == tenant_id)
        result = await session.execute(stmt)
        await session.flush()
        self._last_retention_run = ref_now
        return int(getattr(result, "rowcount", 0) or 0)

    async def _execute_claimed(
        self,
        session: AsyncSession,
        claimed: ClaimedJob,
        *,
        now: datetime | None = None,
    ) -> str:
        """Check credential expiry, verify fencing, and dispatch job execution."""
        ref_now = now or datetime.now(UTC)

        # 1. Credential expiry check before touching provider APIs
        if self._credential_check_fn is not None:
            valid, reason = await self._credential_check_fn(
                claimed.tenant_id, claimed.connection_id
            )
            if not valid:
                return await self.queue_service.fail_job(
                    session,
                    claimed,
                    status_code=401,
                    error_message=reason or "Credential expired or revoked.",
                    now=ref_now,
                )

        # 2. Verify lease generation fencing is still intact before execution
        renewed = await self.renew_claimed_lease(session, claimed, now=ref_now)
        if not renewed:
            raise LeaseLostError(
                f"Lease lost before execution for job {claimed.job_id} "
                f"(gen={claimed.claimed_generation}, owner={claimed.lease_owner})."
            )

        # 3. Execute via custom handler or DatabricksIngestionAdapter
        if self._job_handler is not None:
            result = await self._job_handler(session, claimed)
            return result.status if isinstance(result, IngestionRunOutcome) else str(result)

        if self._fetcher is None:
            raise RuntimeError("No job_handler or fetcher configured on FinopsWorkerDaemon.")

        outcome = await self.adapter.ingest_claimed_job(
            session,
            claimed,
            self._fetcher,
            now=ref_now,
        )
        return outcome.status

    async def process_one_for_tenant(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        now: datetime | None = None,
    ) -> str | None:
        """Claim and process at most one job for ``tenant_id`` respecting per-tenant concurrency."""
        if self._shutdown_event.is_set():
            return None

        lock = self._get_tenant_lock(tenant_id)
        async with lock:
            inflight = self._tenant_inflight.get(tenant_id, 0)
            if inflight >= self.config.max_concurrent_per_tenant:
                return "CONCURRENCY_LIMIT_REACHED"
            claimed = await self.queue_service.claim_next_job(
                session,
                tenant_id=tenant_id,
                worker_id=self.worker_id,
                now=now,
            )
            if claimed is None:
                return None
            self._tenant_inflight[tenant_id] = inflight + 1

        try:
            return await self._execute_claimed(session, claimed, now=now)
        except LeaseLostError as exc:
            logger.warning(
                "worker_lease_lost",
                worker_id=self.worker_id,
                tenant_id=tenant_id,
                job_id=str(claimed.job_id),
                error=str(exc),
            )
            return "LEASE_LOST"
        finally:
            async with lock:
                self._tenant_inflight[tenant_id] = max(
                    0, self._tenant_inflight.get(tenant_id, 1) - 1
                )

    async def run_once(
        self,
        tenant_ids: Sequence[str],
        *,
        now: datetime | None = None,
    ) -> dict[str, str | None]:
        """Run one scheduling/claim/retention tick across the given tenants."""
        ref_now = now or datetime.now(UTC)
        sf = self._get_session_factory()
        outcomes: dict[str, str | None] = {}

        async def _run_tenant(tid: str) -> None:
            async with sf() as session:
                res = await self.process_one_for_tenant(session, tenant_id=tid, now=ref_now)
                await session.commit()
                outcomes[tid] = res

        tasks: list[asyncio.Task[None]] = []
        for tid in tenant_ids:
            if self._shutdown_event.is_set():
                break
            task = asyncio.create_task(_run_tenant(tid))
            self._active_tasks.add(task)
            task.add_done_callback(self._active_tasks.discard)
            tasks.append(task)

        if tasks:
            await asyncio.gather(*tasks)

        # Periodic retention purge
        if not self._shutdown_event.is_set() and (
            self._last_retention_run is None
            or (ref_now - self._last_retention_run).total_seconds()
            >= self.config.retention_interval_seconds
        ):
            async with sf() as session:
                await self.run_retention_purge(session, now=ref_now)
                await session.commit()

        return outcomes

    async def run_loop(
        self,
        tenant_ids_provider: Callable[[], Sequence[str]],
        *,
        max_ticks: int | None = None,
    ) -> None:
        """Main daemon loop until ``request_shutdown()`` or ``max_ticks`` is reached."""
        ticks = 0
        logger.info("finops_worker_daemon_started", worker_id=self.worker_id)
        try:
            while not self._shutdown_event.is_set():
                if max_ticks is not None and ticks >= max_ticks:
                    break
                tenants = tenant_ids_provider()
                if tenants:
                    await self.run_once(tenants)
                ticks += 1
                if max_ticks is not None and ticks >= max_ticks:
                    break
                try:
                    await asyncio.wait_for(
                        self._shutdown_event.wait(),
                        timeout=self.config.poll_interval_seconds,
                    )
                except TimeoutError:
                    pass
        finally:
            if self._active_tasks:
                await asyncio.gather(*self._active_tasks, return_exceptions=True)
            logger.info("finops_worker_daemon_stopped", worker_id=self.worker_id, ticks=ticks)


async def _run_cli() -> None:
    daemon = FinopsWorkerDaemon()
    loop = asyncio.get_running_loop()
    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                loop.add_signal_handler(sig, daemon.request_shutdown)
            except NotImplementedError:
                pass
    await daemon.run_loop(lambda: ["default"])


if __name__ == "__main__":
    asyncio.run(_run_cli())
