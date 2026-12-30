"""Phase 05.8-H.2 unit tests for the deployable worker package (no database, no network)."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

import pytest

from cloud_recommender.services.databricks.databricks_ingestion_adapter import IngestionHttpError
from cloud_recommender.services.databricks.ingestion_queue_service import ClaimedJob, StreamType
from cloud_recommender.workers.config import FinopsWorkerSettings
from cloud_recommender.workers.handlers import (
    PROVIDER_MODE_DATABRICKS,
    PROVIDER_MODE_FAKE,
    DatabricksBillingUsageFetcher,
    build_databricks_job_handler,
    resolve_provider_mode,
    select_streams,
)
from cloud_recommender.workers.health import HealthServer, WorkerHealth, sanitize


def test_settings_env_parsing_defaults_and_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINOPS_WORKER_TICK_INTERVAL_SECONDS", "2.5")
    monkeypatch.setenv("FINOPS_WORKER_CONCURRENCY", "3")
    monkeypatch.setenv("FINOPS_WORKER_HEALTH_PORT", "8901")
    s = FinopsWorkerSettings()
    assert (s.tick_interval_seconds, s.concurrency, s.health_port) == (2.5, 3, 8901)
    assert s.scheduler_enabled and s.recover_leases_on_start and s.health_host == "127.0.0.1"
    assert s.effective_stale_after() == pytest.approx(2.5 * 3 + 30)
    assert s.resolved_worker_id(42).startswith("finops-worker-")
    monkeypatch.setenv("FINOPS_WORKER_WORKER_ID", "bad id;drop")
    with pytest.raises(ValueError):
        FinopsWorkerSettings()
    monkeypatch.setenv("FINOPS_WORKER_WORKER_ID", "w-1")
    monkeypatch.setenv("FINOPS_WORKER_TICK_INTERVAL_SECONDS", "0")
    with pytest.raises(ValueError):
        FinopsWorkerSettings()


def test_sanitize_strips_dsn_credentials_and_tokens() -> None:
    # The PAT-shaped token is assembled from parts so no `dapi<hex>` literal appears in source
    # (secret-scanning push protection); sanitize() still receives the full token at runtime.
    pat = "dapi" + "0123456789abcdef" * 2
    raw = (
        "connect failed postgresql+asyncpg://svc_login:S3cr3t!@db.internal:5432/x "
        f"password=hunter2 token: abc123 {pat}"
    )
    out = sanitize(raw)
    for secret in ("svc_login", "S3cr3t", "hunter2", "abc123", "0123456789abcdef0123"):
        assert secret not in out
    assert "postgresql+asyncpg://***@db.internal" in out


def test_provider_mode_is_never_fake_in_production() -> None:
    on = {"FINOPS_FAKE_PROVIDER_ENABLED": "1"}
    assert resolve_provider_mode({**on, "APP_ENV": "production"}) == PROVIDER_MODE_DATABRICKS
    assert resolve_provider_mode({**on, "APP_ENV": "staging"}) == PROVIDER_MODE_DATABRICKS
    assert resolve_provider_mode({**on, "APP_ENV": "testing"}) == PROVIDER_MODE_FAKE
    assert resolve_provider_mode({"APP_ENV": "testing"}) == PROVIDER_MODE_DATABRICKS


def test_stream_selection_requires_sql_approval_for_usage() -> None:
    assert select_streams({}, PROVIDER_MODE_DATABRICKS) == ([], False)
    assert select_streams({"sql_ingestion_approved": "true"}, PROVIDER_MODE_DATABRICKS) == (
        [],
        False,
    )
    assert select_streams({"sql_ingestion_approved": True}, PROVIDER_MODE_DATABRICKS) == (
        [StreamType.DATABRICKS_USAGE],
        True,
    )
    # Real mode never schedules streams that have no unattended fetcher.
    assert select_streams(
        {"worker_streams": ["ai_metrics", "inventory"], "sql_ingestion_approved": True},
        PROVIDER_MODE_DATABRICKS,
    ) == ([], True)
    assert select_streams({}, PROVIDER_MODE_FAKE) == ([StreamType.AI_METRICS], False)
    assert select_streams({"worker_streams": ["job_runs", "nope"]}, PROVIDER_MODE_FAKE)[0] == [
        StreamType.JOB_RUNS
    ]


def _claimed(stream: str = "databricks_usage") -> ClaimedJob:
    return ClaimedJob(
        job_id=uuid.uuid4(),
        tenant_id="t-1",
        connection_id=str(uuid.uuid4()),
        workspace_id="1234567890",
        stream=stream,
        claimed_generation=1,
        lease_owner="w",
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=1),
    )


class _StubSql:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.calls: list[dict[str, Any]] = []

    def execute_read_only_statement(self, sql: str, **kw: Any) -> list[dict[str, Any]]:
        self.calls.append({"sql": sql, **kw})
        return self.rows


_ROW = {
    "record_id": "r-1",
    "workspace_id": "1234567890",
    "account_id": "acc",
    "sku_name": "PREMIUM_JOBS_COMPUTE",
    "cloud": "AZURE",
    "usage_start_time": "2026-12-01T00:00:00Z",
    "usage_end_time": "2026-12-01T01:00:00Z",
    "usage_date": "2026-12-01",
    "usage_unit": "DBU",
    "usage_quantity": "1.5",
    "record_type": "ORIGINAL",
}


def _window() -> dict[str, Any]:
    end = datetime(2026, 12, 2, tzinfo=UTC)
    return {
        "connection_id": "c",
        "workspace_id": "1234567890",
        "window_start": end - timedelta(days=1),
        "window_end": end,
        "cursor": None,
    }


def test_fetcher_without_approval_fails_fast_403_and_sends_no_sql() -> None:
    sql = _StubSql([_ROW])
    fetcher = DatabricksBillingUsageFetcher(sql)
    with pytest.raises(IngestionHttpError) as err:
        asyncio.run(fetcher.fetch_page(**_window()))
    assert err.value.status_code == 403 and "SQL_APPROVAL_REQUIRED" in str(err.value)
    assert sql.calls == []


def test_fetcher_with_approval_maps_rows_and_refuses_truncation() -> None:
    async def approve(_c: Any, _sql: str, start: str, end: str) -> str:
        assert (start, end) == ("2026-12-01", "2026-12-02")
        return "signed-token"

    sql = _StubSql([_ROW])
    page = asyncio.run(
        DatabricksBillingUsageFetcher(sql, approval_token_provider=approve).fetch_page(**_window())
    )
    assert [r.record_id for r in page.records] == ["r-1"] and page.next_cursor is None
    assert sql.calls[0]["approval_token"] == "signed-token" and sql.calls[0]["is_approved"] is True
    assert "system.billing.usage" in sql.calls[0]["sql"]

    full = _StubSql([_ROW, {**_ROW, "record_id": "r-2"}])
    with pytest.raises(IngestionHttpError) as err:
        asyncio.run(
            DatabricksBillingUsageFetcher(
                full, approval_token_provider=approve, row_limit=2
            ).fetch_page(**_window())
        )
    assert err.value.status_code == 413


def test_real_handler_refuses_streams_without_unattended_fetcher() -> None:
    queue = MagicMock()
    failed: list[dict[str, Any]] = []

    async def fail_job(_s: Any, _claimed: ClaimedJob, **kw: Any) -> str:
        failed.append(kw)
        return "QUEUED"

    queue.fail_job = fail_job
    adapter = MagicMock()
    handler = build_databricks_job_handler(queue, adapter)
    session = MagicMock()
    session.info = {}
    assert asyncio.run(handler(session, _claimed("ai_metrics"))) == "QUEUED"  # type: ignore[arg-type]
    assert "No unattended provider fetcher" in failed[0]["error_message"]
    adapter.ingest_claimed_job.assert_not_called()


def test_health_freshness_and_http_probe() -> None:
    h = WorkerHealth(worker_id="w", provider_mode="fake", stale_after_seconds=5)
    assert not h.healthy()  # still starting
    h.status = "running"
    h.last_tick_at = datetime.now(UTC)
    assert h.healthy()
    h.last_tick_at = datetime.now(UTC) - timedelta(seconds=30)
    assert not h.healthy()

    async def probe() -> list[tuple[int, dict[str, Any]]]:
        server = HealthServer(h, "127.0.0.1", 0)
        await server.start()
        out = []
        try:
            for path in ("/healthz", "/readyz", "/nope"):
                r, w = await asyncio.open_connection("127.0.0.1", server.bound_port)
                w.write(f"GET {path} HTTP/1.0\r\n\r\n".encode())
                await w.drain()
                data = await r.read()
                w.close()
                head, body = data.split(b"\r\n\r\n", 1)
                out.append((int(head.split()[1]), json.loads(body)))
        finally:
            await server.stop()
        return out

    stale, ready, missing = asyncio.run(probe())
    assert stale[0] == 503 and stale[1]["healthy"] is False and "db_identity" in stale[1]
    assert ready[0] == 503  # ticks == 0
    assert missing[0] == 404
    h.last_tick_at = datetime.now(UTC)
    h.ticks = 1
    fresh, ready2, _ = asyncio.run(probe())
    assert fresh[0] == 200 and ready2[0] == 200


def test_request_stop_is_idempotent_and_second_signal_forces(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from cloud_recommender.workers.finops_worker import FinopsWorkerService

    monkeypatch.setenv("APP_ENV", "testing")
    svc = FinopsWorkerService(
        FinopsWorkerSettings(), session_factory=MagicMock(), provider_mode=PROVIDER_MODE_DATABRICKS
    )
    svc.request_stop("SIGTERM")
    assert svc.health.status == "stopping" and svc._stop.is_set() and not svc._force_stop
    svc.request_stop("SIGTERM")
    assert svc._force_stop


def test_fake_mode_refused_in_production() -> None:
    from cloud_recommender.workers.finops_worker import FinopsWorkerService, StartupValidationError

    svc = FinopsWorkerService(
        FinopsWorkerSettings(),
        session_factory=MagicMock(),
        provider_mode=PROVIDER_MODE_FAKE,
        app_env="production",
    )
    with pytest.raises(StartupValidationError):
        asyncio.run(svc.startup())
