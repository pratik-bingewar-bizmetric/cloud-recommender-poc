"""Deployable FinOps worker process: ``python -m cloud_recommender.workers.finops_worker``.

Independent of FastAPI. Wraps the existing ``FinopsWorkerDaemon`` with:

* startup validation of the restricted DB identity (``validate_runtime_db_identity``; fails closed
  in staging/production or whenever ``Settings.runtime_role_enforced``);
* tenant discovery ONLY through ``list_schedulable_tenant_ids`` (SECURITY DEFINER
  ``finops_schedulable_tenants()``), then per-tenant RLS context for every read/write;
* one scheduler leader across all instances (PostgreSQL advisory lock); every instance executes;
* ACTIVE_SESSION_ONLY preserved: presence is checked when scheduling and again before execution
  (inside ``FinopsWorkerDaemon``), so no new scheduled provider call happens after presence expiry;
* recovery of expired leases at start, release of this worker's leases on shutdown;
* graceful SIGINT/SIGTERM (and SIGBREAK / CTRL_BREAK_EVENT on Windows) with a bounded grace;
* health via localhost HTTP probe and/or a JSON status file; sanitized structured logs.

Exit codes: 0 clean stop, 2 startup validation failure, 1 unexpected failure.
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from cloud_recommender.db.models import FinopsIngestionJobModel
from cloud_recommender.db.session import (
    list_schedulable_tenant_ids,
    set_tenant_context,
    validate_runtime_db_identity,
)
from cloud_recommender.services.databricks.ingestion_queue_service import IngestionQueueService
from cloud_recommender.services.databricks.worker_daemon import (
    FinopsWorkerDaemon,
    JobHandler,
    WorkerDaemonConfig,
)
from cloud_recommender.workers.config import FinopsWorkerSettings
from cloud_recommender.workers.handlers import (
    build_job_handler,
    list_tenant_connections,
    resolve_provider_mode,
)
from cloud_recommender.workers.health import HealthServer, WorkerHealth, sanitize, write_health_file
from cloud_recommender.workers.leader import SchedulerLeaderLock

logger = structlog.get_logger("cloud_recommender.workers.finops_worker")

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_STARTUP_INVALID = 2

_IDLE_OUTCOMES = (None, "PAUSED_INACTIVE", "CONCURRENCY_LIMIT_REACHED")


class StartupValidationError(RuntimeError):
    """Raised when the worker must not start (identity, configuration or provider mode)."""


class FinopsWorkerService:
    def __init__(
        self,
        worker_settings: FinopsWorkerSettings,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        engine: AsyncEngine | None = None,
        job_handler: JobHandler | None = None,
        provider_mode: str | None = None,
        app_env: str | None = None,
    ) -> None:
        from cloud_recommender.core.config import get_settings

        self.ws = worker_settings
        self.app_settings = get_settings()
        self.app_env = (app_env or self.app_settings.app_env).strip().lower()
        self.provider_mode = provider_mode or resolve_provider_mode()
        self.worker_id = worker_settings.resolved_worker_id(os.getpid())
        self._engine = engine
        self._sf = session_factory
        self.queue = IngestionQueueService(lease_seconds=worker_settings.lease_seconds)
        self._job_handler = job_handler
        self.daemon: FinopsWorkerDaemon | None = None
        self.health = WorkerHealth(
            worker_id=self.worker_id,
            provider_mode=self.provider_mode,
            stale_after_seconds=worker_settings.effective_stale_after(),
        )
        self._stop = asyncio.Event()
        self._force_stop = False
        self._leader: SchedulerLeaderLock | None = None
        self._health_server: HealthServer | None = None
        self._known_tenants: set[str] = set()
        self._owns_engine = engine is None and session_factory is None

    # ------------------------------------------------------------------ plumbing
    def _session_factory(self) -> async_sessionmaker[AsyncSession]:
        if self._sf is None:
            from cloud_recommender.db.session import get_session_factory

            self._sf = get_session_factory()
        return self._sf

    def _get_engine(self) -> AsyncEngine:
        if self._engine is None:
            from cloud_recommender.db.session import get_engine

            self._engine = get_engine()
        return self._engine

    def _event(self, event: str, **fields: Any) -> None:
        path = self.ws.event_log_file
        if not path:
            return
        rec = {
            "ts": datetime.now(UTC).isoformat(),
            "event": event,
            "worker_id": self.worker_id,
            "pid": os.getpid(),
            **fields,
        }
        try:
            with Path(path).open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, default=str) + "\n")
        except OSError:
            pass

    def request_stop(self, reason: str = "signal") -> None:
        if self._stop.is_set():
            self._force_stop = True
            logger.warning("worker_forced_stop_requested", reason=reason)
            return
        logger.info("worker_stop_requested", reason=reason)
        self.health.status = "stopping"
        self._stop.set()
        if self.daemon is not None:
            self.daemon.request_shutdown()

    def install_signal_handlers(self, loop: asyncio.AbstractEventLoop) -> list[str]:
        """SIGINT/SIGTERM everywhere; SIGBREAK (CTRL_BREAK_EVENT) on Windows. Thread-safe wakeup."""
        installed: list[str] = []
        for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
            sig = getattr(signal, name, None)
            if sig is None:
                continue

            def _handler(_signum: int, _frame: Any, _name: str = name) -> None:
                loop.call_soon_threadsafe(self.request_stop, _name)

            try:
                signal.signal(sig, _handler)
                installed.append(name)
            except (ValueError, OSError):
                continue
        return installed

    # ------------------------------------------------------------------ lifecycle
    async def startup(self) -> None:
        if self.app_env == "production" and self.provider_mode != "databricks":
            raise StartupValidationError("The fake provider can never run with APP_ENV=production.")
        sf = self._session_factory()
        try:
            async with sf() as s:
                info = await validate_runtime_db_identity(s, self.app_env)
                await s.rollback()
        except RuntimeError as exc:
            raise StartupValidationError(sanitize(exc, 600)) from exc
        self.health.db_identity = {
            k: info.get(k)
            for k in (
                "session_user",
                "current_user",
                "enforced",
                "validated",
                "app_env",
                "identity_mode",
            )
        }
        if self._job_handler is None:
            self._job_handler = build_job_handler(self.provider_mode, self.queue)
        self.daemon = FinopsWorkerDaemon(
            session_factory=sf,
            queue_service=self.queue,
            job_handler=self._job_handler,
            config=WorkerDaemonConfig(
                worker_id=self.worker_id,
                poll_interval_seconds=self.ws.tick_interval_seconds,
                lease_seconds=self.ws.lease_seconds,
                max_concurrent_per_tenant=self.ws.concurrency,
            ),
        )
        if self.ws.scheduler_enabled:
            self._leader = SchedulerLeaderLock(self._get_engine(), self.ws.scheduler_lock_key)
        if self.ws.recover_leases_on_start:
            self.health.recovered_leases = await self.recover_expired_leases()
        if self.ws.health_port:
            self._health_server = HealthServer(
                self.health, self.ws.health_host, self.ws.health_port
            )
            await self._health_server.start()
        self.health.status = "running"
        self.health.beat()
        write_health_file(self.ws.health_file, self.health)
        logger.info(
            "finops_worker_started",
            worker_id=self.worker_id,
            provider_mode=self.provider_mode,
            app_env=self.app_env,
            identity_enforced=self.health.db_identity.get("enforced"),
            recovered_leases=self.health.recovered_leases,
            tick_interval_seconds=self.ws.tick_interval_seconds,
        )
        self._event(
            "worker_started",
            provider_mode=self.provider_mode,
            recovered_leases=self.health.recovered_leases,
            db_identity=self.health.db_identity,
        )

    async def _discover_tenants(self) -> list[str]:
        async with self._session_factory()() as s:
            tenants = await list_schedulable_tenant_ids(s)
            await s.rollback()
        tenants = sorted(set(tenants))
        self._known_tenants.update(tenants)
        self.health.tenants_seen = len(tenants)
        return tenants

    async def recover_expired_leases(self, now: datetime | None = None) -> int:
        """Return RUNNING jobs whose lease expired (crashed worker) to QUEUED, tenant by tenant."""
        ref_now = now or datetime.now(UTC)
        total = 0
        for tid in await self._discover_tenants():
            async with self._session_factory()() as s:
                await set_tenant_context(s, tid)
                res = await s.execute(
                    update(FinopsIngestionJobModel)
                    .where(
                        FinopsIngestionJobModel.tenant_id == tid,
                        FinopsIngestionJobModel.status == "RUNNING",
                        FinopsIngestionJobModel.lease_expires_at < ref_now,
                    )
                    .values(
                        status="QUEUED",
                        lease_owner=None,
                        lease_expires_at=None,
                        next_run_at=ref_now,
                        updated_at=ref_now,
                    )
                    .execution_options(synchronize_session=False)
                )
                await s.commit()
                n = int(res.rowcount or 0)  # type: ignore[attr-defined]
                if n:
                    logger.info("worker_recovered_expired_leases", tenant_id=tid, count=n)
                    self._event("leases_recovered", tenant_id=tid, count=n)
                total += n
        return total

    async def release_owned_leases(self) -> int:
        """Requeue committed RUNNING leases still owned by this worker (shutdown/restart safety)."""
        total = 0
        now = datetime.now(UTC)
        for tid in sorted(self._known_tenants):
            try:
                async with self._session_factory()() as s:
                    await set_tenant_context(s, tid)
                    res = await s.execute(
                        update(FinopsIngestionJobModel)
                        .where(
                            FinopsIngestionJobModel.tenant_id == tid,
                            FinopsIngestionJobModel.status == "RUNNING",
                            FinopsIngestionJobModel.lease_owner == self.worker_id,
                        )
                        .values(
                            status="QUEUED",
                            lease_owner=None,
                            lease_expires_at=None,
                            next_run_at=now,
                            updated_at=now,
                        )
                        .execution_options(synchronize_session=False)
                    )
                    await s.commit()
                    total += int(res.rowcount or 0)  # type: ignore[attr-defined]
            except Exception as exc:
                logger.warning("worker_lease_release_failed", tenant_id=tid, error=sanitize(exc))
        return total

    async def _schedule(self, tenants: list[str]) -> dict[str, int]:
        assert self.daemon is not None
        scheduled: dict[str, int] = {}
        for tid in tenants:
            if self._stop.is_set():
                break
            async with self._session_factory()() as s:
                conns = await list_tenant_connections(s, tid, provider_mode=self.provider_mode)
                await s.rollback()
            for c in conns:
                async with self._session_factory()() as s:
                    jobs = await self.daemon.schedule_due_streams(
                        s,
                        tenant_id=c.tenant_id,
                        connection_id=c.connection_id,
                        workspace_id=c.workspace_id,
                        streams=list(c.streams),
                        sql_approved=c.sql_approved,
                    )
                    await s.commit()
                if jobs:
                    scheduled[tid] = scheduled.get(tid, 0) + len(jobs)
        return scheduled

    async def tick(self) -> dict[str, Any]:
        assert self.daemon is not None
        tenants = await self._discover_tenants()
        was_leader = self.health.is_scheduler_leader
        is_leader = False
        if self._leader is not None and not self._stop.is_set():
            is_leader = await self._leader.try_acquire()
        if is_leader != was_leader:
            self.health.leader_since = datetime.now(UTC) if is_leader else None
            self._event("leadership_changed", is_leader=is_leader)
        self.health.is_scheduler_leader = is_leader

        scheduled: dict[str, int] = {}
        if is_leader and tenants:
            scheduled = await self._schedule(tenants)
        executed: dict[str, list[str]] = {}
        if tenants:
            for _round in range(self.ws.concurrency):
                if self._stop.is_set():
                    break
                outcomes = await self.daemon.run_once(tenants)
                busy = False
                for tid, outcome in outcomes.items():
                    if outcome == "PAUSED_INACTIVE":
                        self.health.jobs_paused_inactive_total += 1
                    if outcome not in _IDLE_OUTCOMES:
                        executed.setdefault(tid, []).append(str(outcome))
                        self.health.jobs_executed_total += 1
                        busy = True
                    elif outcome == "PAUSED_INACTIVE":
                        executed.setdefault(tid, []).append(str(outcome))
                if not busy:
                    break
        self.health.jobs_scheduled_total += sum(scheduled.values())
        self.health.ticks += 1
        self.health.last_tick_at = datetime.now(UTC)
        self.health.beat()
        self.health.last_error = None
        if scheduled or executed:
            self._event("tick", scheduled=scheduled, outcomes=executed, is_leader=is_leader)
        return {
            "tenants": tenants,
            "scheduled": scheduled,
            "outcomes": executed,
            "is_leader": is_leader,
        }

    async def _sleep_until_next_tick(self) -> None:
        deadline = asyncio.get_running_loop().time() + self.ws.tick_interval_seconds
        while not self._stop.is_set():
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return
            if self.ws.stop_file and Path(self.ws.stop_file).exists():
                self.request_stop("stop_file")
                return
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=min(0.5, remaining))
            except TimeoutError:
                pass

    async def run(self) -> int:
        try:
            await self.startup()
        except StartupValidationError as exc:
            self.health.status = "failed"
            self.health.last_error = sanitize(exc)
            write_health_file(self.ws.health_file, self.health)
            logger.error("finops_worker_startup_refused", reason=sanitize(exc, 600))
            self._event("startup_refused", reason=sanitize(exc, 600))
            await self._dispose()
            return EXIT_STARTUP_INVALID

        exit_code = EXIT_OK
        ticks = 0
        try:
            while not self._stop.is_set():
                if self.ws.max_ticks is not None and ticks >= self.ws.max_ticks:
                    break
                tick_task = asyncio.create_task(self.tick())
                stop_wait = asyncio.create_task(self._stop.wait())
                done, _ = await asyncio.wait(
                    {tick_task, stop_wait}, return_when=asyncio.FIRST_COMPLETED
                )
                if tick_task not in done:
                    # Stop requested mid-tick: let in-flight jobs finish within the grace period.
                    grace = 0.0 if self._force_stop else self.ws.shutdown_grace_seconds
                    try:
                        await asyncio.wait_for(asyncio.shield(tick_task), timeout=grace)
                    except TimeoutError:
                        logger.warning("worker_grace_expired_cancelling_inflight", grace=grace)
                        tick_task.cancel()
                    except Exception:
                        pass
                    await asyncio.gather(tick_task, return_exceptions=True)
                stop_wait.cancel()
                await asyncio.gather(stop_wait, return_exceptions=True)
                if tick_task.done() and not tick_task.cancelled():
                    exc: BaseException | None = tick_task.exception()  # type: ignore[no-redef]
                    if exc is not None:
                        self.health.last_error = sanitize(exc)
                        logger.error(
                            "worker_tick_failed", error=sanitize(exc), error_type=type(exc).__name__
                        )
                        self._event("tick_failed", error=sanitize(exc))
                ticks += 1
                write_health_file(self.ws.health_file, self.health)
                if self._stop.is_set():
                    break
                await self._sleep_until_next_tick()
        except Exception as exc:  # pragma: no cover - defensive
            exit_code = EXIT_FAILURE
            self.health.last_error = sanitize(exc)
            logger.error(
                "finops_worker_crashed", error=sanitize(exc), error_type=type(exc).__name__
            )
        finally:
            await self.shutdown()
        return exit_code

    async def shutdown(self) -> None:
        self.health.status = "stopping"
        if self.daemon is not None:
            self.daemon.request_shutdown()
        released = await self.release_owned_leases()
        self.health.released_leases_on_shutdown = released
        if self._leader is not None:
            await self._leader.release()
        self.health.is_scheduler_leader = False
        self.health.status = "stopped"
        self.health.beat()
        write_health_file(self.ws.health_file, self.health)
        if self._health_server is not None:
            await self._health_server.stop()
        logger.info(
            "finops_worker_shutdown_complete",
            worker_id=self.worker_id,
            ticks=self.health.ticks,
            released_leases=released,
        )
        self._event(
            "worker_stopped",
            ticks=self.health.ticks,
            released_leases=released,
            jobs_executed_total=self.health.jobs_executed_total,
        )
        await self._dispose()

    async def _dispose(self) -> None:
        if self._owns_engine:
            from cloud_recommender.db.session import close_db_engine

            try:
                await close_db_engine()
            except Exception:
                pass


async def _amain(argv: list[str] | None = None) -> int:
    from cloud_recommender.core.config import get_settings, setup_logging

    _ = argv
    try:
        ws = FinopsWorkerSettings()
    except Exception as exc:
        print(
            f"finops_worker: invalid FINOPS_WORKER_* configuration: {sanitize(exc, 600)}",
            file=sys.stderr,
        )
        return EXIT_STARTUP_INVALID
    try:
        setup_logging(get_settings())
    except Exception as exc:
        print(f"finops_worker: invalid application settings: {sanitize(exc, 600)}", file=sys.stderr)
        return EXIT_STARTUP_INVALID
    service = FinopsWorkerService(ws)
    service.install_signal_handlers(asyncio.get_running_loop())
    return await service.run()


def main(argv: list[str] | None = None) -> int:
    try:
        return asyncio.run(_amain(argv))
    except KeyboardInterrupt:
        return EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
