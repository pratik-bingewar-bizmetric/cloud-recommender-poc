"""Single-scheduler protection via a PostgreSQL session-level advisory lock.

Only the instance holding the lock enqueues scheduled work; every instance may still claim and
execute jobs (leases + ``FOR UPDATE SKIP LOCKED`` keep execution exclusive per job). The lock lives
on one dedicated AUTOCOMMIT connection, so it is released automatically by PostgreSQL if the
process dies or the connection drops, and another instance takes over on its next tick.
"""

from __future__ import annotations

from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from cloud_recommender.workers.health import sanitize

logger = structlog.get_logger(__name__)


class SchedulerLeaderLock:
    def __init__(self, engine: AsyncEngine, key: int) -> None:
        self._engine = engine
        self._key = int(key)
        self._conn: AsyncConnection | None = None
        self._held = False

    @property
    def held(self) -> bool:
        return self._held

    async def _ensure_connection(self) -> AsyncConnection:
        if self._conn is None:
            conn = await self._engine.connect()
            self._conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
        return self._conn

    async def _drop_connection(self) -> None:
        conn, self._conn, self._held = self._conn, None, False
        if conn is not None:
            try:
                await conn.invalidate()
            except Exception:
                pass
            try:
                await conn.close()
            except Exception:
                pass

    async def try_acquire(self) -> bool:
        """Acquire (or confirm) leadership. Returns True while this process is the leader."""
        try:
            conn = await self._ensure_connection()
            if self._held:
                # Confirm the session still exists; a dropped connection released the lock.
                await conn.execute(text("SELECT 1"))
                return True
            got: Any = (
                await conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": self._key})
            ).scalar()
            self._held = bool(got)
            if self._held:
                logger.info("scheduler_leadership_acquired")
            return self._held
        except Exception as exc:
            if self._held:
                logger.warning("scheduler_leadership_lost", error=sanitize(exc))
            await self._drop_connection()
            return False

    async def release(self) -> None:
        if self._conn is not None and self._held:
            try:
                await self._conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": self._key})
                logger.info("scheduler_leadership_released")
            except Exception as exc:
                logger.warning("scheduler_leadership_release_failed", error=sanitize(exc))
        conn, self._conn, self._held = self._conn, None, False
        if conn is not None:
            try:
                await conn.close()
            except Exception:
                pass
