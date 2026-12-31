"""Regression tests for Databricks Method B (PAT) authentication & multi-unit billing."""

from __future__ import annotations

from collections.abc import Generator
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from cloud_recommender.core.config import Settings
from cloud_recommender.schemas.databricks import (
    DatabricksCloud,
    DatabricksConnectionUpsertRequest,
    DatabricksCredentialUpdateRequest,
)
from cloud_recommender.services.databricks.auth import (
    DatabricksAuthError,
    DatabricksAuthService,
)
from cloud_recommender.services.databricks.billing_ingestion_service import (  # type: ignore[attr-defined]
    BillingIngestionService,
    BillingPriceRecord,
    BillingUsageRecord,
)
from cloud_recommender.services.databricks.workspace_service import DatabricksWorkspaceService


@pytest.fixture(autouse=True)
def _reset_workspace_class_state() -> Generator[None, None, None]:
    DatabricksWorkspaceService._shared_workspaces.clear()
    DatabricksWorkspaceService._pat_credentials.clear()
    yield
    DatabricksWorkspaceService._shared_workspaces.clear()
    DatabricksWorkspaceService._pat_credentials.clear()


def _dev_settings() -> Settings:
    return Settings(
        app_env="development",
        connection_key_provider="local_file",
        databricks_aws_workspace_id="2250283018608626",
        databricks_aws_workspace_url="https://dbc-8e061b63-c3bf.cloud.databricks.com",
        databricks_aws_profile="aws-databricks-finops",
        databricks_aws_warehouse_id="49b83e4b7b4b75f2",
        _env_file=None,
    )


def test_scrub_sensitive_redacts_dapi_tokens() -> None:
    raw = "Authorization failed for token dapi1234567890abcdef1234567890abcd on host"
    scrubbed = DatabricksAuthService.scrub_sensitive(raw)
    assert "dapi1234567890abcdef1234567890abcd" not in scrubbed
    assert "[REDACTED_TOKEN]" in scrubbed


def test_pat_auth_uses_explicit_pat_without_cli_fallback() -> None:
    svc = DatabricksAuthService(settings=_dev_settings())
    with patch("cloud_recommender.services.databricks.auth.WorkspaceClient") as mock_wc:
        mock_wc.return_value = MagicMock()
        svc.create_workspace_client(
            host="https://dbc-8e061b63-c3bf.cloud.databricks.com",
            cloud="aws",
            profile="aws-databricks-finops",
            auth_type="pat",
            token="dapi_test_token_value_123456",
        )
        mock_wc.assert_called_once_with(
            host="https://dbc-8e061b63-c3bf.cloud.databricks.com",
            token="dapi_test_token_value_123456",
            auth_type="pat",
        )


def test_pat_auth_fails_closed_when_token_missing() -> None:
    svc = DatabricksAuthService(settings=_dev_settings())
    with pytest.raises(DatabricksAuthError, match="PAT"):
        svc.create_workspace_client(
            host="https://dbc-8e061b63-c3bf.cloud.databricks.com",
            cloud="aws",
            profile="aws-databricks-finops",
            auth_type="pat",
            token="   ",
        )


def test_cli_auth_backward_compatibility() -> None:
    svc = DatabricksAuthService(settings=_dev_settings())
    with (
        patch(
            "cloud_recommender.services.databricks.auth.find_databricks_cli_executable",
            return_value="databricks",
        ),
        patch("cloud_recommender.services.databricks.auth.Config") as mock_cfg,
        patch("cloud_recommender.services.databricks.auth.WorkspaceClient") as mock_wc,
    ):
        svc.create_workspace_client(
            host="https://dbc-8e061b63-c3bf.cloud.databricks.com",
            cloud="aws",
            profile="aws-databricks-finops",
        )
        mock_cfg.assert_called_once()
        assert mock_cfg.call_args.kwargs["auth_type"] == "databricks-cli"
        assert mock_cfg.call_args.kwargs["profile"] == "aws-databricks-finops"
        mock_wc.assert_called_once()


