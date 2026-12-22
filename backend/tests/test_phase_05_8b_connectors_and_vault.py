"""Phase 05.8b — Databricks Connector & AWS Credential Recovery Verification tests."""

from __future__ import annotations

import base64
import json
import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from cloud_recommender.core.config import Settings
from cloud_recommender.core.secret_vault import VaultError
from cloud_recommender.db.models import CloudConnectionModel
from cloud_recommender.db.repositories.connection_repo import (
    CLOUD_INFRA_PROVIDERS,
    InMemoryConnectionRepository,
    StoredConnection,
)
from cloud_recommender.db.session import get_session_factory
from cloud_recommender.schemas.databricks import (
    DatabricksCloud,
    DatabricksConnectionStatus,
    DatabricksConnectionTestRequest,
    DatabricksCredentialUpdateRequest,
)
from cloud_recommender.services.connections.secret_store import VaultBackedSecretStore
from cloud_recommender.services.databricks.workspace_service import DatabricksWorkspaceService


@pytest.fixture(autouse=True)
def _reset_databricks_shared_state() -> Iterator[None]:
    """Ensure process-shared Databricks caches do not leak between unit tests."""
    DatabricksWorkspaceService._shared_workspaces.clear()
    DatabricksWorkspaceService._pat_credentials.clear()
    DatabricksWorkspaceService._discovery_cache.clear()
    yield
    DatabricksWorkspaceService._shared_workspaces.clear()
    DatabricksWorkspaceService._pat_credentials.clear()
    DatabricksWorkspaceService._discovery_cache.clear()


def _local_settings() -> Settings:
    return Settings(
        app_env="development",
        connection_key_provider="local_file",
        databricks_auth_type="",
        databricks_profile="",
    )


@pytest.mark.asyncio
async def test_aws_databricks_pat_recovery_with_synthetic_row_app_and_worker_paths() -> None:
    """Deterministic twin of the live test: a synthetic encrypted PAT row (no real data, no network)
    is recovered through the normal app path (sync_from_db) and the worker path (_owner_key=None)."""
    settings = _local_settings()
    row_id = uuid.uuid4()
    owner_tid, owner_oid = "tenant-synthetic", "user-synthetic"
    secret_pat = "dapi" + "0123456789abcdef" * 2  # synthetic; never a real token
    store = VaultBackedSecretStore(settings)
    ciphertext, kid = store.encrypt_secret(secret_pat, str(row_id), f"{owner_tid}:{owner_oid}")

    fake_row = MagicMock(spec=CloudConnectionModel)
    fake_row.id = row_id
    fake_row.owner_tid = owner_tid
    fake_row.owner_oid = owner_oid
    fake_row.scope_id = "2250283018608626"
    fake_row.credential_client_id = "databricks-finops-dev"
    fake_row.auth_method = "pat"
    fake_row.name = "Synthetic AWS Databricks"
    fake_row.secret_ciphertext = ciphertext
    fake_row.secret_kid = kid
    fake_row.integration_config = {
        "cloud": "aws",
        "workspace_url": "https://dbc-synthetic.cloud.databricks.com",
        "environment": "development",
    }
    fake_row.last_validated_at = None
    fake_row.status = "connected"
    fake_row.created_at = datetime.now(UTC)
    fake_row.updated_at = datetime.now(UTC)
    fake_result = MagicMock()
    fake_result.scalars.return_value.all.return_value = [fake_row]
    fake_session = AsyncMock()
    fake_session.execute = AsyncMock(return_value=fake_result)
    fake_ctx = AsyncMock()
    fake_ctx.__aenter__ = AsyncMock(return_value=fake_session)
    fake_ctx.__aexit__ = AsyncMock(return_value=False)

    svc = DatabricksWorkspaceService(settings=settings)
    with patch(
        "cloud_recommender.services.databricks.workspace_service.get_session_factory",
        return_value=lambda: fake_ctx,
    ):
        await svc.sync_from_db(owner_tid, owner_oid)
    raw = svc._resolve_raw_connection("2250283018608626")
    assert raw is not None and raw["auth_method"] == "pat"
    auth_type, decrypted = svc._resolve_auth_args(raw)
    assert (auth_type, decrypted) == ("pat", secret_pat)

    worker_svc = DatabricksWorkspaceService(settings=settings)
    assert worker_svc._owner_key is None
    assert worker_svc._resolve_auth_args(raw) == ("pat", secret_pat)


