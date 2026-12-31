"""Tests for DB_IDENTITY_MODE: runtime_role vs direct_restricted."""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from cloud_recommender.db import session as db_session


def _make_settings(**overrides: Any) -> SimpleNamespace:
    defaults = {
        "app_env": "production",
        "db_identity_mode": "runtime_role",
        "db_enforce_runtime_role": None,
        "db_runtime_role": "finops_app_runtime",
        "database_url": "postgresql+asyncpg://api@pg:5432/finops",
        "db_pool_size": 2,
        "db_max_overflow": 0,
        "db_echo": False,
        "db_pool_pre_ping": True,
        "db_pool_timeout": 5,
        "db_pool_recycle": 60,
        "db_ssl_mode": "prefer",
    }
    defaults.update(overrides)
    ns = SimpleNamespace(**defaults)
    if defaults["db_identity_mode"] == "direct_restricted":
        ns.runtime_role_enforced = False
    elif defaults["db_enforce_runtime_role"] is not None:
        ns.runtime_role_enforced = defaults["db_enforce_runtime_role"]
    else:
        ns.runtime_role_enforced = defaults["app_env"] in ("staging", "production")
    return ns


def _mock_pg_session(
    row_data: dict[str, Any],
    *,
    owned_rls_tables: list[str] | None = None,
) -> AsyncMock:
    """Create an AsyncMock session that returns row_data from execute().mappings().first().

    get_bind() is synchronous in SQLAlchemy — override it with a plain MagicMock
    so it returns the bind object directly instead of wrapping it in a coroutine.

    ``owned_rls_tables``: when set, the second ``session.execute()`` call returns these
    table names (simulating the ownership query in ``_validate_direct_restricted_identity``).
    """
    session = AsyncMock()
    bind_mock = MagicMock()
    bind_mock.dialect.name = "postgresql"
    session.get_bind = MagicMock(return_value=bind_mock)

    role_result = MagicMock()
    role_result.mappings.return_value.first.return_value = row_data

    if owned_rls_tables is not None:
        ownership_result = MagicMock()
        ownership_result.scalars.return_value.all.return_value = owned_rls_tables
        session.execute.side_effect = [role_result, ownership_result]
    else:
        session.execute.return_value = role_result

    return session


# --- Config property tests (use SimpleNamespace to avoid .env contamination) ---


class TestRuntimeRoleEnforcedProperty:
    def test_direct_restricted_always_returns_false(self) -> None:
        settings = _make_settings(db_identity_mode="direct_restricted", app_env="production")
        assert settings.runtime_role_enforced is False

    def test_runtime_role_production_enforced_by_default(self) -> None:
        settings = _make_settings(db_identity_mode="runtime_role", app_env="production")
        assert settings.runtime_role_enforced is True

    def test_runtime_role_development_not_enforced(self) -> None:
        settings = _make_settings(db_identity_mode="runtime_role", app_env="development")
        assert settings.runtime_role_enforced is False

    def test_actual_settings_direct_restricted_production(self) -> None:
        """Verify real Settings class accepts direct_restricted in production."""
        from cloud_recommender.core.config import Settings

        env = {
            "APP_ENV": "testing",
            "DB_IDENTITY_MODE": "direct_restricted",
            "DATABASE_URL": "postgresql+asyncpg://x@pg:5432/db",
        }
        with patch.dict(os.environ, env, clear=False):
            s = Settings(_env_file=None)
            assert s.db_identity_mode == "direct_restricted"
            assert s.runtime_role_enforced is False


# --- Validation function tests ---


class TestValidateRuntimeRoleMode:
    @pytest.mark.asyncio
    async def test_passes_with_valid_identity(self) -> None:
        settings = _make_settings(db_identity_mode="runtime_role")
        session = _mock_pg_session(
            {
                "session_user": "api_login",
                "current_user": "finops_app_runtime",
                "any_super": False,
                "any_bypassrls": False,
                "any_createrole": False,
                "any_dangerous_builtin": False,
                "member_of_runtime": True,
                "runtime_role_unsafe": False,
            }
        )
        with patch.object(db_session, "get_settings", return_value=settings):
            info = await db_session.validate_runtime_db_identity(session)
        assert info["validated"] is True
        assert info["identity_mode"] == "runtime_role"

    @pytest.mark.asyncio
    async def test_fails_when_role_missing(self) -> None:
        settings = _make_settings(db_identity_mode="runtime_role")
        session = _mock_pg_session(
            {
                "session_user": "api_login",
                "current_user": "api_login",
                "any_super": False,
                "any_bypassrls": False,
                "any_createrole": False,
                "any_dangerous_builtin": False,
                "member_of_runtime": False,
                "runtime_role_unsafe": None,
            }
        )
        with patch.object(db_session, "get_settings", return_value=settings):
            with pytest.raises(RuntimeError, match="does not exist"):
                await db_session.validate_runtime_db_identity(session, enforce=True)

    @pytest.mark.asyncio
    async def test_fails_with_superuser(self) -> None:
        settings = _make_settings(db_identity_mode="runtime_role")
        session = _mock_pg_session(
            {
                "session_user": "admin",
                "current_user": "finops_app_runtime",
                "any_super": True,
                "any_bypassrls": True,
                "any_createrole": False,
                "any_dangerous_builtin": False,
                "member_of_runtime": True,
                "runtime_role_unsafe": False,
            }
        )
        with patch.object(db_session, "get_settings", return_value=settings):
            with pytest.raises(RuntimeError, match="SUPERUSER"):
                await db_session.validate_runtime_db_identity(session, enforce=True)


