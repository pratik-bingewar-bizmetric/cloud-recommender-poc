"""Regression tests for database log sanitization, TLS enforcement, and encryption roundtrip."""

from __future__ import annotations

import base64
import os
import ssl
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from cloud_recommender.core.secret_vault import CredentialCipher, KeyRing
from cloud_recommender.db import session as db_session


@pytest.mark.asyncio
async def test_check_db_health_never_logs_or_returns_malformed_dsn_credentials(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Synthetic password with '@' must never appear in logs or health return payload."""
    secret_fragment = "SecretFrag99"
    malformed_dsn = (
        f"postgresql+asyncpg://user:prefix@{secret_fragment}@pg.example.internal:5432/finops"
    )
    fake_settings = SimpleNamespace(
        app_env="production",
        database_url=malformed_dsn,
        db_pool_size=2,
        max_overflow=0,
        db_max_overflow=0,
        db_echo=False,
        db_pool_pre_ping=True,
        db_pool_timeout=5,
        db_pool_recycle=60,
        db_ssl_mode="verify-full",
    )

    class _FailEngine:
        url = SimpleNamespace(
            host=f"{secret_fragment}@pg.example.internal",
            port=5432,
            database="finops",
            drivername="postgresql+asyncpg",
        )

        def connect(self) -> object:
            raise OSError(
                f"[Errno -2] Name or service not known: {secret_fragment}@pg.example.internal"
            )

    with (
        patch.object(db_session, "get_settings", return_value=fake_settings),
        patch.object(db_session, "get_engine", return_value=_FailEngine()),
    ):
        result = await db_session.check_db_health(timeout_seconds=0.5)

    assert result["status"] == "disconnected"
    assert result["error"] == "database_unreachable"
    assert "target" not in result
    assert secret_fragment not in str(result)
    assert secret_fragment not in caplog.text


def test_get_engine_enforces_verify_full_ssl_context_when_url_has_no_ssl_param() -> None:
    """DB_SSL_MODE=verify-full must construct a CERT_REQUIRED + check_hostname SSLContext."""
    captured: dict[str, object] = {}
    fake_settings = SimpleNamespace(
        database_url="postgresql+asyncpg://user:pw@pg.example.internal:5432/finops",
        db_pool_size=2,
        db_max_overflow=0,
        db_echo=False,
        db_pool_pre_ping=True,
        db_pool_timeout=5,
        db_pool_recycle=60,
        db_ssl_mode="verify-full",
    )

    def _fake_create_async_engine(*_args: object, **kwargs: object) -> object:
        captured.update(kwargs)
        return object()

    orig_engine = db_session._engine
    orig_factory = db_session._session_factory
    try:
        db_session._engine = None
        db_session._session_factory = None
        with (
            patch.object(db_session, "get_settings", return_value=fake_settings),
            patch.object(db_session, "create_async_engine", side_effect=_fake_create_async_engine),
        ):
            db_session.get_engine()
    finally:
        db_session._engine = orig_engine
        db_session._session_factory = orig_factory

    ssl_ctx = captured["connect_args"]["ssl"]  # type: ignore[index]
    assert isinstance(ssl_ctx, ssl.SSLContext)
    assert ssl_ctx.verify_mode == ssl.CERT_REQUIRED
    assert ssl_ctx.check_hostname is True


def test_get_engine_preserves_ssl_verify_full_in_database_url() -> None:
    """When DATABASE_URL specifies ?ssl=verify-full, it is passed through to asyncpg intact."""
    captured_args: list[object] = []
    captured_kwargs: dict[str, object] = {}
    dsn = "postgresql+asyncpg://user:pw@pg.example.internal:5432/finops?ssl=verify-full"
    fake_settings = SimpleNamespace(
        database_url=dsn,
        db_pool_size=2,
        db_max_overflow=0,
        db_echo=False,
        db_pool_pre_ping=True,
        db_pool_timeout=5,
        db_pool_recycle=60,
        db_ssl_mode="verify-full",
    )

    def _fake_create_async_engine(*args: object, **kwargs: object) -> object:
        captured_args.extend(args)
        captured_kwargs.update(kwargs)
        return object()

    orig_engine = db_session._engine
    orig_factory = db_session._session_factory
    try:
        db_session._engine = None
        db_session._session_factory = None
        with (
            patch.object(db_session, "get_settings", return_value=fake_settings),
            patch.object(db_session, "create_async_engine", side_effect=_fake_create_async_engine),
        ):
            db_session.get_engine()
    finally:
        db_session._engine = orig_engine
        db_session._session_factory = orig_factory

    assert captured_args[0] == dsn
    assert captured_kwargs["connect_args"] == {}


def test_credential_cipher_roundtrip_with_synthetic_32byte_key() -> None:
    """Validate AES-256-GCM key format and encrypt/decrypt roundtrip with synthetic data."""
    raw_key = os.urandom(32)
    b64_key = base64.urlsafe_b64encode(raw_key).decode("ascii")
    assert len(base64.urlsafe_b64decode(b64_key)) == 32

    cipher = CredentialCipher(KeyRing(keys={"kv-1": raw_key}, active_kid="kv-1"))
    blob, kid = cipher.encrypt(
        '{"access_key_id":"AKIA_SYNTHETIC_TEST"}',
        connection_id="conn-1",
        owner_key="bizmetric:admin",
    )
    assert kid == "kv-1"
    assert b"AKIA_SYNTHETIC_TEST" not in blob

    decrypted = cipher.decrypt(
        blob, kid="kv-1", connection_id="conn-1", owner_key="bizmetric:admin"
    )
    assert "AKIA_SYNTHETIC_TEST" in decrypted
