"""P0.4 regression matrix for AWS, Azure, and Security connection authentication."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException

from cloud_recommender.core.config import Settings
from cloud_recommender.core.secret_vault import (
    CredentialCipher,
    KeyRing,
    LocalFileKeyProvider,
)
from cloud_recommender.db.repositories.connection_repo import (
    DuplicateConnectionError,
    StoredConnection,
)
from cloud_recommender.schemas.aws import AwsTestConnectionResponse
from cloud_recommender.schemas.common import CloudProvider
from cloud_recommender.schemas.connections import CreateConnectionRequest
from cloud_recommender.services.aws.auth_service import (
    AwsAuthenticationError,
    AwsAuthService,
    AwsCredentials,
)
from cloud_recommender.services.aws.sigv4 import sign_aws_request
from cloud_recommender.services.connections.connection_manager import ConnectionManager


class _MemRepo:
    def __init__(self) -> None:
        self._rows: dict[str, StoredConnection] = {}

    async def add(self, record: StoredConnection) -> StoredConnection:
        for r in self._rows.values():
            if (
                r.owner_key == record.owner_key
                and r.provider == record.provider
                and r.scope_id == record.scope_id
                and r.credential_client_id == record.credential_client_id
            ):
                raise DuplicateConnectionError("duplicate")
        self._rows[record.id] = record
        return record

    async def update(self, record: StoredConnection) -> StoredConnection:
        self._rows[record.id] = record
        return record

    async def get(self, owner_key: str, connection_id: str) -> StoredConnection | None:
        rec = self._rows.get(connection_id)
        if rec and rec.owner_key == owner_key:
            return rec
        return None

    async def list(self, owner_key: str) -> list[StoredConnection]:
        return [r for r in self._rows.values() if r.owner_key == owner_key]

    async def count(self, owner_key: str) -> int:
        return sum(1 for r in self._rows.values() if r.owner_key == owner_key)

    async def delete(self, owner_key: str, connection_id: str) -> bool:
        rec = self._rows.get(connection_id)
        if rec and rec.owner_key == owner_key:
            del self._rows[connection_id]
            return True
        return False


def _sts_ok_transport(account_id: str = "435305479688") -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("authorization", "").startswith("AWS4-HMAC-SHA256")
        return httpx.Response(
            200,
            json={
                "GetCallerIdentityResponse": {
                    "GetCallerIdentityResult": {
                        "Account": account_id,
                        "Arn": f"arn:aws:iam::{account_id}:user/finops",
                        "UserId": "AIDATEST",
                    }
                }
            },
        )

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_a1_a5_aws_sts_sigv4_and_error_classification() -> None:
    svc = AwsAuthService()

    # A1: Valid temporary credentials include x-amz-security-token
    headers = sign_aws_request(
        method="POST",
        url="https://sts.us-east-1.amazonaws.com/",
        headers={"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"},
        body="Action=GetCallerIdentity&Version=2011-06-15",
        access_key_id="ASIATESTKEY12345678 ",
        secret_access_key="secretkey1234567890 ",
        region="us-east-1",
        service="sts",
        session_token="tok-abc\n",
    )
    assert headers["x-amz-security-token"] == "tok-abc"
    assert "x-amz-security-token" in headers["Authorization"]

    async with httpx.AsyncClient(transport=_sts_ok_transport()) as client:
        acct, arn, _ = await svc.get_caller_identity(
            client,
            AwsCredentials(
                access_key_id="ASIATESTKEY12345678",
                secret_access_key="secretkey1234567890",
                session_token="tok-abc",
            ),
            region="us-east-1",
        )
    assert acct == "435305479688"
    assert arn.endswith(":user/finops")

    # A4: Missing session token for ASIA... temporary key
    async with httpx.AsyncClient(transport=_sts_ok_transport()) as client:
        with pytest.raises(AwsAuthenticationError) as exc_missing:
            await svc.get_caller_identity(
                client,
                AwsCredentials(access_key_id="ASIATESTKEY12345678", secret_access_key="secret"),
            )
        assert exc_missing.value.error_code == "AWS_SESSION_TOKEN_MISSING"

    # A3: Expired token
    expired_transport = httpx.MockTransport(
        lambda _req: httpx.Response(403, text="<Error><Code>ExpiredToken</Code></Error>")
    )
    async with httpx.AsyncClient(transport=expired_transport) as client:
        with pytest.raises(AwsAuthenticationError) as exc_exp:
            await svc.get_caller_identity(
                client,
                AwsCredentials(
                    access_key_id="ASIATESTKEY12345678",
                    secret_access_key="secret",
                    session_token="expired",
                ),
            )
        assert exc_exp.value.error_code == "AWS_SESSION_EXPIRED"

    # A5: SignatureDoesNotMatch & InvalidClientTokenId
    sig_transport = httpx.MockTransport(
        lambda _req: httpx.Response(403, text="<Error><Code>SignatureDoesNotMatch</Code></Error>")
    )
    async with httpx.AsyncClient(transport=sig_transport) as client:
        with pytest.raises(AwsAuthenticationError) as exc_sig:
            await svc.get_caller_identity(
                client, AwsCredentials(access_key_id="AKIATESTKEY12345678", secret_access_key="bad")
            )
        assert exc_sig.value.error_code == "AWS_SIGNATURE_INVALID"

    inv_transport = httpx.MockTransport(
        lambda _req: httpx.Response(403, text="<Error><Code>InvalidClientTokenId</Code></Error>")
    )
    async with httpx.AsyncClient(transport=inv_transport) as client:
        with pytest.raises(AwsAuthenticationError) as exc_inv:
            await svc.get_caller_identity(
                client, AwsCredentials(access_key_id="AKIABADKEY123456789", secret_access_key="bad")
            )
        assert exc_inv.value.error_code == "AWS_INVALID_CREDENTIALS"


@pytest.mark.asyncio
async def test_a6_a9_aws_unreadable_replacement_uuid_and_restart_persistence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key_file = tmp_path / "connection.key"
    repo = _MemRepo()
    mgr1 = ConnectionManager(
        repo=repo,
        cipher_factory=lambda: CredentialCipher(LocalFileKeyProvider(key_file).load()),
        settings=Settings(),
    )

    conn_id = "061000b0-3641-4fb7-a3e7-5b26cb9fcdae"
    # Encrypt under old owner AAD so current owner cannot decrypt (A7)
    old_ct, old_kid = CredentialCipher(LocalFileKeyProvider(key_file).load()).encrypt(
        json.dumps({"auth_method": "profile"}), conn_id, "org:bizmetric:user:admin"
    )
    await repo.add(
        StoredConnection(
            id=conn_id,
            owner_key="bizmetric:admin",
            provider=CloudProvider.AWS,
            auth_method="profile",
            name="Bizmetric AWS",
            scope_id="435305479688",
            secret_ciphertext=old_ct,
            secret_kid=old_kid,
            status="connected",
        )
    )

    with pytest.raises(HTTPException) as exc_unreadable:
        await mgr1.decrypt_aws_secret("bizmetric:admin", conn_id)
    assert exc_unreadable.value.status_code == 409
    detail = exc_unreadable.value.detail
    assert isinstance(detail, dict)
    assert detail["error_code"] == "AWS_CREDENTIAL_UNREADABLE"

    from cloud_recommender.services.aws.connectivity_service import get_aws_connectivity_service

    svc = get_aws_connectivity_service()

    async def fake_mismatch(**_kwargs: object) -> AwsTestConnectionResponse:
        return AwsTestConnectionResponse(
            success=True,
            account_id="999999999999",
            arn="arn:aws:iam::999999999999:user/other",
            default_region="us-east-1",
            overall_status="Connected",
            message="ok",
        )

    monkeypatch.setattr(svc, "test_connection", fake_mismatch)
    # A6 + S6: Mismatched account rejected without overwriting existing record
    with pytest.raises(HTTPException) as exc_mm:
        await mgr1.renew_connection(
            "bizmetric:admin",
            conn_id,
            {
                "aws_access_key_id": "AKIAOTHER1234567890",
                "aws_secret_access_key": "secret1234567890",
            },
        )
    assert exc_mm.value.status_code == 409
    assert (await repo.get("bizmetric:admin", conn_id)).auth_method == "profile"

    async def fake_ok(**_kwargs: object) -> AwsTestConnectionResponse:
        return AwsTestConnectionResponse(
            success=True,
            account_id="435305479688",
            arn="arn:aws:iam::435305479688:user/pratik.bingewar@bizmetric.com",
            default_region="us-east-1",
            overall_status="Connected",
            message="ok",
        )

    monkeypatch.setattr(svc, "test_connection", fake_ok)
    renewed = await mgr1.renew_connection(
        "bizmetric:admin",
        conn_id,
        {
            "aws_access_key_id": "ASIATEST1234567890",
            "aws_secret_access_key": "newsecret1234567890",
            "aws_session_token": "session-tok-123",
            "aws_region": "us-east-1",
        },
    )
    assert renewed.id == conn_id
    assert renewed.auth_method == "access_keys"
    assert renewed.status == "connected"

    # A9: New manager after restart reads saved credentials with same LocalFileKeyProvider
    mgr2 = ConnectionManager(
        repo=repo,
        cipher_factory=lambda: CredentialCipher(LocalFileKeyProvider(key_file).load()),
        settings=Settings(),
    )
    rec, sec = await mgr2.decrypt_aws_secret("bizmetric:admin", conn_id)
    assert rec.id == conn_id
    assert sec["access_key_id"] == "ASIATEST1234567890"
    assert sec["session_token"] == "session-tok-123"


@pytest.mark.asyncio
async def test_z1_z8_s1_s4_azure_error_codes_and_isolation() -> None:
    sub_id = str(uuid.uuid4())
    tenant_id = str(uuid.uuid4())
    client_id = str(uuid.uuid4())

    def azure_err_transport(aadsts_code: str) -> httpx.MockTransport:
        return httpx.MockTransport(
            lambda _req: httpx.Response(
                400,
                json={"error": "invalid_client", "error_description": f"AADSTS{aadsts_code}: err"},
            )
        )

    repo = _MemRepo()

    def cipher() -> CredentialCipher:
        return CredentialCipher(KeyRing(active_kid="k1", keys={"k1": b"a" * 32}))

    for aadsts, expected_code in [
        ("7000215", "AZURE_INVALID_CLIENT_SECRET"),
        ("7000222", "AZURE_CLIENT_SECRET_EXPIRED"),
        ("90002", "AZURE_INVALID_TENANT"),
    ]:
        mgr = ConnectionManager(
            repo=repo,
            cipher_factory=cipher,
            settings=Settings(azure_authority_url="https://login.example.com"),
            transport=azure_err_transport(aadsts),
        )
        with pytest.raises(HTTPException) as exc:
            await mgr.create(
                "bizmetric:admin",
                CreateConnectionRequest(
                    provider=CloudProvider.AZURE,
                    name="Azure Test",
                    scope_id=sub_id,
                    auth_method="service_principal",
                    azure_tenant_id=tenant_id,
                    azure_client_id=client_id,
                    azure_client_secret="bad-secret",  # type: ignore[arg-type]
                ),
            )
        detail = exc.value.detail
        assert isinstance(detail, dict)
        assert detail["error_code"] == expected_code

    # Z6: Valid auth + Reader subscription access with restricted billing permission stays connected
    def azure_ok_no_billing(request: httpx.Request) -> httpx.Response:
        if "oauth2/v2.0/token" in str(request.url):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if request.url.path.endswith(f"/subscriptions/{sub_id}"):
            return httpx.Response(200, json={"subscriptionId": sub_id, "tenantId": tenant_id})
        if "permissions" in str(request.url):
            return httpx.Response(
                200,
                json={"value": [{"actions": ["*/read"], "notActions": []}]},
            )
        return httpx.Response(403, json={"error": {"code": "AuthorizationFailed"}})

    mgr_ok = ConnectionManager(
        repo=repo,
        cipher_factory=cipher,
        settings=Settings(azure_authority_url="https://login.example.com"),
        transport=httpx.MockTransport(azure_ok_no_billing),
    )
    created = await mgr_ok.create(
        "bizmetric:admin",
        CreateConnectionRequest(
            provider=CloudProvider.AZURE,
            name="Azure Valid SP",
            scope_id=sub_id,
            auth_method="service_principal",
            azure_tenant_id=tenant_id,
            azure_client_id=client_id,
            azure_client_secret="super-secret-value",  # type: ignore[arg-type]
        ),
    )
    assert created.status == "connected"
    assert "super-secret-value" not in created.model_dump_json()

    # S1: Another user cannot read or edit bizmetric:admin's connection
    with pytest.raises(HTTPException) as exc_iso:
        await mgr_ok.get("other:user", created.id)
    assert exc_iso.value.status_code == 404
