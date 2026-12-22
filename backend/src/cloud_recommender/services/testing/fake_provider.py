"""Instrumented fake provider job handler for isolated acceptance runs (Phase 05.8-H.1).

Disabled by default. ``build_fake_provider_handler`` refuses to activate unless
``FINOPS_FAKE_PROVIDER_ENABLED=1`` is set explicitly AND ``APP_ENV`` is ``testing`` or
``development``. It never touches a network or a cloud SDK: each "provider call" is appended
as one JSON line (tenant, connection, stream, generation, timestamp) to the file named by
``FINOPS_FAKE_PROVIDER_LOG`` so a test harness can count calls per tenant. The job is then
staged and published through the real ``IngestionQueueService`` (fencing + manifest checks).
"""

from __future__ import annotations

import json
import os
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.services.databricks.ingestion_queue_service import (
    ClaimedJob,
    IngestionQueueService,
)

_ALLOWED_ENVS = ("testing", "development")
_WRITE_LOCK = threading.Lock()


class FakeProviderDisabledError(RuntimeError):
    """Raised when the fake provider is requested outside an explicit test opt-in."""


def fake_provider_enabled(environ: dict[str, str] | None = None) -> bool:
    env = os.environ if environ is None else environ
    if env.get("FINOPS_FAKE_PROVIDER_ENABLED", "").strip() != "1":
        return False
    return env.get("APP_ENV", "").strip().lower() in _ALLOWED_ENVS


def build_fake_provider_handler(
    queue_service: IngestionQueueService,
    *,
    log_path: str | None = None,
    environ: dict[str, str] | None = None,
) -> Any:
    """Return a worker ``JobHandler`` that records calls instead of contacting a provider."""
    env = os.environ if environ is None else environ
    if env.get("APP_ENV", "").strip().lower() == "production":
        raise FakeProviderDisabledError("Fake provider can never be used when APP_ENV=production.")
    if not fake_provider_enabled(env):  # type: ignore[arg-type]
        raise FakeProviderDisabledError(
            "Fake provider is disabled (set FINOPS_FAKE_PROVIDER_ENABLED=1 with APP_ENV=testing)."
        )
    target = Path(
        log_path or env.get("FINOPS_FAKE_PROVIDER_LOG", "") or "fake_provider_calls.jsonl"
    )
    target.parent.mkdir(parents=True, exist_ok=True)

    async def _handler(session: AsyncSession, claimed: ClaimedJob) -> str:
        now = datetime.now(UTC)
        rec = {
            "ts": now.isoformat(),
            "tenant_id": claimed.tenant_id,
            "connection_id": claimed.connection_id,
            "workspace_id": claimed.workspace_id,
            "stream": str(claimed.stream),
            "job_id": str(claimed.job_id),
            "claimed_generation": claimed.claimed_generation,
            "worker_id": claimed.lease_owner,
            "pid": os.getpid(),
        }
        with _WRITE_LOCK, target.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
        batch = await queue_service.stage_batch(
            session,
            claimed,
            expected_pages=1,
            received_pages=1,
            record_count=1,
            checksum=f"fake-{claimed.job_id}-{claimed.claimed_generation}",
            now=now,
        )
        return await queue_service.publish_and_complete(session, claimed, batch, now=now)

    return _handler