class TestValidateDirectRestrictedMode:
    @pytest.mark.asyncio
    async def test_passes_with_non_owner_login(self) -> None:
        """A non-owner login with no dangerous privileges passes validation."""
        settings = _make_settings(db_identity_mode="direct_restricted")
        session = _mock_pg_session(
            {
                "session_user": "finops_api",
                "current_user": "finops_api",
                "any_super": False,
                "any_bypassrls": False,
                "any_createrole": False,
                "any_dangerous_builtin": False,
            },
            owned_rls_tables=[],
        )
        with patch.object(db_session, "get_settings", return_value=settings):
            info = await db_session.validate_runtime_db_identity(session)
        assert info["validated"] is True
        assert info["identity_mode"] == "direct_restricted"
        assert info["session_user"] == "finops_api"
        assert info["owned_rls_tables"] == []

    @pytest.mark.asyncio
    async def test_rejects_table_owning_login(self) -> None:
        """A login that owns tables with FORCE RLS + definer_owner_access is rejected
        because it can bypass tenant isolation during normal queries."""
        settings = _make_settings(db_identity_mode="direct_restricted")
        session = _mock_pg_session(
            {
                "session_user": "unifiedcloudfinops_rw",
                "current_user": "unifiedcloudfinops_rw",
                "any_super": False,
                "any_bypassrls": False,
                "any_createrole": False,
                "any_dangerous_builtin": False,
            },
            owned_rls_tables=[
                "app_user_sessions",
                "customer_refresh_settings",
                "finops_ingestion_jobs",
                "microsoft_oauth_states",
                "notification_device_subscriptions",
                "notification_events",
            ],
        )
        with patch.object(db_session, "get_settings", return_value=settings):
            with pytest.raises(RuntimeError, match="definer_owner_access"):
                await db_session.validate_runtime_db_identity(session)

    @pytest.mark.asyncio
    async def test_rejects_superuser(self) -> None:
        settings = _make_settings(db_identity_mode="direct_restricted")
        session = _mock_pg_session(
            {
                "session_user": "admin",
                "current_user": "admin",
                "any_super": True,
                "any_bypassrls": False,
                "any_createrole": False,
                "any_dangerous_builtin": False,
            },
            owned_rls_tables=[],
        )
        with patch.object(db_session, "get_settings", return_value=settings):
            with pytest.raises(RuntimeError, match="SUPERUSER"):
                await db_session.validate_runtime_db_identity(session)

    @pytest.mark.asyncio
    async def test_rejects_bypassrls(self) -> None:
        settings = _make_settings(db_identity_mode="direct_restricted")
        session = _mock_pg_session(
            {
                "session_user": "bypass_user",
                "current_user": "bypass_user",
                "any_super": False,
                "any_bypassrls": True,
                "any_createrole": False,
                "any_dangerous_builtin": False,
            },
            owned_rls_tables=[],
        )
        with patch.object(db_session, "get_settings", return_value=settings):
            with pytest.raises(RuntimeError, match="BYPASSRLS"):
                await db_session.validate_runtime_db_identity(session)

    @pytest.mark.asyncio
    async def test_rejects_createrole(self) -> None:
        settings = _make_settings(db_identity_mode="direct_restricted")
        session = _mock_pg_session(
            {
                "session_user": "creator",
                "current_user": "creator",
                "any_super": False,
                "any_bypassrls": False,
                "any_createrole": True,
                "any_dangerous_builtin": False,
            },
            owned_rls_tables=[],
        )
        with patch.object(db_session, "get_settings", return_value=settings):
            with pytest.raises(RuntimeError, match="CREATEROLE"):
                await db_session.validate_runtime_db_identity(session)

    @pytest.mark.asyncio
    async def test_rejects_dangerous_builtin(self) -> None:
        settings = _make_settings(db_identity_mode="direct_restricted")
        session = _mock_pg_session(
            {
                "session_user": "data_reader",
                "current_user": "data_reader",
                "any_super": False,
                "any_bypassrls": False,
                "any_createrole": False,
                "any_dangerous_builtin": True,
            },
            owned_rls_tables=[],
        )
        with patch.object(db_session, "get_settings", return_value=settings):
            with pytest.raises(RuntimeError, match="pg_.*_all_data"):
                await db_session.validate_runtime_db_identity(session)

    @pytest.mark.asyncio
    async def test_non_postgresql_dialect_passes(self) -> None:
        settings = _make_settings(db_identity_mode="direct_restricted")
        session = AsyncMock()
        bind_mock = MagicMock()
        bind_mock.dialect.name = "sqlite"
        session.get_bind.return_value = bind_mock
        with patch.object(db_session, "get_settings", return_value=settings):
            info = await db_session.validate_runtime_db_identity(session)
        assert info["validated"] is True