@pytest.mark.live("RUN_LIVE_DATABRICKS_TESTS", "RUN_LIVE_DB_TESTS")
@pytest.mark.asyncio
async def test_aws_databricks_pat_recovery_from_postgres_and_live_rest() -> None:
    """Verify normal app code path decrypts stored AWS Databricks PAT (2250283018608626) from PG."""
    try:
        session_factory = get_session_factory()
        async with session_factory() as session:
            stmt = select(CloudConnectionModel).where(
                CloudConnectionModel.provider == "databricks",
                CloudConnectionModel.scope_id == "2250283018608626",
            )
            row = (await session.execute(stmt)).scalars().first()
    except Exception as exc:
        pytest.skip(f"PostgreSQL unavailable in this environment: {exc}")
        return

    if row is None or not row.secret_ciphertext or not row.secret_kid:
        pytest.skip("AWS Databricks PAT row (2250283018608626) not present in PostgreSQL.")
        return

    # 1. Normal app code path: sync_from_db using owner_tid/owner_oid from the DB row
    svc = DatabricksWorkspaceService(settings=_local_settings())
    await svc.sync_from_db(row.owner_tid, row.owner_oid)

    raw = svc._resolve_raw_connection("2250283018608626")
    assert raw is not None
    assert raw["auth_method"] == "pat"

    auth_type, decrypted_pat = svc._resolve_auth_args(raw)
    assert auth_type == "pat"
    assert isinstance(decrypted_pat, str) and len(decrypted_pat) > 0

    # 2. Background worker retrieval: fresh service instance with no caller user (_owner_key=None)
    worker_svc = DatabricksWorkspaceService(settings=_local_settings())
    assert worker_svc._owner_key is None
    worker_auth, worker_pat = worker_svc._resolve_auth_args(raw)
    assert worker_auth == "pat"
    assert worker_pat == decrypted_pat

    # 3. Live test_connection & read-only REST clusters/list check (network-dependent)
    workspace_url = str(raw["workspace_url"]).rstrip("/")
    try:
        resp = httpx.get(
            f"{workspace_url}/api/2.0/clusters/list",
            headers={"Authorization": f"Bearer {decrypted_pat}"},
            timeout=10.0,
        )
    except httpx.HTTPError as net_exc:
        pytest.skip(f"Live AWS Databricks network unreachable: {net_exc}")
        return

    assert resp.status_code == 200, f"Expected HTTP 200 from clusters/list, got {resp.status_code}"
    test_res = await svc.test_connection(raw["connection_id"])
    assert test_res.success is True
    assert test_res.status == DatabricksConnectionStatus.CONNECTED


@pytest.mark.asyncio
async def test_sync_from_db_resolves_aad_fallback_to_row_id() -> None:
    """When integration_config lacks connection_id, sync_from_db uses str(row.id) as AAD."""
    settings = _local_settings()
    row_id = uuid.uuid4()
    owner_tid = "tenant-fallback"
    owner_oid = "user-fallback"
    owner_key = f"{owner_tid}:{owner_oid}"
    secret_pat = "dapi_row_id_aad_fallback_token"

    store = VaultBackedSecretStore(settings)
    ciphertext, kid = store.encrypt_secret(secret_pat, str(row_id), owner_key)

    fake_row = MagicMock(spec=CloudConnectionModel)
    fake_row.id = row_id
    fake_row.owner_tid = owner_tid
    fake_row.owner_oid = owner_oid
    fake_row.scope_id = "999000111222"
    fake_row.credential_client_id = "custom-dbx-alias"
    fake_row.auth_method = "pat"
    fake_row.name = "Custom Fallback Workspace"
    fake_row.secret_ciphertext = ciphertext
    fake_row.secret_kid = kid
    fake_row.integration_config = {
        "cloud": "aws",
        "workspace_url": "https://dbc-fallback.cloud.databricks.com",
        "environment": "development",
    }
    fake_row.last_validated_at = None
    fake_row.status = "connected"
    fake_row.created_at = datetime.now(UTC)
    fake_row.updated_at = datetime.now(UTC)

    fake_result = MagicMock()
    fake_result.scalars.return_value.all.return_value = [fake_row]
    fake_session = AsyncMock()
    fake_session.execute = AsyncMock(return_value=fake_result)
    fake_ctx = AsyncMock()
    fake_ctx.__aenter__ = AsyncMock(return_value=fake_session)
    fake_ctx.__aexit__ = AsyncMock(return_value=False)

    svc = DatabricksWorkspaceService(settings=settings)
    with patch(
        "cloud_recommender.services.databricks.workspace_service.get_session_factory",
        return_value=lambda: fake_ctx,
    ):
        await svc.sync_from_db(owner_tid, owner_oid)

    raw = svc._resolve_raw_connection("999000111222")
    assert raw is not None
    auth_type, decrypted = svc._resolve_auth_args(raw)
    assert auth_type == "pat"
    assert decrypted == secret_pat


