"""Phase 05.7 & 05.8 Verification: Export Reconciliation, PostgreSQL RLS, Concurrency, and Benchmarks.

Covers:
1. Export parity (CSV, Excel XML, FOCUS 1.5 JSON/CSV) against FinOpsAnalyticsService
   and persisted 80,475-row PostgreSQL dataset totals.
2. Real PostgreSQL RLS enforcement using non-superuser, non-BYPASSRLS role
   ``finops_app_runtime`` (``SET LOCAL ROLE finops_app_runtime`` + ``set_tenant_context``),
   verifying cross-tenant SELECT/INSERT/UPDATE isolation and connection-pool reset.
3. Worker concurrency (``asyncio.gather`` with 2 workers using ``FOR UPDATE SKIP LOCKED``)
   and lease expiration / stale-worker fencing.
4. Queue throughput & dashboard latency benchmark (p95 < 2.0s on persisted 80,475-row dataset).
"""

from __future__ import annotations

import asyncio
import json
import math
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.db.models import BillingUsageRecordModel
from cloud_recommender.db.session import RlsSession, set_tenant_context
from cloud_recommender.schemas.billing_ingestion import BillingUsageRecord
from cloud_recommender.schemas.finops import FINOPS_CONTRACT_VERSION
from cloud_recommender.services.databricks.billing_ingestion_service import (
    BillingIngestionService,
)
from cloud_recommender.services.databricks.billing_sql import CostBasis, MatchStatus
from cloud_recommender.services.databricks.export_reconciliation import (
    ExportFormat,
    FinOpsExportReconciliationService,
    verify_export_numeric_parity,
)
from cloud_recommender.services.databricks.financial_calculations import aggregate_billing_rows
from cloud_recommender.services.databricks.finops_analytics_service import FinOpsAnalyticsService
from cloud_recommender.services.databricks.ingestion_queue_service import (
    IngestionQueueService,
    StreamType,
)
from cloud_recommender.services.databricks.workspace_service import DatabricksWorkspaceService


def _test_settings() -> Settings:
    return Settings(
        app_env="testing",
        databricks_auth_type="mock",
        databricks_dev_workspace_id="642006393507276",
    )


def _new_session_factory() -> tuple[Any, async_sessionmaker[Any]]:
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_size=4, max_overflow=4)
    return engine, async_sessionmaker(engine, expire_on_commit=False, sync_session_class=RlsSession)


async def _load_persisted_billing_rows() -> list[BillingUsageRecord]:
    """Load persisted rows from PostgreSQL billing_usage_records for parity & benchmark tests."""
    engine, sf = _new_session_factory()
    try:
        async with sf() as session:
            await set_tenant_context(session, "default")
            res = await session.execute(
                text(
                    """
                    SELECT record_id, workspace_id, account_id, sku_name, cloud,
                           usage_start_time, usage_end_time, usage_date, usage_unit,
                           usage_quantity, record_type, ingestion_date, billing_origin_product,
                           product_features_json, usage_metadata_json, custom_tags_json,
                           effective_cost, pricing_matched, currency, price_tier,
                           cost_basis, match_status, resource_type, resource_id, source_row_hash
                    FROM billing_usage_records
                    """
                )
            )
            rows: list[BillingUsageRecord] = []
            for m in res.mappings().all():
                rows.append(
                    BillingUsageRecord(
                        record_id=m["record_id"],
                        workspace_id=m["workspace_id"],
                        account_id=m["account_id"],
                        sku_name=m["sku_name"],
                        cloud=m["cloud"],
                        usage_start_time=m["usage_start_time"].isoformat(),
                        usage_end_time=m["usage_end_time"].isoformat(),
                        usage_date=m["usage_date"],
                        usage_unit=m["usage_unit"],
                        usage_quantity=m["usage_quantity"],
                        record_type=m["record_type"],
                        ingestion_date=m["ingestion_date"],
                        billing_origin_product=m["billing_origin_product"],
                        product_features=m["product_features_json"] or {},
                        usage_metadata=m["usage_metadata_json"] or {},
                        custom_tags=m["custom_tags_json"] or {},
                        effective_cost=m["effective_cost"],
                        pricing_matched=m["pricing_matched"],
                        currency=m["currency"],
                        price_tier=m["price_tier"],
                        cost_basis=CostBasis(m["cost_basis"])
                        if m["cost_basis"]
                        else CostBasis.METERED_USAGE,
                        match_status=MatchStatus(m["match_status"])
                        if m["match_status"]
                        else MatchStatus.NO_PRICE,
                        resource_type=m["resource_type"],
                        resource_id=m["resource_id"],
                        source_row_hash=m["source_row_hash"],
                    )
                )
            return rows
    finally:
        await engine.dispose()


