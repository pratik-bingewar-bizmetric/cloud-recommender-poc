"""Automated tests for Phase D5 Databricks Compute and Cost Intelligence."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest

from cloud_recommender.db.session import close_db_engine
from cloud_recommender.main import app
from cloud_recommender.schemas.databricks_compute_cost import (
    AttributionPriority,
    CostValueStatus,
    D5ComputeType,
    DbuUsageRecord,
    SkuPricingRecord,
    TelemetryCoverageStatus,
    UsageRecordType,
)
from cloud_recommender.services.databricks.compute_cost_service import (
    attribute_and_reconcile_usage,
)
from cloud_recommender.services.databricks.workspace_service import DatabricksWorkspaceService

# ============================================================================
# Section 1: Synthetic Fixture Tests (Decimal, Retractions, Shared Compute)
# ============================================================================


def test_decimal_dbu_retractions_restatements_and_time_effective_pricing() -> None:
    """Verify exact Decimal calculations, retractions, restatements, and missing prices."""
    t0 = datetime(2026, 11, 1, 10, 0, tzinfo=UTC)
    t1 = t0 + timedelta(hours=1)
    t_price_change = datetime(2026, 11, 15, 0, 0, tzinfo=UTC)

    pricing = [
        SkuPricingRecord(
            cloud_provider="aws",
            sku_name="JOBS_COMPUTE",
            usage_unit="DBU",
            currency="USD",
            list_price_usd=Decimal("0.150000"),
            effective_start=datetime(2026, 11, 1, 0, 0, tzinfo=UTC),
            effective_end=t_price_change,
        ),
        SkuPricingRecord(
            cloud_provider="aws",
            sku_name="JOBS_COMPUTE",
            usage_unit="DBU",
            currency="USD",
            list_price_usd=Decimal("0.200000"),
            effective_start=t_price_change,
            effective_end=None,
        ),
    ]

    usage = [
        # Original 10 DBU @ $0.15 = $1.50
        DbuUsageRecord(
            account_id="acc-1",
            workspace_id="ws-1",
            usage_record_id="rec-1",
            sku_name="JOBS_COMPUTE",
            usage_quantity=Decimal("10.0000"),
            usage_start_time=t0,
            usage_end_time=t1,
            job_id="job-a",
            run_id="run-1",
            record_type=UsageRecordType.ORIGINAL,
        ),
        # Retraction -10 DBU @ $0.15 = -$1.50
        DbuUsageRecord(
            account_id="acc-1",
            workspace_id="ws-1",
            usage_record_id="rec-1",
            sku_name="JOBS_COMPUTE",
            usage_quantity=Decimal("-10.0000"),
            usage_start_time=t0,
            usage_end_time=t1,
            job_id="job-a",
            run_id="run-1",
            record_type=UsageRecordType.RETRACTION,
            correction_of_record_id="rec-1",
        ),
        # Restatement 12 DBU @ $0.20 (after price change) = $2.40
        DbuUsageRecord(
            account_id="acc-1",
            workspace_id="ws-1",
            usage_record_id="rec-2",
            sku_name="JOBS_COMPUTE",
            usage_quantity=Decimal("12.0000"),
            usage_start_time=t_price_change + timedelta(hours=2),
            usage_end_time=t_price_change + timedelta(hours=3),
            job_id="job-a",
            run_id="run-1",
            record_type=UsageRecordType.RESTATEMENT,
            correction_of_record_id="rec-1",
        ),
        # Missing price SKU -> UNAVAILABLE, not $0
        DbuUsageRecord(
            account_id="acc-1",
            workspace_id="ws-1",
            usage_record_id="rec-3",
            sku_name="UNKNOWN_FUTURE_SKU",
            usage_quantity=Decimal("5.0000"),
            usage_start_time=t0,
            usage_end_time=t1,
            job_id="job-b",
            record_type=UsageRecordType.ORIGINAL,
        ),
    ]

    attrs, recon = attribute_and_reconcile_usage("ws-1", usage, pricing, [])
    assert recon.reconciled is True
    assert recon.discrepancy_usd == Decimal("0.000000")
    assert recon.total_dbu_quantity == Decimal("17.000000")  # 10 - 10 + 12 + 5
    assert recon.total_catalog_estimated_cost_usd == Decimal("2.400000")
    assert recon.missing_price_records_count == 1
    assert attrs[3].cost_status == CostValueStatus.UNAVAILABLE
    assert attrs[3].catalog_estimated_cost_usd is None


def test_shared_compute_overlapping_interval_allocation_and_no_double_counting() -> None:
    """Verify overlapping jobs on shared cluster split DBU cost proportionally and reconcile exactly."""
    t_start = datetime(2026, 11, 10, 12, 0, 0, tzinfo=UTC)
    t_end = datetime(2026, 11, 10, 13, 0, 0, tzinfo=UTC)  # 3600s window

    pricing = [
        SkuPricingRecord(
            cloud_provider="aws",
            sku_name="ALL_PURPOSE_COMPUTE",
            usage_unit="DBU",
            currency="USD",
            list_price_usd=Decimal("0.55"),
            effective_start=datetime(2026, 11, 1, 0, 0, tzinfo=UTC),
        )
    ]

    usage = [
        # Shared cluster usage without direct job_id (10 DBU * $0.55 = $5.50)
        DbuUsageRecord(
            account_id="acc-1",
            workspace_id="ws-1",
            usage_record_id="shared-1",
            sku_name="ALL_PURPOSE_COMPUTE",
            usage_quantity=Decimal("10"),
            usage_start_time=t_start,
            usage_end_time=t_end,
            cluster_id="cluster-shared-1",
        ),
        # Unattributed SQL warehouse usage (2 DBU * $0.55 = $1.10)
        DbuUsageRecord(
            account_id="acc-1",
            workspace_id="ws-1",
            usage_record_id="wh-1",
            sku_name="ALL_PURPOSE_COMPUTE",
            usage_quantity=Decimal("2"),
            usage_start_time=t_start,
            usage_end_time=t_end,
            warehouse_id="wh-99",
        ),
    ]

    # Job 1 ran 20 mins (1200s), Job 2 ran 40 mins (2400s) concurrently on cluster-shared-1
    windows = [
        {
            "job_id": "job-1",
            "job_name": "ETL A",
            "run_id": "r1",
            "cluster_id": "cluster-shared-1",
            "start_time": t_start,
            "end_time": t_start + timedelta(minutes=20),
        },
        {
            "job_id": "job-2",
            "job_name": "ETL B",
            "run_id": "r2",
            "cluster_id": "cluster-shared-1",
            "start_time": t_start + timedelta(minutes=10),
            "end_time": t_start + timedelta(minutes=50),
        },
    ]

    attrs, recon = attribute_and_reconcile_usage("ws-1", usage, pricing, windows)
    assert recon.reconciled is True
    assert recon.discrepancy_usd == Decimal("0.000000")
    assert recon.total_attributed_cost_usd == Decimal("5.500000")
    assert recon.total_unattributed_cost_usd == Decimal("1.100000")

    shared_attrs = [
        a
        for a in attrs
        if a.attribution_priority == AttributionPriority.P3_SHARED_COMPUTE_ALLOCATED
    ]
    assert len(shared_attrs) == 2
    assert sum(
        (a.shared_allocated_cost_usd or Decimal("0") for a in shared_attrs), Decimal("0")
    ) == Decimal("5.500000")


# ============================================================================
# Section 2: Live Non-Chargeable Compute & HTTP Approval Gate Verification
# ============================================================================


# Live-only: real AWS Databricks workspace (metadata APIs only, no SQL) + real PostgreSQL; pinned to the
# Phase D5 snapshot (no system-table SELECT grants). See docs/evidence/05_8h1/live_test_prerequisites.md.
@pytest.mark.live("RUN_LIVE_DATABRICKS_TESTS", "RUN_LIVE_DB_TESTS")
@pytest.mark.asyncio
async def test_live_d5_compute_metadata_and_persisted_http_endpoints() -> None:
    """Verify live non-chargeable compute metadata, zero SQL execution, and HTTP approval gates."""
    await close_db_engine()
    svc = DatabricksWorkspaceService()
    try:
        comp = await svc.refresh_compute_metadata("databricks-finops-dev")
        assert comp.persistence_verified is True
        assert comp.total_compute_snapshots >= 21  # 20 job tasks + 1 SQL warehouse
        assert comp.serverless_count >= 3  # rsmigration 3 tasks
        assert comp.automated_job_compute_count >= 15
        assert comp.sql_warehouse_count >= 1

        # Verify rsmigration is classified SERVERLESS and dev_spaceflight_pandas has SPOT_WITH_FALLBACK
        rs_snaps = [s for s in comp.snapshots if s.job_id == "58151609162413"]
        assert len(rs_snaps) == 3
        assert all(s.compute_type == D5ComputeType.SERVERLESS for s in rs_snaps)

        sf_snaps = [s for s in comp.snapshots if s.job_id == "25596827026299"]
        assert len(sf_snaps) == 3
        assert all(s.spot_policy == "SPOT_WITH_FALLBACK" for s in sf_snaps)

        # Verify system tables access assessment ran without SQL and detected PERMISSION_DENIED
        assert len(comp.system_tables_access) == 9
        assert all(st.select_granted is False for st in comp.system_tables_access)

        # Verify persisted GET endpoints return 200 with zero outbound Databricks calls
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            r_comp = await client.get(
                "/api/v1/databricks/connections/databricks-finops-dev/compute-performance"
            )
            assert r_comp.status_code == 200
            assert r_comp.json()["data_source"] == "persisted_postgresql"

            r_cost = await client.get(
                "/api/v1/databricks/connections/databricks-finops-dev/cost-analysis"
            )
            assert r_cost.status_code == 200
            cost_json = r_cost.json()
            assert (
                cost_json["billing_coverage"]
                == TelemetryCoverageStatus.UNAVAILABLE_NO_PERMISSION.value
            )
            assert cost_json["total_dbu_quantity"] is None  # Never fabricated!
            assert cost_json["warehouse_state"] == "STOPPED"

            # Verify approval gate on POST /cost-analysis/refresh
            r_gate = await client.post(
                "/api/v1/databricks/connections/databricks-finops-dev/cost-analysis/refresh"
            )
            assert r_gate.status_code == 200
            assert r_gate.json()["status"] == "APPROVAL_REQUIRED"
    finally:
        await close_db_engine()


def test_system_tables_retrieval_plan_and_double_counting_guard() -> None:
    """Verify all 15 prioritized system tables produce non-executing SQL plans and never double-count."""
    from cloud_recommender.services.databricks.billing_sql import (
        SYSTEM_TABLE_SPECS,
        build_retrieval_cost_plan,
        reconcile_non_double_counted_spend,
    )

    assert len(SYSTEM_TABLE_SPECS) == 15
    plan = build_retrieval_cost_plan(
        workspace_id="642006393507276",
        cloud="AZURE",
        warehouse_id="05ed10a52697a344",
        warehouse_state="RUNNING",
        start_date="2026-11-01",
        end_date="2026-12-04",
        limit=100,
    )
    assert plan["executed"] is False
    assert plan["execution_status"] == "APPROVAL_REQUIRED"
    assert plan["warehouse_auto_start_prohibited"] is True
    assert plan["limit_is_not_cost_cap"] is True
    assert plan["statement_timeout_seconds"] == 30
    assert plan["on_wait_timeout"] == "CANCEL"
    assert plan["max_retries"] == 0
    assert plan["dbu_cost_model"]["idle_tail_exposure_dbu"] > 0.3
    assert plan["estimated_query_count"] == 15
    assert len(plan["staged_summary"]["stage_1_billing_core"]) == 3
    assert len(plan["staged_summary"]["stage_2_ai_token_economics"]) == 4
    assert all("SELECT * " not in q["sql"] for q in plan["queries"])

    # Double-counting guard: missing usage keeps total None; attributed_cost is never added to usage
    res_null = reconcile_non_double_counted_spend(None, Decimal("12.50"), Decimal("1.00"))
    assert res_null["total_combined_spend_usd"] is None
    assert res_null["double_counting_prevented"] is True

    res_ok = reconcile_non_double_counted_spend(
        Decimal("100.00"), Decimal("85.00"), Decimal("5.00")
    )
    assert res_ok["total_combined_spend_usd"] == Decimal("105.00")


def test_azure_workspace_registry_dedup_and_profile() -> None:
    """Verify Azure Databricks selects azure-databricks-finops and deduplicates same workspace_id."""
    import json

    from cloud_recommender.core.config import Settings
    from cloud_recommender.services.databricks.workspace_service import DatabricksWorkspaceService

    settings = Settings(
        app_env="development",
        databricks_profile="azure-dev",
        databricks_workspaces_json=json.dumps(
            [
                {
                    "connection_id": "azure-deaccelerator-finops",
                    "workspace_id": "642006393507276",
                    "workspace_name": "Duplicate",
                    "workspace_url": "https://adb-642006393507276.16.azuredatabricks.net",
                    "cloud": "azure",
                }
            ]
        ),
    )
    svc = DatabricksWorkspaceService(settings=settings)
    conns = svc.list_connections()
    ws_ids = [c.workspace_id for c in conns]
    assert ws_ids.count("642006393507276") == 1
    az_conn = next(c for c in conns if c.workspace_id == "642006393507276")
    assert az_conn.profile_name == "azure-databricks-finops"
    assert az_conn.region == "centralindia"
    assert az_conn.warehouse_id == "05ed10a52697a344"
