"""Regression tests for Azure vs AWS Databricks billing & ingestion isolation."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

from cloud_recommender.core.config import Settings
from cloud_recommender.schemas.billing_ingestion import (
    BillingIngestionRunResponse,
    BillingPriceRecord,
    BillingUsageRecord,
)
from cloud_recommender.services.databricks.billing_ingestion_service import (
    BillingIngestionService,
)
from cloud_recommender.services.databricks.workspace_service import DatabricksWorkspaceService


def _settings() -> Settings:
    return Settings(
        app_env="development",
        databricks_aws_workspace_id="2250283018608626",
        databricks_aws_workspace_url="https://dbc-8e061b63-c3bf.cloud.databricks.com",
        databricks_aws_warehouse_id="49b83e4b7b4b75f2",
        databricks_dev_workspace_id="642006393507276",
        databricks_dev_workspace_url="https://adb-642006393507276.16.azuredatabricks.net",
        databricks_dev_warehouse_id="05ed10a52697a344",
        _env_file=None,
    )


def _mock_sql_service(wh_id: str) -> MagicMock:
    sql_svc = MagicMock()
    sql_svc.check_warehouse_status.return_value = SimpleNamespace(
        warehouse_id=wh_id,
        warehouse_name="Serverless Starter Warehouse",
        warehouse_state="STOPPED",
        status="WAREHOUSE_STOPPED",
        authenticated_user="pratik.bingewar@bizmetric.com",
        message="Warehouse STOPPED",
    )
    return sql_svc


def test_azure_empty_state_never_leaks_aws_records_or_prices() -> None:
    cfg = _settings()
    ws_svc = DatabricksWorkspaceService(settings=cfg)
    svc = BillingIngestionService(settings=cfg, workspace_service=ws_svc)

    # Seed AWS-only usage, price, and completed ingestion run
    svc._price_store = [
        BillingPriceRecord(
            cloud="AWS",
            sku_name="JOBS_SERVERLESS_COMPUTE",
            usage_unit="DBU",
            currency_code="USD",
            price_default=Decimal("0.30"),
            price_start_time="2026-01-01T00:00:00Z",
            price_end_time=None,
        )
    ]
    rec = BillingUsageRecord(
        record_id="aws-rec-1",
        workspace_id="2250283018608626",
        cloud="AWS",
        usage_date="2026-10-01",
        usage_start_time="2026-10-01T00:00:00Z",
        usage_end_time="2026-10-01T01:00:00Z",
        sku_name="JOBS_SERVERLESS_COMPUTE",
        usage_unit="DBU",
        usage_quantity=Decimal("10"),
    )
    svc._apply_price_matching(rec)
    svc._usage_store["aws-rec-1"] = rec
    svc._runs_store.append(
        BillingIngestionRunResponse(
            run_id="aws-run-1",
            workspace_id="2250283018608626",
            source_table="system.billing.usage",
            requested_period_start="2026-06-15",
            requested_period_end="2026-12-15",
            started_at="2026-12-15T10:00:00Z",
            completed_at="2026-12-15T10:01:00Z",
            status="COMPLETED",
            extracted_count=1,
            inserted_count=1,
            duplicate_count=0,
            retraction_count=0,
        )
    )

    svc._get_sql_service_for_workspace = lambda wid: _mock_sql_service(  # type: ignore[assignment,method-assign]
        "05ed10a52697a344" if wid == "642006393507276" else "49b83e4b7b4b75f2"
    )

    az_status = svc.get_ingestion_status("642006393507276")
    assert az_status.warehouse_id == "05ed10a52697a344"
    assert az_status.total_usage_records_ingested == 0
    assert az_status.total_dbu_consumed is None
    assert az_status.last_successful_ingestion is None

    az_summary = svc.get_billing_summary("642006393507276")
    assert az_summary.data_status == "NO_BILLING_ROWS"
    assert az_summary.total_dbu is None

    az_recon = svc.get_billing_reconciliation("642006393507276")
    assert az_recon.usage_record_count == 0
    assert az_recon.price_record_count == 0
    assert az_recon.reconciliation_status == "NO_DATA"

    # AWS remains intact
    aws_status = svc.get_ingestion_status("2250283018608626")
    assert aws_status.total_usage_records_ingested == 1
    assert aws_status.total_dbu_consumed == 10.0
    assert aws_status.last_successful_ingestion is not None

    # Non-matching resource filter on AWS returns NO_DATA without hiding workspace data
    aws_empty_filter = svc.get_billing_summary("2250283018608626", resource_id="nonexistent-job")
    assert aws_empty_filter.data_status == "NO_DATA"