@pytest.mark.asyncio
async def test_credential_rotation_compatibility_in_memory() -> None:
    """Verify key-ring rotation decrypts old kid and re-encrypts with new active kid without DB mutation."""
    k1_b64 = base64.b64encode(os.urandom(32)).decode("ascii")
    k2_b64 = base64.b64encode(os.urandom(32)).decode("ascii")

    settings_v1 = Settings(
        app_env="development",
        connection_key_provider="env",
        connection_encryption_keys=SecretStr(json.dumps({"k1": k1_b64})),
        connection_active_key_id="k1",
        databricks_auth_type="",
        databricks_profile="",
    )
    svc_v1 = DatabricksWorkspaceService(settings=settings_v1)
    svc_v1._owner_key = "bizmetric:admin"

    with patch.object(svc_v1, "_persist_connection_to_db", new_callable=AsyncMock) as mock_persist:
        await svc_v1.update_connection_credentials(
            "databricks-finops-dev",
            DatabricksCredentialUpdateRequest(
                auth_method="pat",
                pat_token=SecretStr("dapi_rotate_me_123456"),
                save_preference="session",
            ),
            owner_tid="bizmetric",
            owner_oid="admin",
            owner_key="bizmetric:admin",
        )
        mock_persist.assert_not_awaited()

    assert DatabricksWorkspaceService._pat_credentials["databricks-finops-dev"]["kid"] == "k1"

    # Rotate to k2 while keeping k1 in key ring
    settings_v2 = Settings(
        app_env="development",
        connection_key_provider="env",
        connection_encryption_keys=SecretStr(json.dumps({"k1": k1_b64, "k2": k2_b64})),
        connection_active_key_id="k2",
        databricks_auth_type="",
        databricks_profile="",
    )
    svc_v2 = DatabricksWorkspaceService(settings=settings_v2)
    svc_v2._owner_key = "bizmetric:admin"

    raw = svc_v2._resolve_raw_connection("databricks-finops-dev")
    assert raw is not None
    # Old k1 ciphertext still decrypts under v2 key ring
    auth_type, decrypted_old = svc_v2._resolve_auth_args(raw)
    assert auth_type == "pat"
    assert decrypted_old == "dapi_rotate_me_123456"

    # Re-encrypt in memory using new active key k2
    with patch.object(
        svc_v2, "_persist_connection_to_db", new_callable=AsyncMock
    ) as mock_persist_v2:
        await svc_v2.update_connection_credentials(
            "databricks-finops-dev",
            DatabricksCredentialUpdateRequest(
                auth_method="pat",
                pat_token=SecretStr(decrypted_old),
                save_preference="session",
            ),
            owner_tid="bizmetric",
            owner_oid="admin",
            owner_key="bizmetric:admin",
        )
        mock_persist_v2.assert_not_awaited()

    assert DatabricksWorkspaceService._pat_credentials["databricks-finops-dev"]["kid"] == "k2"
    _, decrypted_new = svc_v2._resolve_auth_args(raw)
    assert decrypted_new == "dapi_rotate_me_123456"


