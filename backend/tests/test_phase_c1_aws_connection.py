"""C1 — AWS CLI-Independent Connection, SecretStore, AssumeRole & Isolation tests."""

from __future__ import annotations

import re
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from cloud_recommender.core.config import Settings
from cloud_recommender.core.secret_vault import SecretUnavailableError
from cloud_recommender.main import create_app
from cloud_recommender.services.aws.auth_service import AwsAuthenticationError, AwsCredentials
from cloud_recommender.services.aws.connectivity_service import AwsConnectivityService
from cloud_recommender.services.connections.secret_store import (
    SessionOnlySecretStore,
    VaultBackedSecretStore,
)


def test_secret_store_production_fails_closed_without_keyvault() -> None:
    prod_settings = Settings(
        app_env="production",
        dev_auth_enabled=False,
        entra_auth_enabled=True,
        entra_tenant_id="11111111-1111-1111-1111-111111111111",
        entra_audience="api://finops",
        allow_demo_fixtures=False,
        connection_key_provider="local_file",
    )
    with pytest.raises(SecretUnavailableError):
        VaultBackedSecretStore(prod_settings)


def test_session_only_secret_store_isolation_and_delete() -> None:
    store = SessionOnlySecretStore(ttl_seconds=60)
    store.put("owner-a", "conn-1", '{"secret_access_key":"s1"}', {"scope_id": "111122223333"})
    assert store.get("owner-b", "conn-1") is None
    assert store.get("owner-a", "conn-1") is not None
    assert len(store.list_metadata("owner-a")) == 1
    assert store.list_metadata("owner-b") == []
    assert store.delete("owner-a", "conn-1") is True
    assert store.get("owner-a", "conn-1") is None


@pytest.mark.asyncio
async def test_aws_profile_blocked_in_production_and_role_bootstrap_required(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    svc = AwsConnectivityService()
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(AwsAuthenticationError) as exc_info:
        await svc.test_connection(auth_method="profile", profile_name="finops-dev")
    assert exc_info.value.error_code == "PROFILE_DISABLED_IN_PRODUCTION"

    monkeypatch.delenv("AWS_BOOTSTRAP_ACCESS_KEY_ID", raising=False)
    monkeypatch.delenv("AWS_BOOTSTRAP_SECRET_ACCESS_KEY", raising=False)
    with pytest.raises(AwsAuthenticationError) as role_exc:
        await svc.test_connection(
            auth_method="role_arn",
            role_arn="arn:aws:iam::123456789012:role/BizmetricReadOnly",
            external_id="ext-123",
        )
    assert role_exc.value.error_code == "ROLE_BOOTSTRAP_NOT_CONFIGURED"


@pytest.mark.asyncio
async def test_aws_access_keys_discovers_account_id_via_sts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    svc = AwsConnectivityService()

    async def fake_check_sts(_client: Any, creds: AwsCredentials, _region: str) -> Any:
        from cloud_recommender.schemas.aws import (
            AwsAccountIdentity,
            AwsServiceConnectivityState,
            AwsServiceStatus,
        )

        creds.account_id = "435305479688"
        creds.arn = "arn:aws:iam::435305479688:user/readonly-finops"
        return (
            AwsServiceStatus(
                service="sts",
                service_name="AWS STS",
                api_endpoint="sts.us-east-1.amazonaws.com",
                status=AwsServiceConnectivityState.SUCCESS,
                message="Verified via STS",
            ),
            AwsAccountIdentity(
                account_id="435305479688",
                arn="arn:aws:iam::435305479688:user/readonly-finops",
                user_id="AIDAEXAMPLE",
                auth_method="access_keys",
            ),
        )

    monkeypatch.setattr(svc, "check_sts", fake_check_sts)
    res = await svc.test_connection(
        account_id=None,
        default_region="us-east-1",
        auth_method="access_keys",
        access_key_id="AKIAIOSFODNN7EXAMPLE",
        secret_access_key="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
        include_discovery=False,
    )
    assert res.success is True
    assert res.account_id == "435305479688"
    assert "readonly-finops" in res.arn


@pytest.mark.asyncio
async def test_aws_bootstrap_status_endpoint() -> None:
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/api/v1/connections/aws/bootstrap-status")
        assert res.status_code == 200
        body = res.json()
        assert "role_mode_configured" in body
        # 05.8-D authoritative HMAC External ID: bizmetric-<tenant>-<connection>-v<gen>-<digest>
        assert re.fullmatch(
            r"bizmetric-[A-Za-z0-9_-]{1,16}-[A-Za-z0-9_-]{1,12}-v\d+-[0-9a-f]{16,}",
            body["generated_external_id"],
        ), body["generated_external_id"]
        assert body["cli_profile_allowed"] is True
