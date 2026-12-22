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
import socket
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from cloud_recommender.db.models import (
    FinopsIngestionBatchModel,
    FinopsIngestionJobModel,
    FinopsRefreshHistoryModel,
)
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
from cloud_recommender.services.refresh_orchestrator import (
    RefreshOrchestratorService,
    broadcast_tenant_event,
)

logger = structlog.get_logger(__name__)

JobHandler = Callable[[AsyncSession, ClaimedJob], Awaitable[IngestionRunOutcome | str]]
CredentialCheckFn = Callable[[str, str], Awaitable[tuple[bool, str | None]]]
RetentionPurgeFn = Callable[[AsyncSession, datetime], Awaitable[int]]


_STREAM_TO_REFRESH_SOURCE: dict[StreamType, str] = {
    StreamType.AI_METRICS: "token_telemetry",
    StreamType.JOB_RUNS: "performance_metrics",
    StreamType.INVENTORY: "resource_inventory",
    StreamType.DATABRICKS_USAGE: "dbu_usage",
    StreamType.PRICING: "cost_billing",
    StreamType.CLOUD_BILLING_EXPORT: "cost_billing",
}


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
        """Ensure persistent schedule entries exist for each StreamType when due, honoring customer refresh settings."""
        await set_tenant_context(session, tenant_id)
        ref_now = now or datetime.now(UTC)
        scheduled: list[FinopsIngestionJobModel] = []

        orchestrator = RefreshOrchestratorService()
        cust_settings = await orchestrator.get_or_create_settings(session, tenant_id)
        if not cust_settings.auto_refresh_enabled:
            return []
        if cust_settings.paused_until is not None and cust_settings.paused_until > ref_now:
            return []
        if getattr(cust_settings, "refresh_mode", "ACTIVE_SESSION_ONLY") == "ACTIVE_SESSION_ONLY":
            if not await orchestrator.has_active_session(session, tenant_id, now=ref_now):
                return []

        for stream in streams:
            src_name = _STREAM_TO_REFRESH_SOURCE.get(stream, "resource_inventory")
            eff_interval = orchestrator.resolve_effective_interval(
                cust_settings,
                src_name,
                connection_id=connection_id,
            )
            if eff_interval <= 0:
                continue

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

            is_due = existing.next_run_at <= ref_now or (
                existing.updated_at is not None
                and (ref_now - existing.updated_at).total_seconds() >= eff_interval
            )
            if existing.status == "COMPLETED" and is_due:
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

        # 2b. Re-verify active customer presence before executing queued scheduled provider jobs
        orchestrator = RefreshOrchestratorService()
        cust_settings = await orchestrator.get_or_create_settings(session, claimed.tenant_id)
        if getattr(cust_settings, "refresh_mode", "ACTIVE_SESSION_ONLY") == "ACTIVE_SESSION_ONLY":
            if not await orchestrator.has_active_session(session, claimed.tenant_id, now=ref_now):
                job_row = (
                    await session.execute(
                        select(FinopsIngestionJobModel).where(
                            FinopsIngestionJobModel.id == claimed.job_id
                        )
                    )
                ).scalar_one_or_none()
                if job_row is not None and job_row.status == "RUNNING":
                    job_row.status = "QUEUED"
                    job_row.lease_owner = None
                    job_row.lease_expires_at = None
                    # The claim made no provider call: give back the attempt so an inactive
                    # tenant's queued job is not exhausted (attempts >= max_attempts) and stays
                    # claimable for catch-up when a customer returns.
                    job_row.attempts = max(0, int(job_row.attempts or 0) - 1)
                    await session.flush()
                return "PAUSED_INACTIVE"

        # 3. Execute via custom handler or DatabricksIngestionAdapter
        started_at = datetime.now(UTC)
        if self._job_handler is not None:
            result = await self._job_handler(session, claimed)
            final_status = result.status if isinstance(result, IngestionRunOutcome) else str(result)
        else:
            if self._fetcher is None:
                raise RuntimeError("No job_handler or fetcher configured on FinopsWorkerDaemon.")

            outcome = await self.adapter.ingest_claimed_job(
                session,
                claimed,
                self._fetcher,
                now=ref_now,
            )
            final_status = outcome.status

        # 4. Record refresh history, invalidate tenant caches, and broadcast publication version
        completed_at = datetime.now(UTC)
        duration_ms = max(0, int((completed_at - started_at).total_seconds() * 1000))
        orchestrator = RefreshOrchestratorService()
        cust_settings = await orchestrator.get_or_create_settings(session, claimed.tenant_id)
        cust_settings.data_publication_version = (
            int(cust_settings.data_publication_version or 1) + 1
        )
        cust_settings.updated_at = completed_at
        stream_key = (
            claimed.stream.value if hasattr(claimed.stream, "value") else str(claimed.stream)
        )
        src_name = {k.value: v for k, v in _STREAM_TO_REFRESH_SOURCE.items()}.get(
            stream_key, stream_key
        )
        session.add(
            FinopsRefreshHistoryModel(
                id=uuid.uuid4(),
                tenant_id=claimed.tenant_id,
                provider="databricks",
                connection_id=claimed.connection_id,
                data_source=src_name,
                trigger_type="SCHEDULED",
                scheduled_at=ref_now,
                started_at=started_at,
                completed_at=completed_at,
                duration_ms=duration_ms,
                records_fetched=0,
                records_inserted=0,
                records_updated=0,
                duplicates_excluded=0,
                status=final_status,
                retry_count=0,
            )
        )
        await session.flush()
        broadcast_tenant_event(
            claimed.tenant_id,
            {
                "event": "data_published",
                "tenant_id": claimed.tenant_id,
                "data_source": src_name,
                "connection_id": claimed.connection_id,
                "data_publication_version": cust_settings.data_publication_version,
                "status": final_status,
            },
        )
        return final_status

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

        # Periodic retention purge. Under forced tenant RLS a purge without tenant context sees
        # zero rows, so purge tenant by tenant (each in its own RLS-scoped transaction).
        if not self._shutdown_event.is_set() and (
            self._last_retention_run is None
            or (ref_now - self._last_retention_run).total_seconds()
            >= self.config.retention_interval_seconds
        ):
            for tid in tenant_ids or [None]:  # type: ignore[list-item]
                async with sf() as session:
                    await self.run_retention_purge(session, tenant_id=tid, now=ref_now)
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