@pytest.mark.asyncio
async def test_cross_tenant_refusal_on_decrypt_and_test_connection() -> None:
    """Verify a different owner_key cannot decrypt or use another tenant's stored PAT."""
    settings = _local_settings()
    svc_a = DatabricksWorkspaceService(settings=settings)
    svc_a._owner_key = "tenant-a:user-a"

    with patch.object(svc_a, "_persist_connection_to_db", new_callable=AsyncMock):
        await svc_a.update_connection_credentials(
            "databricks-finops-dev",
            DatabricksCredentialUpdateRequest(
                auth_method="pat",
                pat_token=SecretStr("dapi_tenant_a_only_token"),
                save_preference="session",
            ),
            owner_tid="tenant-a",
            owner_oid="user-a",
            owner_key="tenant-a:user-a",
        )

    # Tenant B attempts to decrypt / resolve / test_connection
    svc_b = DatabricksWorkspaceService(settings=settings)
    svc_b._owner_key = "tenant-b:user-b"

    assert svc_b._decrypt_pat("databricks-finops-dev") is None
    raw = svc_b._resolve_raw_connection("databricks-finops-dev")
    assert raw is not None
    auth_type, token = svc_b._resolve_auth_args(raw)
    assert auth_type == "pat"
    assert token is None

    res_b = await svc_b.test_connection("databricks-finops-dev")
    assert res_b.success is False
    assert res_b.status in (
        DatabricksConnectionStatus.AUTH_FAILED,
        DatabricksConnectionStatus.CONNECTION_ERROR,
    )
    assert "required when auth_type='pat'" in res_b.details

    # Direct test_connection_payload with Tenant B owner_key also refuses Tenant A's PAT
    payload_res = await svc_b.test_connection_payload(
        DatabricksConnectionTestRequest(
            connection_id="databricks-finops-dev",
            workspace_id="2250283018608626",
            workspace_url="https://dbc-8e061b63-c3bf.cloud.databricks.com",
            cloud=DatabricksCloud.AWS,
            auth_method="pat",
        ),
        owner_key="tenant-b:user-b",
    )
    assert payload_res.success is False

    # VaultBackedSecretStore AAD binding also rejects mismatched owner_key
    cred = DatabricksWorkspaceService._pat_credentials["databricks-finops-dev"]
    store = VaultBackedSecretStore(settings)
    with pytest.raises(VaultError):
        store.decrypt_secret(
            cred["ciphertext"],
            cred["kid"],
            "databricks-finops-dev",
            "tenant-b:user-b",
        )


@pytest.mark.asyncio
async def test_azure_databricks_and_native_azure_isolation() -> None:
    """Verify native Azure (Entra/SP) and Azure Databricks (PAT/OAuth) remain 100% independent."""
    assert "databricks" not in CLOUD_INFRA_PROVIDERS
    assert "azure" in CLOUD_INFRA_PROVIDERS

    repo = InMemoryConnectionRepository()
    owner_key = "tenant-x:user-x"
    await repo.add(
        StoredConnection(
            id=str(uuid.uuid4()),
            owner_key=owner_key,
            provider="azure",
            auth_method="service_principal",
            name="Native Azure Subscription",
            scope_id="sub-1234",
            credential_tenant_id="tenant-x",
            credential_client_id="sp-client-123",
        )
    )
    await repo.add(
        StoredConnection(
            id=str(uuid.uuid4()),
            owner_key=owner_key,
            provider="databricks",
            auth_method="pat",
            name="Should Be Excluded From Infra Repo",
            scope_id="642006393507276",
        )
    )

    infra_conns = await repo.list(owner_key)
    assert len(infra_conns) == 1
    assert infra_conns[0].provider == "azure"
    assert infra_conns[0].auth_method == "service_principal"

    # DatabricksWorkspaceService manages Azure Databricks independently
    svc = DatabricksWorkspaceService(settings=_local_settings())
    dbx_conns = svc.list_connections()
    azure_dbx = [c for c in dbx_conns if c.cloud == DatabricksCloud.AZURE]
    assert len(azure_dbx) >= 1
    raw_az_dbx = svc._resolve_raw_connection(azure_dbx[0].connection_id)
    assert raw_az_dbx is not None
    # Non-PAT Azure Databricks does not pull native Azure SP secrets
    auth_type, pat = svc._resolve_auth_args(raw_az_dbx)
    assert auth_type is None
    assert pat is None