@pytest.mark.asyncio
async def test_encrypted_pat_storage_and_auth_method_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CONNECTION_KEY_PROVIDER", "local_file")
    DatabricksWorkspaceService._shared_workspaces.clear()
    DatabricksWorkspaceService._pat_credentials.clear()
    svc = DatabricksWorkspaceService(settings=_dev_settings())

    with patch.object(svc, "_persist_connection_to_db", return_value=None):
        saved = await svc.save_connection_payload(
            DatabricksConnectionUpsertRequest(
                connection_id="databricks-finops-dev",
                workspace_id="2250283018608626",
                workspace_name="AWS Databricks FinOps",
                workspace_url="https://dbc-8e061b63-c3bf.cloud.databricks.com",
                cloud=DatabricksCloud.AWS,
                auth_method="pat",
                warehouse_id="49b83e4b7b4b75f2",
                pat_token="dapi_secret_pat_987654321",  # type: ignore[arg-type]
                save_preference="session",
            ),
            owner_tid="bizmetric",
            owner_oid="admin",
            owner_key="bizmetric:admin",
        )
        assert saved.connection_id == "databricks-finops-dev"
        assert saved.auth_method == "pat"
        assert saved.has_stored_token is True
        # Ensure plaintext never stored in registry or credential dict
        raw_entry = svc._resolve_raw_connection("databricks-finops-dev")
        assert raw_entry is not None
        assert "dapi_secret_pat_987654321" not in repr(raw_entry)
        assert "dapi_secret_pat_987654321" not in repr(
            svc._pat_credentials["databricks-finops-dev"]
        )

        # Decrypt inside _resolve_auth_args
        auth_type, decrypted = svc._resolve_auth_args(raw_entry)
        assert auth_type == "pat"
        assert decrypted == "dapi_secret_pat_987654321"

        # Switch back to CLI OAuth preserves connection_id, workspace_id, warehouse_id
        switched = await svc.update_connection_credentials(
            "databricks-finops-dev",
            DatabricksCredentialUpdateRequest(
                auth_method="databricks-cli",
                profile_name="aws-databricks-finops",
                save_preference="session",
            ),
            owner_tid="bizmetric",
            owner_oid="admin",
            owner_key="bizmetric:admin",
        )
        assert switched.connection_id == "databricks-finops-dev"
        assert switched.workspace_id == "2250283018608626"
        assert switched.warehouse_id == "49b83e4b7b4b75f2"
        assert switched.auth_method == "databricks-cli"
        assert switched.has_stored_token is False


def test_billing_multi_unit_price_matching() -> None:
    svc = BillingIngestionService()
    prices = [
        BillingPriceRecord(
            cloud="AWS",
            sku_name="JOBS_SERVERLESS_COMPUTE",
            usage_unit="DBU",
            currency_code="USD",
            price_default=Decimal("0.30"),
            price_start_time="2026-01-01T00:00:00Z",
            price_end_time=None,
        ),
        BillingPriceRecord(
            cloud="AWS",
            sku_name="DELTA_STORAGE_DSU",
            usage_unit="DSU",
            currency_code="USD",
            price_default=Decimal("0.023"),
            price_start_time="2026-01-01T00:00:00Z",
            price_end_time=None,
        ),
        BillingPriceRecord(
            cloud="AWS",
            sku_name="NETWORK_EGRESS_GB",
            usage_unit="GB",
            currency_code="USD",
            price_default=Decimal("0.05"),
            price_start_time="2026-01-01T00:00:00Z",
            price_end_time=None,
        ),
    ]
    records = [
        BillingUsageRecord(
            record_id="rec-dbu-1",
            workspace_id="2250283018608626",
            cloud="AWS",
            usage_date="2026-10-01",
            usage_start_time="2026-10-01T00:00:00Z",
            usage_end_time="2026-10-01T01:00:00Z",
            sku_name="JOBS_SERVERLESS_COMPUTE",
            usage_unit="DBU",
            usage_quantity=Decimal("10"),
        ),
        BillingUsageRecord(
            record_id="rec-dsu-1",
            workspace_id="2250283018608626",
            cloud="AWS",
            usage_date="2026-10-01",
            usage_start_time="2026-10-01T00:00:00Z",
            usage_end_time="2026-10-01T01:00:00Z",
            sku_name="DELTA_STORAGE_DSU",
            usage_unit="DSU",
            usage_quantity=Decimal("2"),
        ),
        BillingUsageRecord(
            record_id="rec-gb-1",
            workspace_id="2250283018608626",
            cloud="AWS",
            usage_date="2026-10-01",
            usage_start_time="2026-10-01T00:00:00Z",
            usage_end_time="2026-10-01T01:00:00Z",
            sku_name="NETWORK_EGRESS_GB",
            usage_unit="GB",
            usage_quantity=Decimal("4"),
        ),
    ]
    svc._price_store = prices
    for r in records:
        svc._apply_price_matching(r)
    assert all(r.pricing_matched for r in records)
    assert records[0].effective_cost == Decimal("3.00")
    assert records[1].effective_cost == Decimal("0.046")
    assert records[2].effective_cost == Decimal("0.20")


