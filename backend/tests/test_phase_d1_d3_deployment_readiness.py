"""Targeted acceptance tests for D1 (Argon2id Auth), D2 (Renewal & Ownership Migration), and D3 (Prod Readiness)."""

from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from cloud_recommender.core.app_user_auth import (
    ensure_auth_tables,
    hash_password,
    verify_password,
)
from cloud_recommender.core.config import InsecureConfigurationError, Settings, get_settings
from cloud_recommender.core.secret_vault import CredentialCipher, KeyRing
from cloud_recommender.db.models import AppUserModel, AppUserSessionModel
from cloud_recommender.db.repositories.connection_repo import (
    ConnectionRepository,
    StoredConnection,
)
from cloud_recommender.db.session import RlsSession
from cloud_recommender.main import create_app
from cloud_recommender.schemas.common import CloudProvider
from cloud_recommender.services.billing.ownership_migration import migrate_demo_ownership
from cloud_recommender.services.connections.connection_manager import ConnectionManager


class _MemRepo(ConnectionRepository):
    def __init__(self) -> None:
        self._items: dict[str, StoredConnection] = {}

    async def create(self, conn: StoredConnection) -> StoredConnection:
        self._items[conn.id] = conn
        return conn

    async def get(self, owner_key: str, connection_id: str) -> StoredConnection | None:
        item = self._items.get(connection_id)
        return item if (item and item.owner_key == owner_key) else None

    async def list(self, owner_key: str) -> list[StoredConnection]:
        return [c for c in self._items.values() if c.owner_key == owner_key]

    async def update(self, conn: StoredConnection) -> StoredConnection:
        self._items[conn.id] = conn
        return conn

    async def delete(self, connection_id: str) -> bool:  # type: ignore[override]
        return self._items.pop(connection_id, None) is not None


def test_argon2id_hashing_and_d3_production_fail_closed() -> None:
    hashed = hash_password("StrongProdPass!2026")
    assert hashed.startswith("$argon2id$")
    assert verify_password(hashed, "StrongProdPass!2026") is True
    assert verify_password(hashed, "wrong-password") is False

    bad_prod = Settings(
        app_env="production",
        debug=False,
        app_auth_enabled=True,
        entra_auth_enabled=False,
        dev_auth_enabled=False,
        app_bootstrap_password=SecretStr("admin"),
        session_secret=SecretStr("short"),
        secret_key="x" * 40,
        finops_signing_secret="y" * 40,
        database_url="postgresql+asyncpg://u:p@localhost:5432/finops",
        cors_origins=["https://finops.bizmetric.com"],
        connection_store="database",
        connection_key_provider="local_file",
        allow_cli_connections=False,
        allow_demo_fixtures=False,
    )
    with pytest.raises(InsecureConfigurationError) as exc_info:
        bad_prod.validate_for_serving()
    msg = str(exc_info.value)
    assert "SESSION_SECRET" in msg
    assert "APP_BOOTSTRAP_PASSWORD" in msg
    assert "DATABASE_URL" in msg
    assert "CONNECTION_KEY_PROVIDER" in msg

    good_prod = Settings(
        app_env="production",
        debug=False,
        app_auth_enabled=True,
        entra_auth_enabled=False,
        dev_auth_enabled=False,
        app_bootstrap_password=SecretStr("StrongProdPass!2026"),
        session_secret=SecretStr("sT7!uV9@wX2#yZ4$aB6^cD8&eF1*gH3(iJ5)kL0+"),
        secret_key="aB3!xY9@mN5#pQ7$zW2^rT4&vK8*jL6(cM1)dF0+",
        finops_signing_secret="zQ8!wE4@rT6#yU2$iO9^pA1&sD5*fG7(hJ3)kL0+",
        database_url="postgresql+asyncpg://u:p@finops-pg.postgres.database.azure.com:5432/finops",
        cors_origins=["https://finops-web.azurewebsites.net"],
        connection_store="database",
        connection_key_provider="keyvault",
        key_vault_url="https://akv-finops-prod.vault.azure.net/",
        connection_key_secret_name="connection-encryption-key",
        allow_cli_connections=False,
        allow_demo_fixtures=False,
    )
    good_prod.validate_for_serving()


