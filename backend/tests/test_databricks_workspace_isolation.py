"""Regression tests for Databricks cross-workspace warehouse isolation (DBX-FINOPS-02)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from cloud_recommender.core.config import Settings
from cloud_recommender.services.databricks.billing_ingestion_service import (
    BillingIngestionService,
)
from cloud_recommender.services.databricks.workspace_service import (
    DatabricksWorkspaceService,
)


def _test_settings() -> Settings:
    return Settings(_env_file=None, app_env="testing")


def test_aws_workspace_discovers_own_warehouse_and_never_uses_azure_warehouse() -> None:
    """AWS Databricks 2250283018608626 must resolve 49b83e4b7b4b75f2, never Azure 05ed10a52697a344."""
    fake_auth = MagicMock()
    fake_client = MagicMock()
    fake_client.warehouses.list.return_value = [
        SimpleNamespace(
            id="49b83e4b7b4b75f2",
            name="Serverless Starter Warehouse",
            state="STOPPED",
            cluster_size="2X-Small",
            auto_stop_mins=10,
            num_clusters=0,
            warehouse_type="PRO",
            enable_serverless_compute=True,
            jdbc_url=None,
        )
    ]
    fake_auth.create_workspace_client.return_value = fake_client

    ws_svc = DatabricksWorkspaceService(auth_service=fake_auth, settings=_test_settings())
    ingestion = BillingIngestionService(settings=_test_settings(), workspace_service=ws_svc)

    sql_svc = ingestion._get_sql_service_for_workspace("2250283018608626")
    assert sql_svc.workspace_id == "2250283018608626"
    assert sql_svc.cloud == "aws"
    assert sql_svc.warehouse_id == "49b83e4b7b4b75f2"
    assert sql_svc.warehouse_id != "05ed10a52697a344"
    assert sql_svc.host == "https://dbc-8e061b63-c3bf.cloud.databricks.com"

    # Azure workspace remains isolated with its own warehouse
    az_sql = ingestion._get_sql_service_for_workspace("642006393507276")
    assert az_sql.workspace_id == "642006393507276"
    assert az_sql.cloud == "azure"
    assert az_sql.warehouse_id == "05ed10a52697a344"


def test_unknown_workspace_id_fails_closed_instead_of_falling_back_to_azure() -> None:
    """Unknown workspace_id must raise ValueError rather than silently targeting Azure."""
    ws_svc = DatabricksWorkspaceService(settings=_test_settings())
    ingestion = BillingIngestionService(settings=_test_settings(), workspace_service=ws_svc)

    with pytest.raises(ValueError, match="Unknown Databricks workspace"):
        ingestion._get_sql_service_for_workspace("999999999999999")