@pytest.mark.asyncio
async def test_mixed_cloud_and_databricks_records_do_not_break_cloud_listing() -> None:
    from cloud_recommender.db.repositories.connection_repo import (
        InMemoryConnectionRepository,
        StoredConnection,
    )

    repo = InMemoryConnectionRepository()
    owner = "bizmetric:admin"
    await repo.add(
        StoredConnection(
            id="061000b0-3641-4fb7-a3e7-5b26cb9fcdae",
            owner_key=owner,
            provider="aws",
            auth_method="access_keys",
            name="Bizmetric AWS",
            scope_id="435305479688",
            credential_tenant_id="us-east-1",
            credential_client_id=None,
            secret_ciphertext=b"enc",
            secret_kid="local-1",
            integration_config={},
            last_validation=None,
            status="connected",
            created_at=None,  # type: ignore[arg-type]
            updated_at=None,  # type: ignore[arg-type]
            last_validated_at=None,
        )
    )
    await repo.add(
        StoredConnection(
            id="80763f2a-7db3-4485-8fda-3145eb1324f0",
            owner_key=owner,
            provider="databricks",
            auth_method="pat",
            name="AWS Databricks FinOps",
            scope_id="2250283018608626",
            credential_tenant_id=None,
            credential_client_id="databricks-finops-dev",
            secret_ciphertext=b"enc-pat",
            secret_kid="local-1",
            integration_config={"connection_id": "databricks-finops-dev"},
            last_validation=None,
            status="connected",
            created_at=None,  # type: ignore[arg-type]
            updated_at=None,  # type: ignore[arg-type]
            last_validated_at=None,
        )
    )
    listed = await repo.list(owner)
    assert [r.provider for r in listed] == ["aws"]
    assert await repo.count(owner) == 1
    assert await repo.get(owner, "80763f2a-7db3-4485-8fda-3145eb1324f0") is None


@pytest.mark.asyncio
async def test_pat_auth_method_not_overwritten_by_new_service_instance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CONNECTION_KEY_PROVIDER", "local_file")
    DatabricksWorkspaceService._shared_workspaces.clear()
    DatabricksWorkspaceService._pat_credentials.clear()
    svc1 = DatabricksWorkspaceService(settings=_dev_settings())

    with patch.object(svc1, "_persist_connection_to_db", return_value=None):
        await svc1.update_connection_credentials(
            "databricks-finops-dev",
            DatabricksCredentialUpdateRequest(
                auth_method="pat",
                pat_token="dapi_persisted_test_token_123456",  # type: ignore[arg-type]
                warehouse_id="49b83e4b7b4b75f2",
                save_preference="session",
            ),
            owner_tid="bizmetric",
            owner_oid="admin",
            owner_key="bizmetric:admin",
        )

    # New instance per FastAPI request must preserve PAT state instead of reverting to CLI
    svc2 = DatabricksWorkspaceService(settings=_dev_settings())
    conn = svc2.get_connection("databricks-finops-dev")
    assert conn is not None
    assert conn.auth_method == "pat"
    assert conn.profile_name is None
    assert conn.has_stored_token is True
    assert conn.warehouse_id == "49b83e4b7b4b75f2"


@pytest.mark.asyncio
async def test_cross_tenant_pat_isolation_refuses_other_owner_decrypt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CONNECTION_KEY_PROVIDER", "local_file")
    svc_a = DatabricksWorkspaceService(settings=_dev_settings())
    svc_a._owner_key = "tenant-a:user-a"
    with patch.object(svc_a, "_persist_connection_to_db", return_value=None):
        await svc_a.update_connection_credentials(
            "databricks-finops-dev",
            DatabricksCredentialUpdateRequest(
                auth_method="pat",
                pat_token="dapi_tenant_a_secret_token_999",  # type: ignore[arg-type]
                warehouse_id="49b83e4b7b4b75f2",
                save_preference="session",
            ),
            owner_tid="tenant-a",
            owner_oid="user-a",
            owner_key="tenant-a:user-a",
        )

    svc_b = DatabricksWorkspaceService(settings=_dev_settings())
    svc_b._owner_key = "tenant-b:user-b"
    raw = svc_b._resolve_raw_connection("databricks-finops-dev")
    assert raw is not None
    auth_type, token = svc_b._resolve_auth_args(raw)
    assert auth_type == "pat"
    assert token is None


@pytest.mark.asyncio
async def test_editing_unrelated_field_preserves_encrypted_pat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CONNECTION_KEY_PROVIDER", "local_file")
    svc = DatabricksWorkspaceService(settings=_dev_settings())
    svc._owner_key = "bizmetric:admin"
    with patch.object(svc, "_persist_connection_to_db", return_value=None):
        await svc.update_connection_credentials(
            "databricks-finops-dev",
            DatabricksCredentialUpdateRequest(
                auth_method="pat",
                pat_token="dapi_original_pat_token_12345",  # type: ignore[arg-type]
                warehouse_id="49b83e4b7b4b75f2",
                save_preference="session",
            ),
            owner_tid="bizmetric",
            owner_oid="admin",
            owner_key="bizmetric:admin",
        )
        # Update only warehouse_id without re-entering pat_token
        updated = await svc.update_connection_credentials(
            "databricks-finops-dev",
            DatabricksCredentialUpdateRequest(
                auth_method="pat",
                pat_token=None,
                warehouse_id="49b83e4b7b4b75f2",
                save_preference="session",
            ),
            owner_tid="bizmetric",
            owner_oid="admin",
            owner_key="bizmetric:admin",
        )
    assert updated.has_stored_token is True
    raw = svc._resolve_raw_connection("databricks-finops-dev")
    assert raw is not None
    auth_type, decrypted = svc._resolve_auth_args(raw)
    assert auth_type == "pat"
    assert decrypted == "dapi_original_pat_token_12345"