@pytest.mark.asyncio
async def test_d1_login_me_csrf_logout_and_protected_routes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_AUTH_ENABLED", "true")
    monkeypatch.setenv("APP_BOOTSTRAP_USERNAME", "d1_test_admin")
    monkeypatch.setenv("APP_BOOTSTRAP_EMAIL", "d1_test_admin@bizmetric.com")
    monkeypatch.setenv("APP_BOOTSTRAP_PASSWORD", "DemoSecurePass!2026")
    monkeypatch.setenv("SESSION_SECRET", "t" * 40)
    get_settings.cache_clear()

    from cloud_recommender.db.session import close_db_engine

    await close_db_engine()
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    db = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=RlsSession)()
    await ensure_auth_tables(db)
    await db.execute(
        delete(AppUserSessionModel).where(AppUserSessionModel.username == "d1_test_admin")
    )
    await db.execute(delete(AppUserModel).where(AppUserModel.username == "d1_test_admin"))
    await db.commit()

    app = create_app(get_settings())
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            unauth = await client.get("/api/v1/connections")
            assert unauth.status_code == 401

            bad_login = await client.post(
                "/api/v1/auth/login",
                json={"username": "d1_test_admin", "password": "wrong", "remember_me": False},
            )
            assert bad_login.status_code == 401

            ok_login = await client.post(
                "/api/v1/auth/login",
                json={
                    "username": "d1_test_admin",
                    "password": "DemoSecurePass!2026",
                    "remember_me": True,
                },
            )
            assert ok_login.status_code == 200
            body = ok_login.json()
            assert body["authenticated"] is True
            csrf = body["csrf_token"]

            me = await client.get("/api/v1/auth/me")
            assert me.status_code == 200
            assert me.json()["user"]["username"] == "d1_test_admin"

            conns = await client.get("/api/v1/connections")
            assert conns.status_code == 200

            no_csrf = await client.post("/api/v1/auth/logout")
            assert no_csrf.status_code == 403
            ok_logout = await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
            assert ok_logout.status_code == 200

            me_after = await client.get("/api/v1/auth/me")
            assert me_after.status_code == 401
    finally:
        await db.execute(
            delete(AppUserSessionModel).where(AppUserSessionModel.username == "d1_test_admin")
        )
        await db.execute(delete(AppUserModel).where(AppUserModel.username == "d1_test_admin"))
        await db.commit()
        await db.close()
        await engine.dispose()
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_d2_in_place_renewal_scope_mismatch_and_ownership_migration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _MemRepo()  # type: ignore[abstract]
    mgr = ConnectionManager(
        repo=repo,
        cipher_factory=lambda: CredentialCipher(KeyRing(active_kid="k1", keys={"k1": b"k" * 32})),
        settings=Settings(),
    )
    conn_id = str(uuid.uuid4())
    await repo.create(
        StoredConnection(
            id=conn_id,
            owner_key="org:bizmetric:user:admin",
            provider=CloudProvider.AWS,
            auth_method="access_keys",
            name="Bizmetric AWS",
            scope_id="435305479688",
            status="connected",
        )
    )

    from cloud_recommender.schemas.aws import AwsTestConnectionResponse
    from cloud_recommender.services.aws.connectivity_service import get_aws_connectivity_service

    svc = get_aws_connectivity_service()

    async def fake_test_mismatch(**_kwargs: object) -> AwsTestConnectionResponse:
        return AwsTestConnectionResponse(
            success=True,
            account_id="999999999999",
            arn="arn:aws:iam::999999999999:user/other",
            default_region="eu-north-1",
            overall_status="connected",
            message="ok",
        )

    monkeypatch.setattr(svc, "test_connection", fake_test_mismatch)
    with pytest.raises(HTTPException) as exc:
        await mgr.renew_connection(
            "org:bizmetric:user:admin",
            conn_id,
            {"aws_access_key_id": "AKIAOTHER", "aws_secret_access_key": "secret"},
        )
    assert exc.value.status_code == 409

    async def fake_test_ok(**_kwargs: object) -> AwsTestConnectionResponse:
        return AwsTestConnectionResponse(
            success=True,
            account_id="435305479688",
            arn="arn:aws:iam::435305479688:user/finops",
            default_region="eu-north-1",
            overall_status="connected",
            message="ok",
        )

    monkeypatch.setattr(svc, "test_connection", fake_test_ok)
    renewed = await mgr.renew_connection(
        "org:bizmetric:user:admin",
        conn_id,
        {"aws_access_key_id": "AKIANEW", "aws_secret_access_key": "newsecret"},
    )
    assert renewed.id == conn_id
    assert len(await mgr.list("org:bizmetric:user:admin")) == 1

    from cloud_recommender.db.session import close_db_engine

    await close_db_engine()
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    db = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=RlsSession)()
    try:
        mig = await migrate_demo_ownership(
            db,
            source_owner_key="nonexistent-dev-source",
            target_owner_key="org:bizmetric:user:admin",
        )
        assert mig["migrated"] is True
    finally:
        await db.close()
        await engine.dispose()
