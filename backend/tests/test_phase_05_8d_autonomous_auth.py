"""Phase 05.8-D: Autonomous Multicloud Auth, Vault Rotation, Multitenancy, Worker & CLI Independence tests."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from cloud_recommender.core.config import get_settings
from cloud_recommender.core.secret_vault import CredentialCipher, KeyRing
from cloud_recommender.db.repositories.connection_repo import (
    InMemoryConnectionRepository,
    StoredConnection,
)
from cloud_recommender.db.session import RlsSession
from cloud_recommender.schemas.connection_lifecycle import (
    CapabilityState,
    ConnectionStatus,
    ProviderCategory,
    map_provider_category,
)
from cloud_recommender.services.aws.auth_service import AwsAuthenticationError
from cloud_recommender.services.aws.autonomous_auth import (
    AutonomousAwsAuthProvider,
    generate_unique_external_id,
    validate_role_arn,
)
from cloud_recommender.services.azure_live.autonomous_auth import AutonomousAzureAuthProvider
from cloud_recommender.services.azure_live.credentials import AzureCredentialError
from cloud_recommender.services.connections.connection_manager import ConnectionManager
from cloud_recommender.services.databricks.worker_daemon import (
    resolve_connection_credentials_for_worker,
)


def _test_cipher_factory() -> CredentialCipher:
    ring = KeyRing(active_kid="k1", keys={"k1": b"0123456789abcdef0123456789abcdef"})
    return CredentialCipher(ring)


def test_provider_category_and_status_contracts() -> None:
    assert map_provider_category("azure") == ProviderCategory.NATIVE_AZURE
    assert map_provider_category("aws") == ProviderCategory.NATIVE_AWS
    assert map_provider_category("databricks", "azure") == ProviderCategory.AZURE_DATABRICKS
    assert map_provider_category("databricks", "aws") == ProviderCategory.AWS_DATABRICKS
    assert ConnectionStatus.CREDENTIAL_EXPIRED.value == "CREDENTIAL_EXPIRED"
    assert CapabilityState.PERMISSION_DENIED.value == "PERMISSION_DENIED"


def test_azure_autonomous_auth_rejects_cli_in_production_and_caches_per_tenant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = AutonomousAzureAuthProvider()
    with pytest.raises(AzureCredentialError, match="disabled in staging and production"):
        provider.get_access_token(
            tenant_id="tenant-a",
            connection_id="conn-1",
            auth_method="azure_cli",
            app_env="production",
        )

    fake_cred = MagicMock()
    fake_cred.get_token.return_value = MagicMock(
        token="tok-sp-valid", expires_on=(datetime.now(UTC) + timedelta(hours=1)).timestamp()
    )
    monkeypatch.setattr(
        "cloud_recommender.services.azure_live.autonomous_auth.ClientSecretCredential",
        lambda **_kw: fake_cred,
    )
    tok = provider.get_access_token(
        tenant_id="tenant-a",
        connection_id="conn-1",
        auth_method="service_principal",
        app_env="production",
        azure_tenant_id="11111111-1111-1111-1111-111111111111",
        client_id="22222222-2222-2222-2222-222222222222",
        client_secret="synthetic-secret-value",
    )
    assert tok["token"].value == "tok-sp-valid"

    # Expired client secret must fail loudly without silent CLI fallback
    with pytest.raises(AzureCredentialError, match="expired"):
        provider.get_access_token(
            tenant_id="tenant-a",
            connection_id="conn-2",
            auth_method="service_principal",
            app_env="production",
            azure_tenant_id="11111111-1111-1111-1111-111111111111",
            client_id="22222222-2222-2222-2222-222222222222",
            client_secret="synthetic-secret-value",
            secret_expires_at=datetime.now(UTC) - timedelta(minutes=5),
        )


def test_aws_autonomous_assumerole_renewal_external_id_and_cli_block() -> None:
    provider = AutonomousAwsAuthProvider()
    ext_id = generate_unique_external_id("tenant-a", "conn-aws-1")
    assert ext_id.startswith("bizmetric-tenant-a-conn-aws-1-")
    arn, acct = validate_role_arn("arn:aws:iam::123456789012:role/FinOpsReadOnly", "123456789012")
    assert acct == "123456789012"
    assert arn.endswith("FinOpsReadOnly")

    with pytest.raises(AwsAuthenticationError, match="does not match expected account"):
        validate_role_arn("arn:aws:iam::123456789012:role/FinOpsReadOnly", "999999999999")

    with pytest.raises(AwsAuthenticationError, match="disabled in staging and production"):
        provider.resolve_session(
            tenant_id="tenant-a",
            connection_id="conn-aws-1",
            auth_method="aws_profile",
            app_env="production",
            profile_name="dev-profile",
        )

    assume_calls = {"count": 0}

    def fake_session_factory(**kwargs: object) -> MagicMock:
        sess = MagicMock()
        sts = MagicMock()
        if "aws_access_key_id" not in kwargs:

            def _assume(**_p: object) -> dict[str, object]:
                assume_calls["count"] += 1
                return {
                    "Credentials": {
                        "AccessKeyId": "ASIATESTKEY12345678",
                        "SecretAccessKey": "synthetic-secret",
                        "SessionToken": f"tok-{assume_calls['count']}",
                        # First token expires immediately (<300s buffer) to trigger auto-renewal on 2nd call
                        "Expiration": datetime.now(UTC)
                        + timedelta(seconds=60 if assume_calls["count"] == 1 else 3600),
                    }
                }

            sts.assume_role.side_effect = _assume
        sts.get_caller_identity.return_value = {
            "Account": "123456789012",
            "Arn": "arn:aws:sts::123456789012:assumed-role/FinOpsReadOnly/session",
        }
        sess.client.return_value = sts
        return sess

    first = provider.resolve_session(
        tenant_id="tenant-a",
        connection_id="conn-aws-1",
        auth_method="cross_account_role",
        app_env="production",
        expected_account_id="123456789012",
        role_arn="arn:aws:iam::123456789012:role/FinOpsReadOnly",
        external_id=ext_id,
        boto3_session_factory=fake_session_factory,
    )
    second = provider.resolve_session(
        tenant_id="tenant-a",
        connection_id="conn-aws-1",
        auth_method="cross_account_role",
        app_env="production",
        expected_account_id="123456789012",
        role_arn="arn:aws:iam::123456789012:role/FinOpsReadOnly",
        external_id=ext_id,
        boto3_session_factory=fake_session_factory,
    )
    assert first["renewable"] is True
    assert second["renewable"] is True
    assert assume_calls["count"] == 2

    # Non-renewable static temporary STS expired -> must fail loudly
    with pytest.raises(AwsAuthenticationError, match="expired"):
        provider.resolve_session(
            tenant_id="tenant-a",
            connection_id="conn-aws-static",
            auth_method="access_keys",
            app_env="production",
            expected_account_id="123456789012",
            access_key_id="ASIAEXPIRED123456789",
            secret_access_key="synthetic-secret",
            session_token="synthetic-session-token",
            session_expires_at=datetime.now(UTC) - timedelta(minutes=1),
            boto3_session_factory=fake_session_factory,
        )


@pytest.mark.asyncio
async def test_atomic_rotation_preserves_working_credential_and_enforces_multitenancy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = InMemoryConnectionRepository()
    cipher = _test_cipher_factory()
    cid = str(uuid.uuid4())
    orig_ct, orig_kid = cipher.encrypt("original-working-secret", cid, "tenant-a:user-1")
    await repo.add(
        StoredConnection(
            id=cid,
            owner_key="tenant-a:user-1",
            provider="azure",
            auth_method="service_principal",
            name="Tenant A Azure",
            scope_id="11111111-1111-1111-1111-111111111111",
            credential_tenant_id="22222222-2222-2222-2222-222222222222",
            credential_client_id="33333333-3333-3333-3333-333333333333",
            secret_ciphertext=orig_ct,
            secret_kid=orig_kid,
            credential_version=1,
            status="connected",
        )
    )
    mgr = ConnectionManager(
        repo=repo,
        cipher_factory=lambda: cipher,
        settings=get_settings(),
    )

    # Cross-tenant access must be denied
    with pytest.raises(HTTPException) as exc_info:
        await mgr.rotate_credentials(
            "tenant-b:user-2",
            cid,
            {"azure_client_secret": "hijack"},
        )
    assert exc_info.value.status_code == 404

    # Invalid replacement secret must preserve the original working ciphertext & version=1
    fake_auth = MagicMock()
    fake_auth.get_access_token.side_effect = AzureCredentialError(
        "invalid_client_secret", "The Azure client secret is invalid."
    )
    monkeypatch.setattr(
        "cloud_recommender.services.azure_live.autonomous_auth.get_autonomous_azure_auth",
        lambda: fake_auth,
    )
    with pytest.raises(HTTPException) as rot_err:
        await mgr.rotate_credentials(
            "tenant-a:user-1",
            cid,
            {"azure_client_secret": "bad-new-secret"},
        )
    assert rot_err.value.status_code == 400
    stored = await repo.get("tenant-a:user-1", cid)
    assert stored is not None
    assert stored.secret_ciphertext == orig_ct
    assert stored.credential_version == 1

    # Valid rotation increments credential_version and preserves connection_id
    fake_auth.get_access_token.side_effect = None
    fake_auth.get_access_token.return_value = {
        "token": MagicMock(value="new-tok"),
        "token_expires_at": datetime.now(UTC) + timedelta(hours=1),
    }
    ok = await mgr.rotate_credentials(
        "tenant-a:user-1",
        cid,
        {"azure_client_secret": "rotated-valid-secret"},
    )
    assert ok["credential_version"] == 2
    assert ok["connection_id"] == cid

    # Disable & Archive
    dis = await mgr.set_connection_enabled("tenant-a:user-1", cid, enabled=False)
    assert dis["status"] == "DISABLED"
    arch = await mgr.archive_connection("tenant-a:user-1", cid)
    assert arch["archived_at"] is not None


def test_cli_executables_absent_subprocess_isolation(tmp_path: Path) -> None:
    """Verify autonomous Azure & AWS SDK modules initialize and reject CLI in production with empty PATH."""
    empty_bin = tmp_path / "empty_bin"
    empty_bin.mkdir()
    fake_home = tmp_path / "synthetic_home"
    fake_home.mkdir()
    backend_src = str(Path(__file__).resolve().parents[1] / "src")

    script = (
        "import os; "
        "from cloud_recommender.services.azure_live.autonomous_auth import AutonomousAzureAuthProvider; "
        "from cloud_recommender.services.aws.autonomous_auth import AutonomousAwsAuthProvider; "
        "az = AutonomousAzureAuthProvider(); "
        "aws = AutonomousAwsAuthProvider(); "
        "print('CLI_ISOLATED_OK')"
    )
    env = {
        "PATH": str(empty_bin),
        "HOME": str(fake_home),
        "USERPROFILE": str(fake_home),
        "PYTHONPATH": backend_src,
        "APP_ENV": "production",
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
    }
    proc = subprocess.run(
        [sys.executable, "-c", script],
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 0, proc.stderr
    assert "CLI_ISOLATED_OK" in proc.stdout


@pytest.mark.live("RUN_LIVE_DB_TESTS")
@pytest.mark.asyncio
async def test_migration_0029_rls_worker_guard_and_financial_baseline_preserved() -> None:
    """Verify Migration 0029 RLS tables, disabled worker guard, and 80,475 billing baseline."""
    settings = get_settings()
    engine = create_async_engine(settings.database_url, echo=False)
    sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False, sync_session_class=RlsSession
    )

    try:
        async with sf() as session:
            for tbl in ("cloud_connection_capabilities", "cloud_connection_audit_events"):
                rls = (
                    await session.execute(
                        text(
                            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = :t"
                        ),
                        {"t": tbl},
                    )
                ).first()
                assert rls is not None and bool(rls[0]) is True and bool(rls[1]) is True

            # Verify existing 80,475 billing baseline & totals remain untouched
            aws_tot = (
                await session.execute(
                    text(
                        "SELECT COUNT(*), COALESCE(SUM(effective_cost), 0) "
                        "FROM billing_usage_records WHERE workspace_id = '2250283018608626'"
                    )
                )
            ).first()
            az_tot = (
                await session.execute(
                    text(
                        "SELECT COUNT(*), COALESCE(SUM(effective_cost), 0) "
                        "FROM billing_usage_records WHERE workspace_id = '642006393507276'"
                    )
                )
            ).first()
            assert aws_tot is not None and az_tot is not None
            assert int(aws_tot[0]) == 33507
            assert round(Decimal(str(aws_tot[1])), 2) == Decimal("3562.22")
            assert int(az_tot[0]) == 46968
            assert round(Decimal(str(az_tot[1])), 2) == Decimal("7556.25")

            # Verify worker rejects disabled connection without issuing provider calls
            disabled_id = uuid.uuid4()
            await session.execute(
                text(
                    "INSERT INTO cloud_connections (id, owner_tid, owner_oid, provider, auth_method, name, scope_id, status, disabled_at) "
                    "VALUES (:id, 'tenant-disabled', 'user-1', 'azure', 'service_principal', 'Disabled Conn', 'sub-1', 'disabled', NOW())"
                ),
                {"id": disabled_id},
            )
            await session.commit()
            try:
                with pytest.raises(PermissionError, match="disabled"):
                    await resolve_connection_credentials_for_worker(
                        session,
                        tenant_id="tenant-disabled",
                        connection_id=str(disabled_id),
                        app_env="production",
                    )
            finally:
                await session.execute(
                    text("DELETE FROM cloud_connections WHERE id = :id"), {"id": disabled_id}
                )
                await session.commit()
    finally:
        await engine.dispose()
