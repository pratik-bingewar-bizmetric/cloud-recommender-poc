"""Worker health state, sanitized logging helpers, an optional localhost HTTP probe and status file."""

from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import structlog

logger = structlog.get_logger(__name__)

_DSN_CREDENTIALS = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://)[^/@\s]+@")
_SECRET_KV = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|authorization)\b(\s*[=:]\s*)([^\s,;'\"&]+)"
)
_DATABRICKS_PAT = re.compile(r"\bdapi[0-9a-f]{20,}\b", re.IGNORECASE)


def sanitize(value: object, limit: int = 300) -> str:
    """Remove DSN credentials, key=value secrets and PAT-like tokens from free text."""
    text = str(value)
    text = _DSN_CREDENTIALS.sub(r"\1***@", text)
    text = _SECRET_KV.sub(r"\1\2***", text)
    text = _DATABRICKS_PAT.sub("dapi***", text)
    return text[:limit]


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


@dataclass
class WorkerHealth:
    """Mutable process health snapshot (no tenant data, identities or secrets beyond role names)."""

    worker_id: str
    provider_mode: str
    stale_after_seconds: float
    status: str = "starting"  # starting | running | stopping | stopped | failed
    pid: int = field(default_factory=os.getpid)
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    last_tick_at: datetime | None = None
    last_heartbeat_at: datetime | None = None
    ticks: int = 0
    is_scheduler_leader: bool = False
    leader_since: datetime | None = None
    tenants_seen: int = 0
    jobs_scheduled_total: int = 0
    jobs_executed_total: int = 0
    jobs_paused_inactive_total: int = 0
    recovered_leases: int = 0
    released_leases_on_shutdown: int = 0
    inflight_jobs: int = 0
    last_error: str | None = None
    db_identity: dict[str, Any] = field(default_factory=dict)

    def beat(self) -> None:
        self.last_heartbeat_at = datetime.now(UTC)

    def healthy(self, now: datetime | None = None) -> bool:
        if self.status != "running":
            return False
        ref = now or datetime.now(UTC)
        anchor = self.last_tick_at or self.started_at
        return (ref - anchor).total_seconds() <= self.stale_after_seconds

    def snapshot(self) -> dict[str, Any]:
        d = asdict(self)
        for k in ("started_at", "last_tick_at", "last_heartbeat_at", "leader_since"):
            d[k] = _iso(getattr(self, k))
        d["healthy"] = self.healthy()
        d["written_at"] = datetime.now(UTC).isoformat()
        return d


def write_health_file(path: str | None, health: WorkerHealth) -> None:
    if not path:
        return
    target = Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(health.snapshot(), default=str), encoding="utf-8")
        for _ in range(5):  # Windows: a concurrent reader can briefly block the replace.
            try:
                os.replace(tmp, target)
                return
            except PermissionError:
                import time

                time.sleep(0.05)
        tmp.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("worker_health_file_write_failed", error=sanitize(exc))


class HealthServer:
    """Minimal HTTP/1.0 probe: ``GET /healthz`` (liveness+freshness) and ``GET /readyz``."""

    def __init__(self, health: WorkerHealth, host: str, port: int) -> None:
        self._health = health
        self._host = host
        self._port = port
        self._server: asyncio.AbstractServer | None = None

    @property
    def bound_port(self) -> int | None:
        if self._server is None or not self._server.sockets:  # type: ignore[attr-defined]
            return None
        return int(self._server.sockets[0].getsockname()[1])  # type: ignore[attr-defined]

    async def start(self) -> None:
        if self._host not in ("127.0.0.1", "localhost", "::1"):
            logger.warning("worker_health_probe_non_loopback_host", host=self._host)
        self._server = await asyncio.start_server(self._handle, self._host, self._port)
        logger.info("worker_health_probe_listening", host=self._host, port=self.bound_port)

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            try:
                await asyncio.wait_for(self._server.wait_closed(), timeout=2)
            except (TimeoutError, Exception):
                pass
            self._server = None

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=5)
            parts = line.decode("latin-1", "replace").split()
            path = parts[1] if len(parts) >= 2 else "/"
            # Drain headers (bounded).
            for _ in range(100):
                h = await asyncio.wait_for(reader.readline(), timeout=5)
                if h in (b"\r\n", b"\n", b""):
                    break
            snap = self._health.snapshot()
            if path.startswith("/healthz"):
                ok = bool(snap["healthy"])
            elif path.startswith("/readyz"):
                ok = snap["status"] == "running" and snap["ticks"] > 0
            else:
                ok = False
                snap = {"error": "not_found"}
            code = (
                "200 OK"
                if ok
                else ("404 Not Found" if "error" in snap else "503 Service Unavailable")
            )
            body = json.dumps(snap, default=str).encode("utf-8")
            writer.write(
                f"HTTP/1.0 {code}\r\nContent-Type: application/json\r\n"
                f"Cache-Control: no-store\r\nContent-Length: {len(body)}\r\n\r\n".encode("ascii")
                + body
            )
            await writer.drain()
        except Exception:
            pass
        finally:
            try:
                writer.close()
            except Exception:
                pass
