"""Typed, environment-only configuration for the FinOps worker process (Phase 05.8-H.2).

All variables use the ``FINOPS_WORKER_`` prefix. Database identity, ``APP_ENV`` and runtime-role
enforcement still come from the application ``Settings`` (``DATABASE_URL``, ``DB_RUNTIME_ROLE``,
``DB_ENFORCE_RUNTIME_ROLE``) so the API and the worker share one source of truth.
"""

from __future__ import annotations

import socket
import uuid

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Stable 63-bit key for the scheduler-leader PostgreSQL advisory lock ("FINOPSCH" in ASCII).
DEFAULT_SCHEDULER_LOCK_KEY = 0x46494E4F50534348 & 0x7FFFFFFFFFFFFFFF


class FinopsWorkerSettings(BaseSettings):
    """Worker tuning. Reads the process environment only (never a ``.env`` file)."""

    model_config = SettingsConfigDict(
        env_prefix="FINOPS_WORKER_",
        env_file=None,
        extra="ignore",
        case_sensitive=False,
    )

    worker_id: str = Field(
        default="",
        max_length=120,
        description="Stable identity used as lease owner; default host-pid-random.",
    )
    tick_interval_seconds: float = Field(default=5.0, gt=0, le=3600)
    concurrency: int = Field(
        default=2, ge=1, le=64, description="Maximum in-flight jobs per tenant in this process."
    )
    lease_seconds: int = Field(default=120, ge=5, le=86400)
    shutdown_grace_seconds: float = Field(default=30.0, ge=0, le=3600)
    health_host: str = Field(default="127.0.0.1")
    health_port: int = Field(default=0, ge=0, le=65535, description="0 disables the HTTP probe.")
    health_file: str | None = Field(
        default=None, description="JSON status file rewritten per tick."
    )
    stale_after_seconds: float = Field(
        default=0.0,
        ge=0,
        description="Health turns unhealthy when the last tick is older; 0 = 3 x tick + 30 s.",
    )
    scheduler_enabled: bool = Field(
        default=True,
        description="Compete for the single scheduler-leader lock. Executors always claim jobs.",
    )
    scheduler_lock_key: int = Field(default=DEFAULT_SCHEDULER_LOCK_KEY, ge=1)
    recover_leases_on_start: bool = True
    stop_file: str | None = Field(
        default=None, description="Optional: graceful shutdown when this file appears."
    )
    max_ticks: int | None = Field(default=None, ge=1, description="Stop after N ticks (tests).")
    event_log_file: str | None = Field(
        default=None, description="Optional JSON-lines tick log (sanitized, for operators/tests)."
    )

    @field_validator("worker_id")
    @classmethod
    def _safe_worker_id(cls, v: str) -> str:
        v = (v or "").strip()
        if v and not all(ch.isalnum() or ch in "-_.:" for ch in v):
            raise ValueError("worker_id may contain only letters, digits and -_.:")
        return v

    def resolved_worker_id(self, pid: int) -> str:
        if self.worker_id:
            return self.worker_id
        host = "".join(ch for ch in socket.gethostname() if ch.isalnum() or ch in "-_.")[:40]
        return f"finops-worker-{host}-{pid}-{uuid.uuid4().hex[:6]}"

    def effective_stale_after(self) -> float:
        if self.stale_after_seconds > 0:
            return self.stale_after_seconds
        return self.tick_interval_seconds * 3 + 30.0
