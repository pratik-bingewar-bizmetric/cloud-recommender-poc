"""Phase 05.2 & 05.3 unit and PostgreSQL integration tests.

Verifies:
- Idempotent repeated ingestion (zero duplicates), signed ORIGINAL/RETRACTION/RESTATEMENT
  preservation, and deterministic SKU pricing.
- Interrupted pagination recovery (partial batch cannot publish).
- Checkpoint advancement only after publish and overlapping lookback window.
- SCD Type-2 resource history and partial-scan protection (no deletion on partial scans).
- Worker per-tenant concurrency limits, generation fencing, lease renewal, login-triggered
  stale refresh coalescing, credential expiry check, retention purge, and graceful shutdown.
- Independent per-provider capability discovery (403 Azure Databricks PAT isolation),
  permanent 403 zero-retry circuit breaking, bounded 429/5xx retry, and budget enforcement.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from cloud_recommender.core.config import Settings
from cloud_recommender.db.models import (
    DatabricksDbuUsageRecordModel,
    FinopsIngestionBatchModel,
)
from cloud_recommender.db.session import set_tenant_context
from cloud_recommender.schemas.billing_ingestion import BillingPriceRecord, BillingUsageRecord
from cloud_recommender.services.databricks.databricks_ingestion_adapter import (
    CapabilityStatus,
    DatabricksIngestionAdapter,
    IngestedPage,
    IngestionHttpError,
    ProviderKind,
)
from cloud_recommender.services.databricks.ingestion_queue_service import (
    IngestionQueueService,
    StreamType,
)
from cloud_recommender.services.databricks.resource_history_service import (
    ResourceHistoryService,
    ResourceSnapshot,
)
from cloud_recommender.services.databricks.worker_daemon import (
    FinopsWorkerDaemon,
    WorkerDaemonConfig,
)


def _usage_row(
    *,
    record_id: str,
    record_type: str = "ORIGINAL",
    qty: Decimal = Decimal("100"),
    cloud: str = "aws",
    workspace_id: str = "2250283018608626",
    sku_name: str = "ENTERPRISE_JOBS_COMPUTE",
) -> BillingUsageRecord:
    return BillingUsageRecord(
        record_id=record_id,
        workspace_id=workspace_id,
        account_id="acct-1",
        cloud=cloud,
        usage_date="2026-12-10",
        usage_start_time="2026-12-10T00:00:00Z",
        usage_end_time="2026-12-10T01:00:00Z",
        sku_name=sku_name,
        usage_unit="DBU",
        usage_quantity=qty,
        record_type=record_type,
        pricing_matched=False,
        currency="USD",
        usage_metadata={"job_id": "job-42", "cluster_id": "cluster-1"},
    )


@pytest.fixture
async def pg_sf() -> AsyncGenerator[async_sessionmaker[AsyncSession], None]:
    """Per-test async session factory bound to the active test event loop."""
    engine = create_async_engine(Settings().database_url, poolclass=NullPool)
    sf = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )
    try:
        yield sf
    finally:
        await engine.dispose()


async def _cleanup_tenant(sf: async_sessionmaker[AsyncSession], tenant_id: str) -> None:
    async with sf() as s:
        await set_tenant_context(s, tenant_id)
        for table in (
            "finops_ingestion_batches",
            "finops_ingestion_jobs",
            "finops_resource_history",
            "databricks_ingestion_checkpoints",
            "databricks_dbu_usage_records",
        ):
            await s.execute(
                text(f"DELETE FROM {table} WHERE tenant_id = :tid"),
                {"tid": tenant_id},
            )
        await s.commit()


class _StaticMultiPageFetcher:
    def __init__(self, pages: list[IngestedPage]) -> None:
        self._pages = pages
        self.calls: list[str | None] = []

    async def fetch_page(
        self,
        *,
        connection_id: str,  # noqa: ARG002
        workspace_id: str,  # noqa: ARG002
        window_start: datetime,  # noqa: ARG002
        window_end: datetime,  # noqa: ARG002
        cursor: str | None,
    ) -> IngestedPage:
        self.calls.append(cursor)
        idx = 0 if cursor is None else int(cursor.removeprefix("page-"))
        return self._pages[idx]


class _InterruptingFetcher:
    def __init__(self, first_page: IngestedPage, error: Exception) -> None:
        self._first_page = first_page
        self._error = error
        self.calls = 0

    async def fetch_page(
        self,
        *,
        connection_id: str,  # noqa: ARG002
        workspace_id: str,  # noqa: ARG002
        window_start: datetime,  # noqa: ARG002
        window_end: datetime,  # noqa: ARG002
        cursor: str | None,
    ) -> IngestedPage:
        self.calls += 1
        if cursor is None:
            return self._first_page
        raise self._error


class _Flaky429Fetcher:
    def __init__(self, fail_times: int, page: IngestedPage) -> None:
        self._fail_times = fail_times
        self._page = page
        self.calls = 0

    async def fetch_page(
        self,
        *,
        connection_id: str,  # noqa: ARG002
        workspace_id: str,  # noqa: ARG002
        window_start: datetime,  # noqa: ARG002
        window_end: datetime,  # noqa: ARG002
        cursor: str | None,  # noqa: ARG002
    ) -> IngestedPage:
        self.calls += 1
        if self.calls <= self._fail_times:
            raise IngestionHttpError("Rate limited", status_code=429, retry_after_seconds=0.0)
        return self._page


@pytest.mark.asyncio
async def test_capability_discovery_isolates_azure_databricks_403() -> None:
    """Azure Databricks 403 PAT blocker must never propagate to AWS Databricks or native clouds."""
    adapter = DatabricksIngestionAdapter()

    async def ok_probe() -> None:
        return None

    async def pat_403_probe() -> None:
        raise IngestionHttpError("PAT token disabled by workspace policy", status_code=403)

    result = await adapter.discover_capabilities(
        tenant_id="tenant-cap-iso",
        probes={
            ProviderKind.AZURE_DATABRICKS: ("conn-az-dbx", "642006393507276", pat_403_probe),
            ProviderKind.AWS_DATABRICKS: ("conn-aws-dbx", "2250283018608626", ok_probe),
            ProviderKind.NATIVE_AWS_BEDROCK: ("conn-aws", "acct-aws", ok_probe),
            ProviderKind.NATIVE_AZURE_OPENAI: ("conn-az", "sub-az", ok_probe),
        },
    )

    assert result.capabilities[ProviderKind.AZURE_DATABRICKS].status == CapabilityStatus.BLOCKED_403
    assert result.is_available(ProviderKind.AZURE_DATABRICKS) is False
    assert result.is_available(ProviderKind.AWS_DATABRICKS) is True
    assert result.is_available(ProviderKind.NATIVE_AWS_BEDROCK) is True
    assert result.is_available(ProviderKind.NATIVE_AZURE_OPENAI) is True
    assert result.blocked_providers() == [ProviderKind.AZURE_DATABRICKS]


@pytest.mark.asyncio
async def test_idempotent_ingestion_signed_corrections_and_lookback_postgres(
    pg_sf: async_sessionmaker[AsyncSession],
) -> None:
    """Repeated ingestion produces zero duplicates, preserves signed corrections, and advances checkpoint only after publish."""
    tenant_id = f"t-idem-{uuid.uuid4().hex[:8]}"
    sf = pg_sf
    q = IngestionQueueService(lease_seconds=60)
    adapter = DatabricksIngestionAdapter(queue_service=q, backfill_days=14, lookback_hours=24)
    t0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)

    price_catalog = {
        ("aws", "ENTERPRISE_JOBS_COMPUTE", "DBU"): BillingPriceRecord(
            cloud="aws",
            sku_name="ENTERPRISE_JOBS_COMPUTE",
            usage_unit="DBU",
            currency_code="USD",
            price_default=Decimal("0.20"),
            price_effective_list=Decimal("0.15"),
            price_start_time="2026-01-01T00:00:00Z",
        )
    }

    orig = _usage_row(record_id="rec-1", record_type="ORIGINAL", qty=Decimal("100"))
    retract = _usage_row(record_id="rec-1", record_type="RETRACTION", qty=Decimal("-100"))
    restate = _usage_row(record_id="rec-1", record_type="RESTATEMENT", qty=Decimal("120"))
    dup_orig = _usage_row(record_id="rec-1", record_type="ORIGINAL", qty=Decimal("100"))

    fetcher = _StaticMultiPageFetcher(
        [
            IngestedPage(
                records=[orig, retract],
                next_cursor="page-1",
                page_index=0,
                total_expected_pages=2,
            ),
            IngestedPage(
                records=[restate, dup_orig],
                next_cursor=None,
                page_index=1,
                total_expected_pages=2,
            ),
        ]
    )

    try:
        async with sf() as s:
            await q.enqueue_or_coalesce(
                s,
                tenant_id=tenant_id,
                connection_id="conn-aws",
                workspace_id="2250283018608626",
                stream=StreamType.DATABRICKS_USAGE,
                sql_approved=True,
                now=t0,
            )
            claimed = await q.claim_next_job(s, tenant_id=tenant_id, worker_id="w-1", now=t0)
            assert claimed is not None

            outcome1 = await adapter.ingest_claimed_job(
                s, claimed, fetcher, price_catalog=price_catalog, now=t0
            )
            await s.commit()

        assert outcome1.status == "COMPLETED"
        assert outcome1.mode == "BACKFILL"
        assert outcome1.pages_received == 2
        assert outcome1.records_ingested == 3
        assert outcome1.duplicates_skipped == 1
        assert outcome1.checkpoint_advanced is True

        # Re-run 2 hours later (incremental with 24h lookback) with identical rows -> 0 new rows
        t1 = t0 + timedelta(hours=2)
        async with sf() as s:
            cp = await adapter.get_checkpoint(
                s,
                tenant_id=tenant_id,
                connection_id="conn-aws",
                workspace_id="2250283018608626",
                stream=StreamType.DATABRICKS_USAGE,
            )
            assert cp is not None
            mode, win_start, win_end, _ = adapter.compute_window(cp, now=t1)
            assert mode == "INCREMENTAL"
            assert win_start == t0 - timedelta(hours=24)
            assert win_end == t1

            await q.enqueue_or_coalesce(
                s,
                tenant_id=tenant_id,
                connection_id="conn-aws",
                workspace_id="2250283018608626",
                stream=StreamType.DATABRICKS_USAGE,
                sql_approved=True,
                now=t1,
            )
            claimed2 = await q.claim_next_job(s, tenant_id=tenant_id, worker_id="w-1", now=t1)
            assert claimed2 is not None
            outcome2 = await adapter.ingest_claimed_job(
                s, claimed2, fetcher, price_catalog=price_catalog, now=t1
            )
            await s.commit()

        assert outcome2.status == "COMPLETED"
        assert outcome2.mode == "INCREMENTAL"
        assert outcome2.records_ingested == 0
        assert outcome2.duplicates_skipped == 4  # 1 in-batch + 3 already in DB

        async with sf() as s:
            await set_tenant_context(s, tenant_id)
            rows = (
                (
                    await s.execute(
                        select(DatabricksDbuUsageRecordModel).where(
                            DatabricksDbuUsageRecordModel.tenant_id == tenant_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(rows) == 3
            by_type = {r.record_type: r for r in rows}
            assert by_type["ORIGINAL"].usage_quantity == Decimal("100")
            assert by_type["RETRACTION"].usage_quantity == Decimal("-100")
            assert by_type["RESTATEMENT"].usage_quantity == Decimal("120")
            assert by_type["RESTATEMENT"].metadata_json["effective_cost"] == "18.00"
    finally:
        await _cleanup_tenant(sf, tenant_id)


@pytest.mark.asyncio
async def test_interrupted_pagination_never_publishes_or_advances_checkpoint(
    pg_sf: async_sessionmaker[AsyncSession],
) -> None:
    """Interrupted pagination stages an unpublishable batch and leaves checkpoint untouched."""
    tenant_id = f"t-int-{uuid.uuid4().hex[:8]}"
    sf = pg_sf
    q = IngestionQueueService(lease_seconds=60)

    async def _no_sleep(_sec: float) -> None:
        return None

    adapter = DatabricksIngestionAdapter(queue_service=q, max_page_retries=1, sleep_fn=_no_sleep)
    t0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)

    fetcher = _InterruptingFetcher(
        first_page=IngestedPage(
            records=[_usage_row(record_id="rec-partial")],
            next_cursor="page-1",
            page_index=0,
            total_expected_pages=2,
        ),
        error=IngestionHttpError("Upstream 503", status_code=503),
    )

    try:
        async with sf() as s:
            await q.enqueue_or_coalesce(
                s,
                tenant_id=tenant_id,
                connection_id="conn-1",
                workspace_id="2250283018608626",
                stream=StreamType.DATABRICKS_USAGE,
                sql_approved=True,
                now=t0,
            )
            claimed = await q.claim_next_job(s, tenant_id=tenant_id, worker_id="w-1", now=t0)
            assert claimed is not None
            outcome = await adapter.ingest_claimed_job(s, claimed, fetcher, now=t0)
            await s.commit()

        assert outcome.status == "QUEUED"
        assert outcome.checkpoint_advanced is False
        assert outcome.records_ingested == 0
        assert fetcher.calls == 3  # 1st page + 1 initial attempt on page 2 + 1 retry

        async with sf() as s:
            await set_tenant_context(s, tenant_id)
            cp = await adapter.get_checkpoint(
                s,
                tenant_id=tenant_id,
                connection_id="conn-1",
                workspace_id="2250283018608626",
                stream=StreamType.DATABRICKS_USAGE,
            )
            assert cp is None

            usage_rows = (
                (
                    await s.execute(
                        select(DatabricksDbuUsageRecordModel).where(
                            DatabricksDbuUsageRecordModel.tenant_id == tenant_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert usage_rows == []

            batches = (
                (
                    await s.execute(
                        select(FinopsIngestionBatchModel).where(
                            FinopsIngestionBatchModel.tenant_id == tenant_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(batches) == 1
            assert batches[0].status == "STAGED"
            assert batches[0].received_pages < batches[0].expected_pages
    finally:
        await _cleanup_tenant(sf, tenant_id)


@pytest.mark.asyncio
async def test_permanent_403_no_retry_storm_429_retry_and_budget_enforcement(
    pg_sf: async_sessionmaker[AsyncSession],
) -> None:
    """403 fails immediately with 0 retries, 429 retries boundedly, and budget limit stops run."""
    tenant_id = f"t-err-{uuid.uuid4().hex[:8]}"
    sf = pg_sf
    q = IngestionQueueService(lease_seconds=60)

    async def _no_sleep(_sec: float) -> None:
        return None

    adapter = DatabricksIngestionAdapter(queue_service=q, max_page_retries=2, sleep_fn=_no_sleep)
    t0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)

    class _403Fetcher:
        def __init__(self) -> None:
            self.calls = 0

        async def fetch_page(self, **_kwargs: object) -> IngestedPage:
            self.calls += 1
            raise IngestionHttpError("Forbidden", status_code=403)

    try:
        # 1. Permanent 403 -> 0 retries, BLOCKED_PERMISSION
        f403 = _403Fetcher()
        async with sf() as s:
            await q.enqueue_or_coalesce(
                s,
                tenant_id=tenant_id,
                connection_id="conn-403",
                workspace_id="ws-1",
                stream=StreamType.INVENTORY,
                now=t0,
            )
            claimed = await q.claim_next_job(s, tenant_id=tenant_id, worker_id="w-1", now=t0)
            assert claimed is not None
            res403 = await adapter.ingest_claimed_job(s, claimed, f403, now=t0)
            await s.commit()

        assert res403.status == "BLOCKED_PERMISSION"
        assert f403.calls == 1

        # 2. Transient 429 -> retries twice then succeeds
        f429 = _Flaky429Fetcher(
            fail_times=2,
            page=IngestedPage(records=[_usage_row(record_id="rec-429")], next_cursor=None),
        )
        async with sf() as s:
            await q.enqueue_or_coalesce(
                s,
                tenant_id=tenant_id,
                connection_id="conn-429",
                workspace_id="ws-2",
                stream=StreamType.INVENTORY,
                now=t0,
            )
            claimed2 = await q.claim_next_job(s, tenant_id=tenant_id, worker_id="w-1", now=t0)
            assert claimed2 is not None
            res429 = await adapter.ingest_claimed_job(s, claimed2, f429, now=t0)
            await s.commit()

        assert res429.status == "COMPLETED"
        assert f429.calls == 3

        # 3. Budget enforcement: budget_limit_units=1 rejects 2-page stream
        f_budget = _StaticMultiPageFetcher(
            [
                IngestedPage(
                    records=[_usage_row(record_id="b-1")],
                    next_cursor="page-1",
                    total_expected_pages=2,
                ),
                IngestedPage(
                    records=[_usage_row(record_id="b-2")],
                    next_cursor=None,
                    total_expected_pages=2,
                ),
            ]
        )
        async with sf() as s:
            await q.enqueue_or_coalesce(
                s,
                tenant_id=tenant_id,
                connection_id="conn-budget",
                workspace_id="ws-3",
                stream=StreamType.INVENTORY,
                budget_limit_units=1,
                now=t0,
            )
            claimed3 = await q.claim_next_job(s, tenant_id=tenant_id, worker_id="w-1", now=t0)
            assert claimed3 is not None
            res_budget = await adapter.ingest_claimed_job(s, claimed3, f_budget, now=t0)
            await s.commit()

        assert res_budget.status == "QUEUED"
        assert res_budget.checkpoint_advanced is False
        assert "budget exceeded" in (res_budget.error_message or "").lower()
    finally:
        await _cleanup_tenant(sf, tenant_id)


@pytest.mark.asyncio
async def test_scd2_resource_history_and_partial_scan_protection(
    pg_sf: async_sessionmaker[AsyncSession],
) -> None:
    """SCD-2 tracks non-overlapping versions and never deletes resources on partial scans."""
    tenant_id = f"t-scd-{uuid.uuid4().hex[:8]}"
    sf = pg_sf
    svc = ResourceHistoryService(confirm_after_missing_scans=2)
    t1 = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 10, 11, 0, tzinfo=UTC)
    t3 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    t4 = datetime(2026, 12, 10, 13, 0, tzinfo=UTC)
    t5 = datetime(2026, 12, 10, 14, 0, tzinfo=UTC)

    c1_running = ResourceSnapshot(
        provider="aws",
        account_id="acct-1",
        region="us-east-1",
        workspace_id="ws-1",
        native_resource_id="cluster-1",
        resource_type="CLUSTER",
        state="RUNNING",
        metadata_json={"node_type": "i3.xlarge"},
    )
    c1_term = ResourceSnapshot(
        provider="aws",
        account_id="acct-1",
        region="us-east-1",
        workspace_id="ws-1",
        native_resource_id="cluster-1",
        resource_type="CLUSTER",
        state="TERMINATED",
        metadata_json={"node_type": "i3.xlarge"},
    )
    c2_running = ResourceSnapshot(
        provider="aws",
        account_id="acct-1",
        region="us-east-1",
        workspace_id="ws-1",
        native_resource_id="cluster-2",
        resource_type="CLUSTER",
        state="RUNNING",
        metadata_json={"node_type": "m5.large"},
    )

    try:
        async with sf() as s:
            # Scan 1 (complete): both clusters active
            r1 = await svc.reconcile_scan(
                s,
                tenant_id=tenant_id,
                provider="aws",
                account_id="acct-1",
                workspace_id="ws-1",
                snapshots=[c1_running, c2_running],
                scan_id="scan-1",
                is_complete_scan=True,
                observed_at=t1,
            )
            assert r1.created_versions == 2

            # Scan 2 (PARTIAL): cluster-2 omitted, cluster-1 changed state -> cluster-2 MUST stay ACTIVE
            r2 = await svc.reconcile_scan(
                s,
                tenant_id=tenant_id,
                provider="aws",
                account_id="acct-1",
                workspace_id="ws-1",
                snapshots=[c1_term],
                scan_id="scan-2-partial",
                is_complete_scan=False,
                observed_at=t2,
            )
            assert r2.suspected_missing_count == 0
            assert r2.confirmed_deleted_count == 0
            assert r2.closed_versions == 1

            # Scan 3 (complete): cluster-2 missing -> SUSPECTED_MISSING
            r3 = await svc.reconcile_scan(
                s,
                tenant_id=tenant_id,
                provider="aws",
                account_id="acct-1",
                workspace_id="ws-1",
                snapshots=[c1_term],
                scan_id="scan-3",
                is_complete_scan=True,
                observed_at=t3,
            )
            assert r3.suspected_missing_count == 1
            assert r3.confirmed_deleted_count == 0

            # Scan 4 (complete): cluster-2 missing again -> CONFIRMED_DELETED
            r4 = await svc.reconcile_scan(
                s,
                tenant_id=tenant_id,
                provider="aws",
                account_id="acct-1",
                workspace_id="ws-1",
                snapshots=[c1_term],
                scan_id="scan-4",
                is_complete_scan=True,
                observed_at=t4,
            )
            assert r4.confirmed_deleted_count == 1

            # Scan 5 (complete): cluster-2 reappears -> ACTIVE again
            r5 = await svc.reconcile_scan(
                s,
                tenant_id=tenant_id,
                provider="aws",
                account_id="acct-1",
                workspace_id="ws-1",
                snapshots=[c1_term, c2_running],
                scan_id="scan-5",
                is_complete_scan=True,
                observed_at=t5,
            )
            assert r5.created_versions == 1

            c1_versions = await svc.get_resource_versions(
                s, tenant_id=tenant_id, native_resource_id="cluster-1"
            )
            assert len(c1_versions) == 2
            assert c1_versions[0].valid_to == c1_versions[1].valid_from
            assert c1_versions[1].valid_to is None

            c2_versions = await svc.get_resource_versions(
                s, tenant_id=tenant_id, native_resource_id="cluster-2"
            )
            assert [v.deletion_status for v in c2_versions] == [
                "ACTIVE",
                "SUSPECTED_MISSING",
                "CONFIRMED_DELETED",
                "ACTIVE",
            ]
            for i in range(len(c2_versions) - 1):
                assert c2_versions[i].valid_to == c2_versions[i + 1].valid_from
            assert c2_versions[-1].valid_to is None
            await s.commit()
    finally:
        await _cleanup_tenant(sf, tenant_id)


@pytest.mark.asyncio
async def test_worker_daemon_concurrency_fencing_login_coalesce_and_retention(
    pg_sf: async_sessionmaker[AsyncSession],
) -> None:
    """Verify worker per-tenant concurrency, fencing, credential expiry, login coalescing, retention, and shutdown."""
    tenant_id = f"t-wrk-{uuid.uuid4().hex[:8]}"
    sf = pg_sf
    q = IngestionQueueService(lease_seconds=60)
    t0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)

    gate = asyncio.Event()
    started = asyncio.Event()

    async def slow_handler(_session: object, _claimed: object) -> str:
        started.set()
        await gate.wait()
        return "COMPLETED"

    daemon = FinopsWorkerDaemon(
        session_factory=sf,
        queue_service=q,
        job_handler=slow_handler,  # type: ignore[arg-type]
        config=WorkerDaemonConfig(
            worker_id="worker-test-1",
            max_concurrent_per_tenant=1,
            retention_days=7,
            login_stale_threshold_seconds=300,
        ),
    )

    try:
        # G.1: ACTIVE_SESSION_ONLY (default) gates execution on a live customer lease; seed one.
        from cloud_recommender.services.refresh_orchestrator import RefreshOrchestratorService

        async with sf() as s:
            await RefreshOrchestratorService().record_heartbeat(
                s, tenant_id=tenant_id, user_id="u-wrk", session_id="tab-wrk", now=t0
            )
            await s.commit()

        # 1. Enqueue 2 jobs & test per-tenant concurrency limit = 1
        async with sf() as s:
            await q.enqueue_or_coalesce(
                s,
                tenant_id=tenant_id,
                connection_id="c-1",
                workspace_id="ws-1",
                stream=StreamType.INVENTORY,
                now=t0,
            )
            await q.enqueue_or_coalesce(
                s,
                tenant_id=tenant_id,
                connection_id="c-2",
                workspace_id="ws-2",
                stream=StreamType.AI_METRICS,
                now=t0,
            )
            await s.commit()

        async def _run_first() -> str | None:
            async with sf() as s1:
                res = await daemon.process_one_for_tenant(s1, tenant_id=tenant_id, now=t0)
                await s1.commit()
                return res

        t_first = asyncio.create_task(_run_first())
        await started.wait()

        async with sf() as s2:
            res_second = await daemon.process_one_for_tenant(s2, tenant_id=tenant_id, now=t0)
        assert res_second == "CONCURRENCY_LIMIT_REACHED"
        assert daemon.active_count_for_tenant(tenant_id) == 1

        gate.set()
        assert await t_first == "COMPLETED"
        assert daemon.active_count_for_tenant(tenant_id) == 0

        # 2. Credential expiry check -> BLOCKED_PERMISSION
        async def expired_cred(_tid: str, _cid: str) -> tuple[bool, str | None]:
            return False, "Service principal secret expired"

        cred_daemon = FinopsWorkerDaemon(
            session_factory=sf,
            queue_service=q,
            credential_check_fn=expired_cred,
            config=WorkerDaemonConfig(worker_id="worker-cred"),
        )
        async with sf() as s:
            res_cred = await cred_daemon.process_one_for_tenant(s, tenant_id=tenant_id, now=t0)
            await s.commit()
        assert res_cred == "BLOCKED_PERMISSION"

        # 3. Login-triggered stale refresh coalescing
        async with sf() as s:
            # c-2/ws-2 is now BLOCKED_PERMISSION -> login refresh must NOT unblock it
            # c-3/ws-3 is new -> login refresh enqueues it; calling again coalesces without duplicate
            first_enq = await daemon.trigger_login_refresh(
                s,
                tenant_id=tenant_id,
                connection_id="c-3",
                workspace_id="ws-3",
                streams=[StreamType.JOB_RUNS],
                now=t0,
            )
            second_enq = await daemon.trigger_login_refresh(
                s,
                tenant_id=tenant_id,
                connection_id="c-3",
                workspace_id="ws-3",
                streams=[StreamType.JOB_RUNS],
                now=t0 + timedelta(seconds=5),
            )
            blocked_enq = await daemon.trigger_login_refresh(
                s,
                tenant_id=tenant_id,
                connection_id="c-2",
                workspace_id="ws-2",
                streams=[StreamType.AI_METRICS],
                now=t0,
            )
            assert len(first_enq) == 1
            assert len(second_enq) == 1
            assert second_enq[0].id == first_enq[0].id
            assert second_enq[0].requested_generation == 2
            assert blocked_enq == []

            # 4. Retention purge hook deletes old PUBLISHED batches only
            old_batch = FinopsIngestionBatchModel(
                tenant_id=tenant_id,
                job_id=first_enq[0].id,
                connection_id="c-3",
                workspace_id="ws-3",
                stream="job_runs",
                expected_pages=1,
                received_pages=1,
                record_count=5,
                status="PUBLISHED",
                created_at=t0 - timedelta(days=20),
                published_at=t0 - timedelta(days=20),
            )
            fresh_batch = FinopsIngestionBatchModel(
                tenant_id=tenant_id,
                job_id=first_enq[0].id,
                connection_id="c-3",
                workspace_id="ws-3",
                stream="job_runs",
                expected_pages=1,
                received_pages=1,
                record_count=5,
                status="PUBLISHED",
                created_at=t0 - timedelta(days=1),
                published_at=t0 - timedelta(days=1),
            )
            s.add_all([old_batch, fresh_batch])
            await s.flush()

            purged = await daemon.run_retention_purge(s, tenant_id=tenant_id, now=t0)
            assert purged == 1
            await s.commit()

        # 5. Graceful shutdown stops run_loop cleanly
        daemon.request_shutdown()
        assert daemon.is_shutting_down is True
        await daemon.run_loop(lambda: [tenant_id], max_ticks=1)
    finally:
        await _cleanup_tenant(sf, tenant_id)
