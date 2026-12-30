"""Unit tests for shared authorized AWS credential resolution and HTTP 401/422 fixes."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from cloud_recommender.core.auth import AuthenticatedUser, owner_key_for
from cloud_recommender.schemas.aws import AwsDiscoveryResponse, AwsMonitoringSummary
from cloud_recommender.schemas.common import CloudProvider
from cloud_recommender.services.aws.auth_service import AwsCredentials
from cloud_recommender.services.aws.connectivity_service import (
    build_aws_credentials_from_record,
    resolve_authorized_aws_connection_and_credentials,
)
from cloud_recommender.services.inventory.aws_inventory import AwsInventoryService


def _make_user(sub: str = "user-1", tid: str = "tenant-a") -> AuthenticatedUser:
    return AuthenticatedUser(
        sub=sub,
        oid=sub,
        tid=tid,
        preferred_username="user@bizmetric.com",
        roles=["FinOpsAdmin"],
        scopes=["access_as_user"],
    )


def _make_conn_view(
    cid: str, scope_id: str, name: str = "Bizmetric AWS", provider: str = "aws"
) -> SimpleNamespace:
    return SimpleNamespace(
        id=cid,
        provider=provider,
        scope_id=scope_id,
        name=name,
        status="connected",
        tenant_or_org_id="eu-north-1",
    )


def _make_stored_record(
    cid: str,
    scope_id: str,
    auth_method: str = "access_keys",
    region: str = "eu-north-1",
    integration_config: dict[str, Any] | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=cid,
        provider="aws",
        scope_id=scope_id,
        name="Bizmetric AWS",
        auth_method=auth_method,
        credential_tenant_id=region,
        credential_client_id=None,
        integration_config=integration_config or {},
    )


@pytest.mark.asyncio
async def test_build_aws_credentials_access_keys_with_session_token() -> None:
    record = _make_stored_record("conn-1", "435305479688", auth_method="access_keys")
    creds = await build_aws_credentials_from_record(
        record,
        {
            "access_key_id": "ASIAIOSFODNN7EXAMPLE",
            "secret_access_key": "secret-key",
            "session_token": "tok-123",
        },
    )
    assert creds.access_key_id == "ASIAIOSFODNN7EXAMPLE"
    assert creds.secret_access_key == "secret-key"
    assert creds.session_token == "tok-123"
    assert creds.account_id == "435305479688"


@pytest.mark.asyncio
async def test_build_aws_credentials_cross_account_role_uses_assume_role() -> None:
    record = _make_stored_record(
        "conn-role",
        "435305479688",
        auth_method="cross_account_role",
        integration_config={
            "role_arn": "arn:aws:iam::435305479688:role/FinOpsReadOnly",
            "external_id": "ext-123",
        },
    )
    auth_svc = MagicMock()
    expected = AwsCredentials(
        access_key_id="ASIATEMP123",
        secret_access_key="temp-secret",
        session_token="temp-token",
        account_id="435305479688",
        auth_method="role_arn",
    )
    auth_svc.assume_role = AsyncMock(return_value=expected)

    with patch(
        "cloud_recommender.services.aws.autonomous_auth.resolve_platform_bootstrap_credentials",
        return_value=("AKIABOOT", "boot-secret", None, "iam_bootstrap_env"),
    ):
        creds = await build_aws_credentials_from_record(record, {}, auth_svc)

    assert creds.access_key_id == "ASIATEMP123"
    auth_svc.assume_role.assert_awaited_once()


@pytest.mark.asyncio
async def test_resolve_by_connection_id_uses_resolve_authorized_connection() -> None:
    user = _make_user()
    owner = owner_key_for(user)
    manager = MagicMock()
    record = _make_stored_record("conn-1", "435305479688")
    manager.decrypt_aws_secret = AsyncMock(
        return_value=(record, {"access_key_id": "AKIA1", "secret_access_key": "SK1"})
    )

    with patch(
        "cloud_recommender.services.connections.authorization.resolve_authorized_connection",
        new=AsyncMock(return_value=SimpleNamespace(owner_key=owner, connection_id="conn-1")),
    ) as mock_auth:
        creds, resolved_rec = await resolve_authorized_aws_connection_and_credentials(
            manager=manager,
            owner_key=owner,
            connection_id="conn-1",
            user=user,
        )

    mock_auth.assert_awaited_once()
    assert resolved_rec.id == "conn-1"
    assert creds.access_key_id == "AKIA1"


@pytest.mark.asyncio
async def test_resolve_by_account_id_never_falls_back_to_finops_dev() -> None:
    user = _make_user()
    owner = owner_key_for(user)
    manager = MagicMock()
    manager.list = AsyncMock(return_value=[_make_conn_view("conn-other", "111111111111")])
    auth_svc = MagicMock()
    auth_svc.parse_profile_credentials.return_value = {
        "aws_access_key_id": "AKIAFINOPSDEV",
        "aws_secret_access_key": "dev-secret",
    }

    with pytest.raises(HTTPException) as exc_info:
        await resolve_authorized_aws_connection_and_credentials(
            manager=manager,
            owner_key=owner,
            connection_id=None,
            account_id="435305479688",
            user=user,
            auth_service=auth_svc,
        )

    assert exc_info.value.status_code == 401
    auth_svc.parse_profile_credentials.assert_not_called()


@pytest.mark.asyncio
async def test_aws_inventory_list_and_analyze_use_saved_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.delenv("AWS_ACCESS_KEY_ID", raising=False)

    user = _make_user()
    owner = owner_key_for(user)
    manager = MagicMock()
    manager.list = AsyncMock(return_value=[_make_conn_view("conn-biz", "435305479688")])
    record = _make_stored_record("conn-biz", "435305479688")
    manager.decrypt_aws_secret = AsyncMock(
        return_value=(record, {"access_key_id": "AKIA1", "secret_access_key": "SK1"})
    )

    conn_svc = MagicMock()
    conn_svc.auth_service = MagicMock()
    conn_svc.discover_resources = AsyncMock(
        return_value=AwsDiscoveryResponse(
            account_id="435305479688",
            default_region="eu-north-1",
            scanned_regions=["eu-north-1"],
            total_resources=0,
            resources=[],
            findings=[],
            monitoring=AwsMonitoringSummary(
                available_metrics_count=0, alarms_count=0, message="ok"
            ),
            services_status=[],
        )
    )

    inv = AwsInventoryService(connectivity_service=conn_svc)
    with patch(
        "cloud_recommender.services.connections.authorization.resolve_authorized_connection",
        new=AsyncMock(return_value=SimpleNamespace(owner_key=owner, connection_id="conn-biz")),
    ):
        accounts = await inv.list_accounts(owner_key=owner, manager=manager)
        assert len(accounts) == 1
        assert accounts[0].provider == CloudProvider.AWS
        assert accounts[0].scope_id == "435305479688"

        analysis = await inv.analyze_account(
            account_id="435305479688",
            owner_key=owner,
            user=user,
            manager=manager,
        )

    assert analysis.data_source == "live_authenticated"
    called_creds = conn_svc.discover_resources.call_args.kwargs["creds"]
    assert isinstance(called_creds, AwsCredentials)
    assert called_creds.access_key_id == "AKIA1"