def _make_analytics_service(rows: list[BillingUsageRecord]) -> FinOpsAnalyticsService:
    cfg = _test_settings()
    ws_svc = DatabricksWorkspaceService(settings=cfg)
    billing_svc = BillingIngestionService(settings=cfg, workspace_service=ws_svc)
    for r in rows:
        billing_svc._usage_store[r.record_id] = r
    return FinOpsAnalyticsService(workspace_service=ws_svc, billing_service=billing_svc)


# ---------------------------------------------------------------------------
# Phase 05.7: Export Reconciliation & Parity Tests
# ---------------------------------------------------------------------------


@pytest.mark.live("RUN_LIVE_DB_TESTS")
@pytest.mark.asyncio
async def test_phase_05_7_export_parity_against_persisted_80475_rows() -> None:
    """Verify CSV, Excel XML, FOCUS 1.5 JSON/CSV parity with FinOpsAnalyticsService on 80,475 rows."""
    all_rows = await _load_persisted_billing_rows()
    assert len(all_rows) >= 80475, f"Expected >= 80,475 persisted rows, got {len(all_rows)}"

    analytics = _make_analytics_service(all_rows)
    exporter = FinOpsExportReconciliationService()

    # Check workspace 642006393507276 (Azure) over period='all'
    ws_id = "642006393507276"
    ws_rows = [r for r in all_rows if r.workspace_id == ws_id]
    assert len(ws_rows) > 0

    ce_resp = analytics.get_cost_explorer(
        connection_id="databricks-azure-dev",
        workspace_id=ws_id,
        period="all",
    )
    eo_resp = analytics.get_executive_overview(
        connection_id="databricks-azure-dev",
        workspace_id=ws_id,
        period="all",
    )

    canonical_agg = aggregate_billing_rows(ws_rows, owner_fn=analytics._owner_of)
    expected_rounded_cost = (
        round(float(canonical_agg.total_cost), 2) if canonical_agg.total_cost is not None else None
    )
    assert ce_resp.kpis["gross_consumption"].value == expected_rounded_cost
    assert eo_resp.kpis["total_spend"].value == expected_rounded_cost

    # Export in all 4 formats and verify metadata + exact Decimal parity
    for fmt in (
        ExportFormat.CSV,
        ExportFormat.EXCEL,
        ExportFormat.FOCUS_JSON,
        ExportFormat.FOCUS_CSV,
    ):
        bundle = exporter.generate_export(
            ws_rows,
            export_format=fmt,
            tenant_id="default",
            workspace_id=ws_id,
            connection_id="databricks-azure-dev",
            period="all",
            owner_fn=analytics._owner_of,
        )
        assert bundle.metadata.calculation_version == FINOPS_CONTRACT_VERSION
        assert bundle.metadata.applied_filters["workspace_id"] == ws_id
        assert bundle.metadata.cost_basis
        assert bundle.metadata.currency == canonical_agg.single_currency
        assert bundle.metadata.data_freshness["record_count"] == len(ws_rows)
        assert bundle.metadata.pricing_coverage["priced_rows"] == canonical_agg.priced_row_count
        assert (
            bundle.metadata.source_lineage["deduplicated_record_count"]
            == canonical_agg.total_row_count
        )
        assert bundle.metadata.totals["total_cost"] == expected_rounded_cost

        verify_export_numeric_parity(
            bundle,
            expected_total_cost=canonical_agg.total_cost,
            expected_total_dbu=canonical_agg.total_dbu,
        )


