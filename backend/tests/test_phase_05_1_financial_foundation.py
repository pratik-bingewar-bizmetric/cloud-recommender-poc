"""Phase 05.1 Financial Foundation unit and integration tests.

Verifies:
- Effective SKU pricing precedence and FREE_TIER vs NO_PRICE separation
- Unit-separated Decimal aggregation and mixed-currency withholding
- Strict workspace isolation via connection_id without cross-cloud leakage
- Universal date filtering across overview, cost explorer, CSV, allocation, and AI economics
- Authoritative data freshness metadata
- Cross-screen financial reconciliation
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from cloud_recommender.core.config import Settings
from cloud_recommender.schemas.billing_ingestion import BillingPriceRecord, BillingUsageRecord
from cloud_recommender.schemas.finops import KpiStatus
from cloud_recommender.services.databricks.billing_ingestion_service import (
    BillingIngestionService,
)
from cloud_recommender.services.databricks.financial_calculations import (
    aggregate_billing_rows,
    compute_data_freshness,
    is_free_tier_sku,
    reconcile_scope_totals,
    resolve_effective_sku_price,
)
from cloud_recommender.services.databricks.finops_analytics_service import (
    FinOpsAnalyticsService,
)
from cloud_recommender.services.databricks.workspace_service import DatabricksWorkspaceService


def _settings() -> Settings:
    return Settings(
        app_env="testing",
        databricks_auth_type="mock",
        databricks_aws_workspace_id="2250283018608626",
        databricks_aws_workspace_url="https://dbc-8e061b63-c3bf.cloud.databricks.com",
        databricks_dev_workspace_id="642006393507276",
        databricks_dev_workspace_url="https://adb-642006393507276.16.azuredatabricks.net",
        _env_file=None,
    )


def _make_multi_workspace_service() -> FinOpsAnalyticsService:
    cfg = _settings()
    ws_svc = DatabricksWorkspaceService(settings=cfg)
    billing_svc = BillingIngestionService(settings=cfg, workspace_service=ws_svc)
    rows = [
        BillingUsageRecord(
            record_id="az-dbu-1",
            workspace_id="642006393507276",
            cloud="AZURE",
            usage_date="2026-12-10",
            usage_start_time="2026-12-10T00:00:00Z",
            usage_end_time="2026-12-10T01:00:00Z",
            sku_name="STANDARD_ALL_PURPOSE_COMPUTE",
            usage_unit="DBU",
            usage_quantity=Decimal("100"),
            effective_cost=Decimal("55.00"),
            pricing_matched=True,
            currency="USD",
            custom_tags={"owner": "data-eng"},
            ingested_at="2026-12-16T08:00:00Z",
        ),
        BillingUsageRecord(
            record_id="az-gb-1",
            workspace_id="642006393507276",
            cloud="AZURE",
            usage_date="2026-12-10",
            usage_start_time="2026-12-10T00:00:00Z",
            usage_end_time="2026-12-10T01:00:00Z",
            sku_name="STANDARD_STORAGE",
            usage_unit="GB",
            usage_quantity=Decimal("10"),
            effective_cost=Decimal("0.50"),
            pricing_matched=True,
            currency="USD",
            ingested_at="2026-12-16T08:00:00Z",
        ),
        BillingUsageRecord(
            record_id="aws-dbu-1",
            workspace_id="2250283018608626",
            cloud="aws",
            usage_date="2026-12-10",
            usage_start_time="2026-12-10T00:00:00Z",
            usage_end_time="2026-12-10T01:00:00Z",
            sku_name="ENTERPRISE_JOBS_COMPUTE",
            usage_unit="DBU",
            usage_quantity=Decimal("200"),
            effective_cost=Decimal("30.00"),
            pricing_matched=True,
            currency="USD",
            custom_tags={"owner": "ml-ops"},
            ingested_at="2026-12-15T12:00:00Z",
        ),
        BillingUsageRecord(
            record_id="aws-old-1",
            workspace_id="2250283018608626",
            cloud="aws",
            usage_date="2026-10-05",
            usage_start_time="2026-10-05T00:00:00Z",
            usage_end_time="2026-10-05T01:00:00Z",
            sku_name="ENTERPRISE_JOBS_COMPUTE",
            usage_unit="DBU",
            usage_quantity=Decimal("50"),
            effective_cost=Decimal("7.50"),
            pricing_matched=True,
            currency="USD",
            ingested_at="2026-12-15T12:00:00Z",
        ),
    ]
    for r in rows:
        billing_svc._usage_store[r.record_id] = r
    return FinOpsAnalyticsService(workspace_service=ws_svc, billing_service=billing_svc)


def test_effective_sku_pricing_precedence_and_free_tier() -> None:
    price = BillingPriceRecord(
        cloud="AZURE",
        sku_name="STANDARD_ALL_PURPOSE_COMPUTE",
        usage_unit="DBU",
        currency_code="USD",
        price_default=Decimal("0.55"),
        price_effective_list=Decimal("0.50"),
        price_promotional=Decimal("0.40"),
        price_start_time="2026-01-01T00:00:00Z",
    )
    promo = resolve_effective_sku_price(Decimal("10"), "STANDARD_ALL_PURPOSE_COMPUTE", price)
    assert promo.effective_unit_price == Decimal("0.50")
    assert promo.effective_cost == Decimal("5.00")
    assert promo.pricing_matched is True

    assert is_free_tier_sku("GENIE_FREE_USAGE") is True
    free = resolve_effective_sku_price(Decimal("25"), "GENIE_FREE_USAGE")
    assert free.effective_cost == Decimal("0")
    assert free.match_status == "CONFIRMED_FREE"

    unpriced = resolve_effective_sku_price(Decimal("25"), "UNKNOWN_PAID_SKU")
    assert unpriced.effective_cost is None
    assert unpriced.pricing_matched is False
    assert unpriced.match_status == "NO_PRICE"


def test_aggregate_billing_rows_separates_units_and_withholds_mixed_currency() -> None:
    svc = _make_multi_workspace_service()
    az_rows = [
        r for r in svc.billing_service._usage_store.values() if r.workspace_id == "642006393507276"
    ]
    agg = aggregate_billing_rows(az_rows, owner_fn=svc._owner_of)
    assert agg.total_cost == Decimal("55.50")
    assert agg.dbu_cost == Decimal("55.00")
    assert agg.non_dbu_cost == Decimal("0.50")
    assert agg.total_dbu == Decimal("100")
    assert agg.effective_dbu_rate == Decimal("0.55")
    assert agg.allocated_cost == Decimal("55.00")
    assert agg.unallocated_cost == Decimal("0.50")

    mixed_rows = list(az_rows) + [
        az_rows[0].model_copy(update={"record_id": "az-eur", "currency": "EUR"})
    ]
    mixed_agg = aggregate_billing_rows(mixed_rows)
    assert mixed_agg.is_mixed_currency is True
    assert mixed_agg.total_cost is None


def test_workspace_isolation_by_connection_id() -> None:
    svc = _make_multi_workspace_service()
    aws_ov = svc.get_executive_overview(connection_id="databricks-finops-dev", period="all")
    assert aws_ov.global_filters["workspace_id"] == "2250283018608626"
    assert aws_ov.kpis["total_spend"].value == pytest.approx(37.50)
    assert aws_ov.kpis["dbu_consumption"].value == pytest.approx(250.0)

    az_ov = svc.get_executive_overview(connection_id="databricks-azure-dev", period="all")
    assert az_ov.global_filters["workspace_id"] == "642006393507276"
    assert az_ov.kpis["total_spend"].value == pytest.approx(55.50)
    assert az_ov.kpis["dbu_consumption"].value == pytest.approx(100.0)

    with pytest.raises(ValueError, match="Scope validation failed"):
        svc.get_executive_overview(
            connection_id="databricks-finops-dev", workspace_id="642006393507276"
        )


def test_universal_date_filtering_and_cross_screen_reconciliation() -> None:
    svc = _make_multi_workspace_service()
    # Custom date window isolates only 2026-12-01..2026-12-31 for AWS ($30.00, excluding Oct $7.50)
    ov = svc.get_executive_overview(
        connection_id="databricks-finops-dev",
        start_date="2026-12-01",
        end_date="2026-12-31",
    )
    ce = svc.get_cost_explorer(
        connection_id="databricks-finops-dev",
        start_date="2026-12-01",
        end_date="2026-12-31",
    )
    ca = svc.get_cost_allocation(
        connection_id="databricks-finops-dev",
        start_date="2026-12-01",
        end_date="2026-12-31",
    )
    csv_text = svc.export_cost_ledger_csv(
        connection_id="databricks-finops-dev",
        start_date="2026-12-01",
        end_date="2026-12-31",
    )

    assert ov.kpis["total_spend"].value == pytest.approx(30.00)
    assert ce.kpis["gross_consumption"].value == pytest.approx(30.00)
    assert ce.kpis["effective_rate"].value == pytest.approx(0.15)
    assert ca.kpis["allocated_spend"].value == pytest.approx(30.00)
    assert "ENTERPRISE_JOBS_COMPUTE" in csv_text
    assert len(ce.billing_ledger) == 1
    assert ce.billing_ledger[0].effective_cost == pytest.approx(30.00)

    # Data freshness metadata is populated
    assert ov.data_freshness is not None
    assert ov.data_freshness.latest_usage_date == "2026-12-10"
    assert ov.data_freshness.record_count == 2

    # Unit separation in Cost Explorer ledger (Azure has DBU and GB)
    az_ce = svc.get_cost_explorer(
        connection_id="databricks-azure-dev",
        start_date="2026-12-01",
        end_date="2026-12-31",
    )
    units = {row.unit for row in az_ce.billing_ledger}
    assert units == {"DBU", "GB"}
    assert az_ce.kpis["effective_rate"].value == pytest.approx(0.55)
    assert az_ce.kpis["gross_consumption"].status == KpiStatus.CALCULATED


def test_data_freshness_and_reconciliation_helper() -> None:
    svc = _make_multi_workspace_service()
    az_rows = [
        r for r in svc.billing_service._usage_store.values() if r.workspace_id == "642006393507276"
    ]
    freshness = compute_data_freshness(
        az_rows,
        checkpoint_refreshed_at=datetime(2026, 12, 16, 8, 0, tzinfo=UTC),
        now=datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
    )
    assert freshness.latest_usage_date == "2026-12-10"
    assert freshness.freshness_status == "LIVE"
    assert freshness.staleness_hours == pytest.approx(4.0)

    recon = reconcile_scope_totals(az_rows, owner_fn=svc._owner_of)
    assert recon["total_cost"] == 55.5
    assert recon["dbu_cost"] == 55.0
    assert recon["non_dbu_cost"] == 0.5
    assert recon["effective_dbu_rate"] == 0.55
    assert recon["currency"] == "USD"