def _run_cli() -> int:
    """Deprecated entrypoint: delegates to the deployable worker (Phase 05.8-H.2).

    The former CLI polled only tenant ``"default"`` and had no scheduler or job handler.
    """
    from cloud_recommender.workers.finops_worker import main

    return main()


if __name__ == "__main__":
    import sys

    sys.exit(_run_cli())


async def resolve_connection_credentials_for_worker(
    session: AsyncSession,
    *,
    tenant_id: str,
    connection_id: str,
    app_env: str | None = None,
) -> dict[str, Any]:
    """Resolve provider credentials autonomously for a background worker job (Phase 05.8-D).

    Never relies on browser sessions, developer CLIs, or mutable global environment variables.
    Refuses disabled/archived connections and enforces tenant ownership.
    """
    import json
    import uuid as _uuid

    from cloud_recommender.core.config import get_settings
    from cloud_recommender.core.secret_vault import CredentialCipher, build_key_provider
    from cloud_recommender.db.models import CloudConnectionModel

    settings = get_settings()
    env_name = (app_env or settings.app_env).strip().lower()
    await set_tenant_context(session, tenant_id)

    try:
        parsed_id = _uuid.UUID(connection_id)
    except ValueError as exc:
        raise ValueError(f"Invalid connection_id {connection_id!r}") from exc

    row = (
        await session.execute(
            select(CloudConnectionModel).where(
                CloudConnectionModel.id == parsed_id,
                CloudConnectionModel.owner_tid == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise PermissionError(f"Connection {connection_id} not found for tenant {tenant_id}.")

    if getattr(row, "disabled_at", None) is not None or row.status in ("disabled", "DISABLED"):
        raise PermissionError(
            f"Connection {connection_id} is disabled; background execution skipped."
        )

    owner_key = f"{row.owner_tid}:{row.owner_oid}"
    secret_plain: str | None = None
    if row.secret_ciphertext and row.secret_kid:
        cipher = CredentialCipher(build_key_provider(settings).load())
        cfg = row.integration_config or {}
        aad_cid = (
            str(cfg.get("connection_id") or row.id) if row.provider == "databricks" else str(row.id)
        )
        secret_plain = cipher.decrypt(
            bytes(row.secret_ciphertext), row.secret_kid, aad_cid, owner_key
        )

    if row.provider == "azure":
        from cloud_recommender.services.azure_live.autonomous_auth import get_autonomous_azure_auth

        tok_info = get_autonomous_azure_auth().get_access_token(
            tenant_id=tenant_id,
            connection_id=str(row.id),
            auth_method=row.auth_method,
            app_env=env_name,
            azure_tenant_id=row.credential_tenant_id,
            client_id=row.credential_client_id,
            client_secret=secret_plain if row.auth_method == "service_principal" else None,
            certificate_pem=(
                secret_plain.encode("utf-8")
                if (secret_plain and row.auth_method == "service_principal_certificate")
                else None
            ),
            credential_version=int(getattr(row, "credential_version", 1) or 1),
            secret_expires_at=getattr(row, "credential_expires_at", None),
        )
        return {
            "provider": "azure",
            "connection_id": str(row.id),
            "scope_id": row.scope_id,
            "auth_method": row.auth_method,
            "token": tok_info["token"].value,
            "token_expires_at": tok_info["token_expires_at"],
        }

    if row.provider == "aws":
        from cloud_recommender.services.aws.autonomous_auth import get_autonomous_aws_auth

        sec_dict = (
            json.loads(secret_plain) if (secret_plain and secret_plain.startswith("{")) else {}
        )
        cfg = row.integration_config or {}
        sess_info = get_autonomous_aws_auth().resolve_session(
            tenant_id=tenant_id,
            connection_id=str(row.id),
            auth_method=row.auth_method,
            app_env=env_name,
            region_name=str(row.credential_tenant_id or cfg.get("region") or "eu-north-1"),
            expected_account_id=row.scope_id,
            role_arn=getattr(row, "role_arn", None) or sec_dict.get("role_arn"),
            external_id=getattr(row, "external_id", None) or sec_dict.get("external_id"),
            access_key_id=sec_dict.get("access_key_id"),
            secret_access_key=sec_dict.get("secret_access_key"),
            session_token=sec_dict.get("session_token"),
            profile_name=cfg.get("profile_name") or cfg.get("aws_profile"),
            session_expires_at=getattr(row, "credential_expires_at", None),
            credential_version=int(getattr(row, "credential_version", 1) or 1),
        )
        return {
            "provider": "aws",
            "connection_id": str(row.id),
            "scope_id": row.scope_id,
            "auth_method": row.auth_method,
            "account_id": sess_info["account_id"],
            "session": sess_info["session"],
            "expires_at": sess_info["expires_at"],
            "renewable": sess_info["renewable"],
        }

    # Databricks (AWS or Azure)
    sec_obj = (
        json.loads(secret_plain)
        if (secret_plain and secret_plain.startswith("{"))
        else {"token": secret_plain}
    )
    return {
        "provider": "databricks",
        "connection_id": str(row.id),
        "scope_id": row.scope_id,
        "auth_method": row.auth_method,
        "token": sec_obj.get("token") or sec_obj.get("pat") or "",
    }