# --- enforce_runtime_role tests ---


class TestEnforceRuntimeRole:
    @pytest.mark.asyncio
    async def test_runtime_role_mode_executes_set_local_role(self) -> None:
        settings = _make_settings(db_identity_mode="runtime_role")
        session = AsyncMock()
        bind_mock = MagicMock()
        bind_mock.dialect.name = "postgresql"
        session.get_bind = MagicMock(return_value=bind_mock)
        with patch.object(db_session, "get_settings", return_value=settings):
            await db_session.enforce_runtime_role(session)
        session.execute.assert_called_once()
        call_args = session.execute.call_args[0][0]
        assert "SET LOCAL ROLE" in str(call_args.text)
        assert "finops_app_runtime" in str(call_args.text)

    @pytest.mark.asyncio
    async def test_direct_restricted_mode_skips_set_role(self) -> None:
        settings = _make_settings(db_identity_mode="direct_restricted")
        session = AsyncMock()
        with patch.object(db_session, "get_settings", return_value=settings):
            await db_session.enforce_runtime_role(session)
        session.execute.assert_not_called()


# --- Engine initialization tests ---


class TestEngineInitialization:
    def test_direct_restricted_mode_does_not_register_role_listener(self) -> None:
        settings = _make_settings(db_identity_mode="direct_restricted", app_env="production")
        listeners: list[tuple[Any, str]] = []

        def _fake_create_engine(*_args: Any, **_kwargs: Any) -> MagicMock:
            return MagicMock()

        orig_engine = db_session._engine
        orig_factory = db_session._session_factory
        try:
            db_session._engine = None
            db_session._session_factory = None

            def _track_listen(target: Any, identifier: str, _fn: Any) -> None:
                listeners.append((target, identifier))

            with (
                patch.object(db_session, "get_settings", return_value=settings),
                patch.object(db_session, "create_async_engine", side_effect=_fake_create_engine),
                patch.object(db_session.event, "listen", side_effect=_track_listen),  # type: ignore[attr-defined]
            ):
                db_session.get_engine()
        finally:
            db_session._engine = orig_engine
            db_session._session_factory = orig_factory

        connect_listeners = [ident for _, ident in listeners if ident == "connect"]
        assert len(connect_listeners) == 0


# --- Tenant context tests ---


class TestTenantContext:
    @pytest.mark.asyncio
    async def test_set_tenant_context_works_in_direct_restricted_mode(self) -> None:
        """Tenant context via set_config is mode-independent — it works in both modes."""
        session = AsyncMock()
        bind_mock = MagicMock()
        bind_mock.dialect.name = "postgresql"
        session.get_bind = MagicMock(return_value=bind_mock)
        session.info = {}
        await db_session.set_tenant_context(session, "bizmetric")
        assert session.info.get("rls_tenant_id") == "bizmetric"
        session.execute.assert_called()

    @pytest.mark.asyncio
    async def test_set_tenant_context_rejects_invalid_tenant(self) -> None:
        session = AsyncMock()
        session.info = {}
        with pytest.raises(ValueError, match="Invalid tenant_id"):
            await db_session.set_tenant_context(session, "'; DROP TABLE --")

    def test_bind_rls_tenant_accepts_valid_id(self) -> None:
        token = db_session.bind_rls_tenant("bizmetric")
        assert db_session.current_rls_tenant() == "bizmetric"
        db_session._rls_tenant.reset(token)

    def test_bind_rls_tenant_rejects_invalid_id(self) -> None:
        token = db_session.bind_rls_tenant("'; DROP TABLE --")
        assert db_session.current_rls_tenant() is None
        db_session._rls_tenant.reset(token)