def test_phase_05_7_focus_15_token_mapping_and_mixed_currency_guard() -> None:
    """Verify FOCUS 1.5 token mapping conformance and mixed-currency withholding in exports."""
    exporter = FinOpsExportReconciliationService()
    token_row = BillingUsageRecord.model_construct(
        record_id="tok-1",
        source_row_hash="tok-1-hash",
        workspace_id="642006393507276",
        account_id="acct-1",
        sku_name="FOUNDATION_MODEL_TOKEN",
        cloud="azure",
        usage_start_time="2026-12-10T00:00:00Z",
        usage_end_time="2026-12-10T01:00:00Z",
        usage_date="2026-12-10",
        usage_unit="TOKENS",
        usage_quantity=Decimal("10000"),
        effective_cost=Decimal("0.0300"),
        pricing_matched=True,
        currency="USD",
        price_tier="sku-price-123",
        cost_basis="INVOICE_RECONCILED",  # type: ignore[arg-type]
        match_status=MatchStatus.MATCHED,
        record_type="ORIGINAL",
        billing_origin_product="FOUNDATION_MODELS",
        usage_metadata={},
        custom_tags={},
        product_features={
            "tokens": 10000,
            "model_id": "llama-3-70b",
            "token_direction": "input",
            "token_cache_action": "miss",
        },
    )
    bundle = exporter.generate_export(
        [token_row],
        export_format=ExportFormat.FOCUS_JSON,
        workspace_id="642006393507276",
    )
    assert bundle.focus_conformance_summary is not None
    assert bundle.focus_conformance_summary["conformant_records"] == 1
    doc = json.loads(bundle.content)
    assert doc["records"][0]["FocusSchemaVersion"] == "1.5"
    assert doc["records"][0]["ConformanceValidated"] is True
    assert doc["records"][0]["SkuPriceDetails"]["TokenDirection"] == "input"
    assert doc["records"][0]["SkuPriceDetails"]["TokenCacheAction"] == "miss"

    # Mixed currency must withhold totals
    eur_row = token_row.model_copy(
        update={"record_id": "tok-eur", "source_row_hash": "tok-eur-hash", "currency": "EUR"}
    )
    mixed_bundle = exporter.generate_export(
        [token_row, eur_row],
        export_format=ExportFormat.CSV,
        workspace_id="642006393507276",
    )
    assert mixed_bundle.metadata.cost_basis == "MIXED_CURRENCY_WITHHELD"
    assert mixed_bundle.metadata.currency is None
    assert mixed_bundle.metadata.totals["total_cost"] is None
    verify_export_numeric_parity(
        mixed_bundle,
        expected_total_cost=None,
        expected_total_dbu=None,
    )


