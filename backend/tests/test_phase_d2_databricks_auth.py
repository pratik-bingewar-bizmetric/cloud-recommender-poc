"""Automated tests for Phase D2 Databricks backend authentication and workspace isolation."""

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from databricks.sdk.core import Config

from cloud_recommender.core.config import Settings
from cloud_recommender.schemas.databricks import DatabricksCloud, DatabricksConnectionStatus
from cloud_recommender.services.databricks.auth import (
    DatabricksAuthError,
    DatabricksAuthService,
    find_databricks_cli_executable,
)
from cloud_recommender.services.databricks.workspace_service import DatabricksWorkspaceService


def test_find_databricks_cli_executable(tmp_path: Path) -> None:
    """Verify dynamic discovery of databricks CLI executable via DATABRICKS_CLI_PATH."""
    fake_bin = tmp_path / "databricks"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    fake_bin.chmod(0o755)
    with patch.dict(os.environ, {"DATABRICKS_CLI_PATH": str(fake_bin)}, clear=False):
        found = find_databricks_cli_executable()
    assert found is not None
    assert "databricks" in found.lower()


def test_aws_databricks_uses_cli_oauth_and_isolates_ambient_sp() -> None:
    """Verify AWS Databricks forces CLI OAuth and passes Config without ambient SP infection."""
    auth_service = DatabricksAuthService()

    # Ambient Azure SP is set
    with patch.dict(
        os.environ,
        {
            "DATABRICKS_CLIENT_ID": "azure-sp-uuid",
            "DATABRICKS_CLIENT_SECRET": "azure-sp-secret",
        },
        clear=False,
    ):
        with (
            patch("cloud_recommender.services.databricks.auth.WorkspaceClient") as mock_wc,
            patch("cloud_recommender.services.databricks.auth.Config") as mock_config_cls,
            patch(
                "cloud_recommender.services.databricks.auth.find_databricks_cli_executable",
                return_value="/usr/local/bin/databricks",
            ),
        ):
            mock_wc.return_value = MagicMock()
            mock_cfg = MagicMock(spec=Config)
            mock_cfg.host = "https://dbc-8e061b63-c3bf.cloud.databricks.com"
            mock_cfg.profile = "aws-databricks-finops"
            mock_cfg.auth_type = "databricks-cli"
            mock_cfg.databricks_cli_path = "databricks"
            mock_config_cls.return_value = mock_cfg

            auth_service.create_workspace_client(
                host="https://dbc-8e061b63-c3bf.cloud.databricks.com",
                cloud="aws",
                profile="aws-databricks-finops",
            )

            mock_config_cls.assert_called_once()
            cfg_kwargs = mock_config_cls.call_args.kwargs
            assert cfg_kwargs["host"] == "https://dbc-8e061b63-c3bf.cloud.databricks.com"
            assert cfg_kwargs["profile"] == "aws-databricks-finops"
            assert cfg_kwargs["auth_type"] == "databricks-cli"
            assert cfg_kwargs.get("databricks_cli_path") is not None

            assert mock_wc.call_count == 1
            assert mock_wc.call_args.kwargs["config"] is mock_cfg


def test_cloud_host_mismatch_rejection() -> None:
    """Verify cloud provider host mismatch throws DatabricksAuthError."""
    auth_service = DatabricksAuthService()

    # AWS cloud with Azure host
    with pytest.raises(DatabricksAuthError, match="Cloud provider mismatch"):
        auth_service.create_workspace_client(
            host="https://adb-123456789.16.azuredatabricks.net",
            cloud="aws",
        )

    # Azure cloud with AWS host
    with pytest.raises(DatabricksAuthError, match="Cloud provider mismatch"):
        auth_service.create_workspace_client(
            host="https://dbc-8e061b63-c3bf.cloud.databricks.com",
            cloud="azure",
        )


def test_production_fails_closed_without_sp() -> None:
    """Verify production environment refuses fallback to Azure CLI without SP credentials."""
    dummy_settings = Settings(
        databricks_client_id="",
        databricks_client_secret="",
        app_env="production",
        dev_auth_enabled=False,
        allow_demo_fixtures=False,
    )
    auth_service = DatabricksAuthService(settings=dummy_settings)

    with patch.dict(
        os.environ,
        {
            "DATABRICKS_CLIENT_ID": "",
            "DATABRICKS_CLIENT_SECRET": "",
            "APP_ENV": "production",
            "DEV_AUTH_ENABLED": "false",
            "ALLOW_DEMO_FIXTURES": "false",
        },
        clear=False,
    ):
        with pytest.raises(DatabricksAuthError, match="refusing silent fallback"):
            auth_service.create_workspace_client(
                host="https://adb-642006393507276.16.azuredatabricks.net",
                cloud="azure",
                environment="production",
            )


def test_workspace_registry_aws_profile() -> None:
    """Verify workspace registry correctly associates aws-databricks-finops profile."""
    svc = DatabricksWorkspaceService()
    conns = svc.list_connections()
    finops_conn = next((c for c in conns if c.connection_id == "databricks-finops-dev"), None)

    assert finops_conn is not None
    assert finops_conn.cloud == DatabricksCloud.AWS
    assert finops_conn.profile_name == "aws-databricks-finops"
    assert finops_conn.workspace_id == "2250283018608626"
    assert "aws-databricks-finops" in finops_conn.auth_method


@pytest.mark.skipif(
    os.environ.get("RUN_LIVE_DATABRICKS_TESTS") != "1",
    reason="Live Databricks workspace test; opt in with RUN_LIVE_DATABRICKS_TESTS=1 (external network, real identity).",
)
@pytest.mark.asyncio
async def test_live_aws_databricks_connection_and_discovery() -> None:
    """Live verification of test_connection and discovery for databricks-finops-dev."""
    svc = DatabricksWorkspaceService()

    # 1. Test connection
    test_res = await svc.test_connection("databricks-finops-dev")
    assert test_res.success is True
    assert test_res.status == DatabricksConnectionStatus.CONNECTED
    assert test_res.current_user == "pratik.bingewar@bizmetric.com"

    # 2. Test dynamic job discovery (querying the live workspace)
    disc = await svc.get_or_discover_workspace("databricks-finops-dev")
    assert disc.overall_status == "completed"
    assert disc.total_resources_count > 0

    jobs = [r for r in disc.resources if r.resource_type == "job"]
    assert len(jobs) == 9
    job_ids = {j.id for j in jobs}
    assert "58151609162413" in job_ids  # rsmigration
    assert "708312004108517" in job_ids  # jb_petro_frameworkLoad
