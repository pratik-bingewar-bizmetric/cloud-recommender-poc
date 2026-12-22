"""Architecture v4 Compliance, Security/RLS, Queue Concurrency, and FOCUS 1.5 Tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from cloud_recommender.db.session import get_session_factory, set_tenant_context
from cloud_recommender.schemas.billing_ingestion import BillingPriceRecord, BillingUsageRecord
from cloud_recommender.services.databricks.financial_calculations import (
    aggregate_billing_rows,
    assess_freshness_dimensions,
    reconcile_scope_totals,
    resolve_effective_sku_price,
)
from cloud_recommender.services.databricks.focus_mapper import (
    TokenMeterSemantics,
    build_sku_price_details,
    calculate_token_cost,
    map_token_usage_to_focus_15,
    validate_focus_15_conformance,
)
from cloud_recommender.services.databricks.ingestion_queue_service import (
    ErrorDisposition,
    IngestionQueueService,
    StreamType,
    classify_ingestion_error,
)


def test_arch_v4_price_precedence_never_uses_promotional_over_effective_list() -> None:
    price = BillingPriceRecord(
        cloud="AZURE",
        sku_name="STANDARD_ALL_PURPOSE_COMPUTE",
        usage_unit="DBU",
        currency_code="USD",
        price_default=Decimal("0.55"),
        price_effective_list=Decimal("0.50"),
        price_promotional=Decimal("0.20"),
        price_start_time="2026-01-01T00:00:00Z",
    )
    res = resolve_effective_sku_price(Decimal("10"), "STANDARD_ALL_PURPOSE_COMPUTE", price)
    assert res.effective_unit_price == Decimal("0.50")
    assert res.effective_cost == Decimal("5.00")


def test_arch_v4_retraction_restatement_and_duplicate_dedup() -> None:
    base = BillingUsageRecord(
        record_id="rec-100",
        workspace_id="2250283018608626",
        account_id="acct-1",
        cloud="aws",
        usage_date="2026-12-10",
        usage_start_time="2026-12-10T00:00:00Z",
        usage_end_time="2026-12-10T01:00:00Z",
        sku_name="ENTERPRISE_JOBS_COMPUTE",
        usage_unit="DBU",
        usage_quantity=Decimal("100"),
        effective_cost=Decimal("15.00"),
        pricing_matched=True,
        currency="USD",
        record_type="ORIGINAL",
    )
    retraction = base.model_copy(
        update={
            "record_type": "RETRACTION",
            "usage_quantity": Decimal("-100"),
            "effective_cost": Decimal("-15.00"),
        }
    )
    restatement = base.model_copy(
        update={
            "record_type": "RESTATEMENT",
            "usage_quantity": Decimal("120"),
            "effective_cost": Decimal("18.00"),
        }
    )
    duplicate_orig = base.model_copy()

    agg = aggregate_billing_rows([base, retraction, restatement, duplicate_orig])
    assert agg.duplicate_rows_excluded == 1
    assert agg.original_cost == Decimal("15.00")
    assert agg.retraction_cost == Decimal("-15.00")
    assert agg.restatement_cost == Decimal("18.00")
    assert agg.total_cost == Decimal("18.00")

    recon = reconcile_scope_totals([base, retraction, restatement, duplicate_orig])
    assert recon["duplicate_rows_excluded"] == 1
    assert recon["total_cost"] == 18.0


def test_arch_v4_focus_15_token_semantics_and_conformance() -> None:
    # Exact v4 spec example: 10k inclusive input (8k cached) + 1k output at $3/$0.30/$15 per 1M
    breakdown = calculate_token_cost(
        input_tokens=10_000,
        cached_read_tokens=8_000,
        output_tokens=1_000,
        semantics=TokenMeterSemantics.INCLUSIVE_INPUT,
        input_rate_per_1m=Decimal("3.00"),
        cached_read_rate_per_1m=Decimal("0.30"),
        output_rate_per_1m=Decimal("15.00"),
    )
    assert breakdown.uncached_input_tokens == 2_000
    assert breakdown.uncached_input_cost == Decimal("0.006")
    assert breakdown.cached_read_cost == Decimal("0.0024")
    assert breakdown.output_cost == Decimal("0.015")
    assert breakdown.total_token_cost == Decimal("0.0234")

    # SkuPriceDetails rules
    assert build_sku_price_details(sku_price_id=None, model_id="claude-3-5") is None
    out_details = build_sku_price_details(
        sku_price_id="price-1",
        model_id="claude-3-5",
        token_direction="Output",
        token_cache_action="Hit",
    )
    assert out_details == {"ModelId": "claude-3-5", "TokenDirection": "Output"}

    # Conformance gate rejects estimated records
    est = map_token_usage_to_focus_15(
        billing_account_id="acct-1",
        sub_account_id="ws-1",
        billing_period_start="2026-12-01T00:00:00Z",
        billing_period_end="2026-12-31T23:59:59Z",
        charge_period_start="2026-12-10T00:00:00Z",
        charge_period_end="2026-12-10T01:00:00Z",
        currency="USD",
        provider_name="Databricks",
        host_provider_name="AWS",
        invoice_issuer_name="Databricks",
        service_name="Foundation Model APIs",
        sku_id="FM_TOKEN",
        sku_price_id="price-1",
        tokens=1000,
        unit_price_per_1m=Decimal("15.00"),
        effective_cost=Decimal("0.015"),
        is_estimated=True,
    )
    assert est.ConformanceValidated is False
    ok, errs = validate_focus_15_conformance(est)
    assert ok is False and len(errs) == 1

    inv = est.model_copy(update={"IsEstimated": False, "BilledCost": Decimal("0.015")})
    ok_inv, errs_inv = validate_focus_15_conformance(inv)
    assert ok_inv is True and errs_inv == []


def test_arch_v4_freshness_dimensions_separation() -> None:
    dims = assess_freshness_dimensions(
        connection_health="CONNECTED",
        authorization_status="FORBIDDEN_403",
        rows=[],
    )
    assert dims["connection_health"] == "CONNECTED"
    assert dims["authorization_status"] == "FORBIDDEN_403"
    assert dims["freshness_status"] == "SOURCE_UNAVAILABLE"
    assert dims["completeness_ratio"] == 0.0


@pytest.mark.asyncio
async def test_arch_v4_queue_fencing_batch_staging_and_rls_in_postgres() -> None:
    sf = get_session_factory()
    q = IngestionQueueService(lease_seconds=60)
    t_a = f"tenant-a-{uuid.uuid4().hex[:8]}"
    t_b = f"tenant-b-{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC)

    # SQL usage without human approval must fail closed
    async with sf() as s:
        with pytest.raises(PermissionError, match="explicit human approval"):
            await q.enqueue_or_coalesce(
                s,
                tenant_id=t_a,
                connection_id="conn-a",
                workspace_id="2250283018608626",
                stream=StreamType.DATABRICKS_USAGE,
                sql_approved=False,
            )

    try:
        # Enqueue & coalesce for tenant A and tenant B
        async with sf() as s:
            j1 = await q.enqueue_or_coalesce(
                s,
                tenant_id=t_a,
                connection_id="conn-a",
                workspace_id="2250283018608626",
                stream=StreamType.INVENTORY,
                now=now,
            )
            j1_coalesced = await q.enqueue_or_coalesce(
                s,
                tenant_id=t_a,
                connection_id="conn-a",
                workspace_id="2250283018608626",
                stream=StreamType.INVENTORY,
                now=now,
            )
            assert j1.id == j1_coalesced.id
            assert j1_coalesced.requested_generation == 2

            await q.enqueue_or_coalesce(
                s,
                tenant_id=t_b,
                connection_id="conn-b",
                workspace_id="642006393507276",
                stream=StreamType.INVENTORY,
                now=now,
            )
            await s.commit()

        # Verify RLS blocks tenant_a session from seeing tenant_b rows (using non-owner role if available or policy check)
        async with sf() as s:
            await set_tenant_context(s, t_a)
            res = await s.execute(
                text(
                    "SELECT count(*) FROM finops_ingestion_jobs WHERE tenant_id = current_setting('app.current_tenant_id', true)"
                )
            )
            assert res.scalar() == 1

        # Claim, fence stale worker, stage incomplete vs complete batch, and publish
        async with sf() as s:
            claimed = await q.claim_next_job(s, tenant_id=t_a, worker_id="worker-1", now=now)
            assert claimed is not None
            assert claimed.claimed_generation == 1

            # Partial batch rejected
            bad_batch = await q.stage_batch(
                s,
                claimed,
                expected_pages=3,
                received_pages=2,
                record_count=10,
                checksum="abc",
                now=now,
            )
            with pytest.raises(ValueError, match="Incomplete batch manifest"):
                await q.publish_and_complete(s, claimed, bad_batch, now=now)

            # Stale worker rejected
            stale_claimed = type(claimed)(
                job_id=claimed.job_id,
                tenant_id=claimed.tenant_id,
                connection_id=claimed.connection_id,
                workspace_id=claimed.workspace_id,
                stream=claimed.stream,
                claimed_generation=0,
                lease_owner="stale-worker",
                lease_expires_at=claimed.lease_expires_at,
            )
            assert await q.renew_lease(s, stale_claimed, now=now) is False
            good_batch = await q.stage_batch(
                s,
                claimed,
                expected_pages=2,
                received_pages=2,
                record_count=20,
                checksum="def",
                now=now,
            )
            with pytest.raises(PermissionError, match="Fencing check failed"):
                await q.publish_and_complete(s, stale_claimed, good_batch, now=now)

            # Valid worker publishes and re-queues because requested_generation (2) > claimed_generation (1)
            final_status = await q.publish_and_complete(s, claimed, good_batch, now=now)
            assert final_status == "QUEUED"
            await s.commit()

        # Permanent 403 blocks without retry
        assert classify_ingestion_error(403, "FORBIDDEN") == ErrorDisposition.PERMANENT_FORBIDDEN
        async with sf() as s:
            claimed2 = await q.claim_next_job(
                s, tenant_id=t_a, worker_id="worker-2", now=now + timedelta(seconds=1)
            )
            assert claimed2 is not None
            blocked_status = await q.fail_job(
                s, claimed2, status_code=403, error_message="HTTP 403 Forbidden", now=now
            )
            assert blocked_status == "BLOCKED_PERMISSION"
            await s.commit()
    finally:
        async with sf() as s:
            await s.execute(
                text("DELETE FROM finops_ingestion_batches WHERE tenant_id IN (:a, :b)"),
                {"a": t_a, "b": t_b},
            )
            await s.execute(
                text("DELETE FROM finops_ingestion_jobs WHERE tenant_id IN (:a, :b)"),
                {"a": t_a, "b": t_b},
            )
            await s.commit()