# ---------------------------------------------------------------------------
# Phase 05.8: Real PostgreSQL RLS Verification (non-BYPASSRLS role)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_phase_05_8_postgres_rls_isolation_and_pool_reset() -> None:
    """Verify cross-tenant SELECT/INSERT/UPDATE isolation and pool reset under finops_app_runtime."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_size=1, max_overflow=0)
    sf = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=RlsSession)

    t_a = f"rls-a-{uuid.uuid4().hex[:8]}"
    t_b = f"rls-b-{uuid.uuid4().hex[:8]}"
    rec_a = f"rec-a-{uuid.uuid4().hex[:8]}"
    rec_b = f"rec-b-{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC)

    try:
        # 1. Confirm finops_app_runtime is non-superuser and non-BYPASSRLS
        async with sf() as s:
            role_row = (
                await s.execute(
                    text(
                        "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'finops_app_runtime'"
                    )
                )
            ).fetchone()
            assert role_row is not None, "finops_app_runtime role must exist"
            assert role_row[0] is False and role_row[1] is False

        # 2. Insert tenant_a row under tenant_a context as finops_app_runtime
        async with sf() as s:
            await s.execute(text("SET LOCAL ROLE finops_app_runtime"))
            await set_tenant_context(s, t_a)
            s.add(
                BillingUsageRecordModel(
                    tenant_id=t_a,
                    record_id=rec_a,
                    workspace_id="642006393507276",
                    sku_name="STANDARD_ALL_PURPOSE_COMPUTE",
                    cloud="azure",
                    usage_start_time=now,
                    usage_end_time=now + timedelta(hours=1),
                    usage_date="2026-12-16",
                    usage_unit="DBU",
                    usage_quantity=Decimal("10"),
                    record_type="original",
                    effective_cost=Decimal("5.50"),
                    pricing_matched=True,
                    currency="USD",
                    source_row_hash=f"hash-{rec_a}",
                    source_namespace="databricks.system.billing.usage",
                    charge_ownership_key=f"azure::642006393507276:{rec_a}:original",
                )
            )
            await s.commit()

        # 3. Cross-tenant SELECT, INSERT, UPDATE isolation under tenant_b
        async with sf() as s:
            await s.execute(text("SET LOCAL ROLE finops_app_runtime"))
            await set_tenant_context(s, t_b)

            # SELECT cannot see tenant_a or default rows
            cnt = (
                await s.execute(
                    text("SELECT count(*) FROM billing_usage_records WHERE record_id = :rid"),
                    {"rid": rec_a},
                )
            ).scalar()
            assert cnt == 0

            all_visible = (
                await s.execute(text("SELECT count(*) FROM billing_usage_records"))
            ).scalar()
            assert all_visible == 0

            # UPDATE against tenant_a row affects 0 rows
            upd_res = await s.execute(
                text("UPDATE billing_usage_records SET usage_quantity = 99 WHERE record_id = :rid"),
                {"rid": rec_a},
            )
            assert getattr(upd_res, "rowcount", 0) == 0

            # INSERT with tenant_a while context is tenant_b must fail RLS WITH CHECK
            with pytest.raises(DBAPIError):
                await s.execute(
                    text(
                        """
                        INSERT INTO billing_usage_records (
                            tenant_id, record_id, workspace_id, sku_name, cloud,
                            usage_start_time, usage_end_time, usage_date, usage_unit,
                            usage_quantity, record_type, pricing_matched,
                            source_row_hash, source_namespace, charge_ownership_key
                        ) VALUES (
                            :tid, :rid, '642006393507276', 'SKU', 'azure',
                            :ts, :ts, '2026-12-16', 'DBU',
                            1, 'original', false,
                            :h, 'ns', :k
                        )
                        """
                    ),
                    {"tid": t_a, "rid": rec_b, "ts": now, "h": f"hash-{rec_b}", "k": f"k-{rec_b}"},
                )
            await s.rollback()

        # 4. Connection-pool reset verification across sequential transactions on pool_size=1
        async with sf() as s1:
            await s1.execute(text("SET LOCAL ROLE finops_app_runtime"))
            await set_tenant_context(s1, t_a)
            assert (
                await s1.execute(
                    text("SELECT count(*) FROM billing_usage_records WHERE record_id = :rid"),
                    {"rid": rec_a},
                )
            ).scalar() == 1
            await s1.commit()

        # Next transaction on the SAME pooled connection without set_tenant_context must NOT see t_a
        async with sf() as s2:
            await s2.execute(text("SET LOCAL ROLE finops_app_runtime"))
            leaked_setting = (
                await s2.execute(text("SELECT current_setting('app.current_tenant_id', true)"))
            ).scalar()
            assert not leaked_setting, (
                f"Tenant context leaked across pooled connection: {leaked_setting!r}"
            )
            assert (
                await s2.execute(
                    text("SELECT count(*) FROM billing_usage_records WHERE record_id = :rid"),
                    {"rid": rec_a},
                )
            ).scalar() == 0
    finally:
        async with sf() as cleanup:
            await set_tenant_context(cleanup, t_a)
            await cleanup.execute(
                text("DELETE FROM billing_usage_records WHERE tenant_id IN (:ta, :tb)"),
                {"ta": t_a, "tb": t_b},
            )
            await cleanup.commit()
        await engine.dispose()


# ---------------------------------------------------------------------------
# Phase 05.8: Worker Concurrency & Lease Expiration Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_phase_05_8_worker_concurrency_skip_locked_and_lease_expiration() -> None:
    """Verify 2 concurrent workers via FOR UPDATE SKIP LOCKED and stale-lease rejection."""
    engine, sf = _new_session_factory()
    q = IngestionQueueService(lease_seconds=2)
    tenant = f"conc-{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC)

    try:
        async with sf() as s:
            await q.enqueue_or_coalesce(
                s,
                tenant_id=tenant,
                connection_id="conn-conc",
                workspace_id="642006393507276",
                stream=StreamType.INVENTORY,
                now=now,
            )
            await s.commit()

        async def _claim(worker_id: str) -> object | None:
            async with sf() as s:
                claimed = await q.claim_next_job(s, tenant_id=tenant, worker_id=worker_id, now=now)
                await s.commit()
                return claimed

        c1, c2 = await asyncio.gather(_claim("worker-1"), _claim("worker-2"))
        claimed_list = [c for c in (c1, c2) if c is not None]
        assert len(claimed_list) == 1, "Only one worker may claim a single queued job"
        first_claim = claimed_list[0]

        # Simulate lease expiration -> second worker reclaims with incremented generation
        expired_now = now + timedelta(seconds=10)
        async with sf() as s:
            reclaimed = await q.claim_next_job(
                s, tenant_id=tenant, worker_id="worker-recovery", now=expired_now
            )
            assert reclaimed is not None
            assert reclaimed.claimed_generation == 2
            await s.commit()

        # Stale worker-1 cannot renew or publish
        async with sf() as s:
            assert await q.renew_lease(s, first_claim, now=expired_now) is False  # type: ignore[arg-type]
            stale_batch = await q.stage_batch(
                s,
                first_claim,  # type: ignore[arg-type]
                expected_pages=1,
                received_pages=1,
                record_count=5,
                checksum="stale",
                now=expired_now,
            )
            with pytest.raises(PermissionError, match="Fencing check failed"):
                await q.publish_and_complete(s, first_claim, stale_batch, now=expired_now)  # type: ignore[arg-type]
            await s.rollback()

        # Recovery worker publishes cleanly
        async with sf() as s:
            good_batch = await q.stage_batch(
                s,
                reclaimed,
                expected_pages=1,
                received_pages=1,
                record_count=5,
                checksum="ok",
                now=expired_now,
            )
            final_status = await q.publish_and_complete(s, reclaimed, good_batch, now=expired_now)
            assert final_status == "COMPLETED"
            await s.commit()
    finally:
        async with sf() as cleanup:
            await cleanup.execute(
                text("DELETE FROM finops_ingestion_batches WHERE tenant_id = :t"), {"t": tenant}
            )
            await cleanup.execute(
                text("DELETE FROM finops_ingestion_jobs WHERE tenant_id = :t"), {"t": tenant}
            )
            await cleanup.commit()
    await engine.dispose()


# ---------------------------------------------------------------------------
# Phase 05.8: Queue Throughput & Dashboard Latency Benchmark
# ---------------------------------------------------------------------------


@pytest.mark.live("RUN_LIVE_DB_TESTS")
@pytest.mark.asyncio
async def test_phase_05_8_queue_throughput_and_dashboard_latency_benchmark() -> None:
    """Measure queue throughput and dashboard p95 latency (< 2.0s) on 80,475-row dataset."""
    all_rows = await _load_persisted_billing_rows()
    analytics = _make_analytics_service(all_rows)

    # 1. Dashboard latency benchmark (10 iterations per endpoint on persisted 80,475-row dataset)
    eo_latencies: list[float] = []
    ce_latencies: list[float] = []
    for _ in range(10):
        t0 = time.perf_counter()
        eo = analytics.get_executive_overview(
            connection_id="databricks-azure-dev",
            workspace_id="642006393507276",
            period="all",
        )
        eo_latencies.append(time.perf_counter() - t0)
        assert eo.kpis["total_spend"].value is not None

        t1 = time.perf_counter()
        ce = analytics.get_cost_explorer(
            connection_id="databricks-azure-dev",
            workspace_id="642006393507276",
            period="all",
        )
        ce_latencies.append(time.perf_counter() - t1)
        assert ce.kpis["gross_consumption"].value is not None

    eo_latencies.sort()
    ce_latencies.sort()
    p95_idx = min(len(eo_latencies) - 1, math.ceil(0.95 * len(eo_latencies)) - 1)
    eo_p50, eo_p95 = eo_latencies[len(eo_latencies) // 2], eo_latencies[p95_idx]
    ce_p50, ce_p95 = ce_latencies[len(ce_latencies) // 2], ce_latencies[p95_idx]
    assert eo_p95 < 2.0, f"Executive overview p95 latency {eo_p95:.3f}s exceeded 2.0s budget"
    assert ce_p95 < 2.0, f"Cost explorer p95 latency {ce_p95:.3f}s exceeded 2.0s budget"

    # 2. Queue throughput benchmark (enqueue -> claim -> stage -> publish 10 jobs)
    engine, sf = _new_session_factory()
    q = IngestionQueueService(lease_seconds=60)
    tenant = f"bench-{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC)
    qt0 = time.perf_counter()
    try:
        for i in range(10):
            async with sf() as s:
                await q.enqueue_or_coalesce(
                    s,
                    tenant_id=tenant,
                    connection_id=f"conn-{i}",
                    workspace_id="642006393507276",
                    stream=StreamType.INVENTORY,
                    now=now,
                )
                claimed = await q.claim_next_job(s, tenant_id=tenant, worker_id="bench-w", now=now)
                assert claimed is not None
                batch = await q.stage_batch(
                    s,
                    claimed,
                    expected_pages=1,
                    received_pages=1,
                    record_count=100,
                    checksum="c",
                    now=now,
                )
                await q.publish_and_complete(s, claimed, batch, now=now)
                await s.commit()
        q_elapsed = time.perf_counter() - qt0
        q_throughput = 10.0 / q_elapsed
        print(
            f"\n[BENCHMARK] rows={len(all_rows)} "
            f"exec_overview_p50={eo_p50:.3f}s exec_overview_p95={eo_p95:.3f}s "
            f"cost_explorer_p50={ce_p50:.3f}s cost_explorer_p95={ce_p95:.3f}s "
            f"queue_10_jobs={q_elapsed:.3f}s ({q_throughput:.1f} jobs/s)"
        )
    finally:
        async with sf() as cleanup:
            await cleanup.execute(
                text("DELETE FROM finops_ingestion_batches WHERE tenant_id = :t"), {"t": tenant}
            )
            await cleanup.execute(
                text("DELETE FROM finops_ingestion_jobs WHERE tenant_id = :t"), {"t": tenant}
            )
            await cleanup.commit()
    await engine.dispose()
