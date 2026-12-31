"""Phase 05.8-C: Live 4-Connection Backend & Worker Credential Resolution Verification."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import text

from cloud_recommender.core.config import Settings
from cloud_recommender.db.session import close_db_engine, get_session_factory
from cloud_recommender.services.aws.connectivity_service import AwsConnectivityService
from cloud_recommender.services.azure_live.credentials import acquire_cli_token
from cloud_recommender.services.connections.secret_store import VaultBackedSecretStore
from cloud_recommender.services.databricks.workspace_service import DatabricksWorkspaceService


def _local_dev_service(monkeypatch: pytest.MonkeyPatch) -> DatabricksWorkspaceService:
    monkeypatch.delenv("CONNECTION_ENCRYPTION_KEYS", raising=False)
    monkeypatch.delenv("CONNECTION_KEY_PROVIDER", raising=False)
    dev_settings = Settings(app_env="development")
    monkeypatch.setattr(
        "cloud_recommender.services.connections.secret_store.get_settings",
        lambda: dev_settings,
        raising=False,
    )
    svc = DatabricksWorkspaceService()
    svc._vault_store = VaultBackedSecretStore(dev_settings)
    return svc


@pytest.mark.live("RUN_LIVE_DATABRICKS_TESTS")
@pytest.mark.asyncio
async def test_phase_05_8c_aws_databricks_backend_and_worker_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify AWS Databricks connection decrypts and passes live REST test via backend & worker."""
    await close_db_engine()
    svc = _local_dev_service(monkeypatch)
    await svc.sync_from_db("bizmetric", "admin")
    res = await svc.test_connection("databricks-finops-dev")
    assert res.status == "connected"
    assert res.workspace_id == "2250283018608626"

    # Worker-mode path (_owner_key=None after sync_from_db)
    worker_svc = _local_dev_service(monkeypatch)
    await worker_svc.sync_from_db("bizmetric", "admin")
    worker_svc._owner_key = None
    auth_type, token = worker_svc._resolve_auth_args(
        worker_svc._workspaces["databricks-finops-dev"]
    )
    assert auth_type == "pat"
    assert token


@pytest.mark.live("RUN_LIVE_DATABRICKS_TESTS")
@pytest.mark.asyncio
async def test_phase_05_8c_azure_databricks_backend_worker_and_live_discovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Azure Databricks updated PAT passes live REST test and workspace discovery."""
    await close_db_engine()
    svc = _local_dev_service(monkeypatch)
    await svc.sync_from_db("bizmetric", "admin")
    res = await svc.test_connection("databricks-azure-dev")
    assert res.status == "connected"
    assert res.workspace_id == "642006393507276"

    disc = await svc.get_or_discover_workspace("databricks-azure-dev")
    assert str(disc.data_status).upper() == "LIVE"
    assert disc.total_resources_count > 0

    # Worker-mode path (_owner_key=None)
    worker_svc = _local_dev_service(monkeypatch)
    await worker_svc.sync_from_db("bizmetric", "admin")
    worker_svc._owner_key = None
    auth_type, token = worker_svc._resolve_auth_args(worker_svc._workspaces["databricks-azure-dev"])
    assert auth_type == "pat"
    assert token


@pytest.mark.live("RUN_LIVE_PROVIDER_TESTS")
@pytest.mark.asyncio
async def test_phase_05_8c_native_aws_profile_backend_resolution() -> None:
    """Verify Native AWS 'aws_profile' auth_method works via AwsConnectivityService.

    Live: calls real STS/EC2/S3 through the dev CLI profile (needs an active provider session).
    """
    aws_svc = AwsConnectivityService()
    res = await aws_svc.test_connection(
        auth_method="aws_profile",
        profile_name="finops-dev",
        default_region="eu-north-1",
        include_discovery=True,
    )
    assert res.success is True
    assert res.overall_status == "Connected"
    assert res.account_id == "435305479688"
    service_map = {s.service: s for s in res.services}
    assert service_map["sts"].status.value == "SUCCESS"
    assert service_map["ec2"].status.value == "SUCCESS"
    assert service_map["s3"].status.value == "SUCCESS"


@pytest.mark.live("RUN_LIVE_PROVIDER_TESTS")
@pytest.mark.asyncio
async def test_phase_05_8c_native_azure_cli_arm_discovery() -> None:
    """Verify Native Azure CLI token resolves and discovers 24 resources across 2 resource groups."""
    tok = acquire_cli_token()
    assert len(tok.value) > 20
    sub_id = "9636348b-8445-4441-94d2-f6191f131721"
    async with httpx.AsyncClient(timeout=20.0) as client:
        res_r = await client.get(
            f"https://management.azure.com/subscriptions/{sub_id}/resources?api-version=2021-04-01",
            headers={"Authorization": f"Bearer {tok.value}"},
        )
        rgs_r = await client.get(
            f"https://management.azure.com/subscriptions/{sub_id}/resourcegroups?api-version=2021-04-01",
            headers={"Authorization": f"Bearer {tok.value}"},
        )
    assert res_r.status_code == 200
    assert rgs_r.status_code == 200
    assert len(res_r.json().get("value", [])) == 24
    assert len(rgs_r.json().get("value", [])) == 2


@pytest.mark.live("RUN_LIVE_DB_TESTS")
@pytest.mark.asyncio
async def test_phase_05_8c_existing_connections_preserved_in_postgres() -> None:
    """Verify existing cloud_connections rows remain intact and were not reset/overwritten."""
    await close_db_engine()
    sf = get_session_factory()
    async with sf() as s:
        rows = (
            (
                await s.execute(
                    text(
                        "SELECT id::text, provider, auth_method, scope_id "
                        "FROM cloud_connections WHERE owner_tid = 'bizmetric'"
                    )
                )
            )
            .mappings()
            .all()
        )
    by_id = {r["id"]: r for r in rows}
    assert "80763f2a-7db3-4485-8fda-3145eb1324f0" in by_id
    assert "1ec77f73-1e5f-4c35-9f61-4be85beaba82" in by_id
    assert "061000b0-3641-4fb7-a3e7-5b26cb9fcdae" in by_id
    assert "9636348b-8445-4441-94d2-f6191f131721" in by_id
