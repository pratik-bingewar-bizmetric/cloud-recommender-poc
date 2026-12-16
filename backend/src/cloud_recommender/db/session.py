"""SQLAlchemy 2.0 asynchronous database engine and session factory."""

import asyncio
import re
import ssl
from collections.abc import AsyncGenerator
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from cloud_recommender.core.config import get_settings

logger = structlog.get_logger(__name__)

# Lazy engine and session factory references.
# Engine is NOT created on module import.
_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    """Return or initialize the async SQLAlchemy engine lazily."""
    global _engine, _session_factory
    if _engine is None:
        settings = get_settings()
        logger.info(
            "initializing_database_engine",
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            ssl_mode=settings.db_ssl_mode,
            pool_recycle=settings.db_pool_recycle,
        )

        connect_args: dict[str, Any] = {}
        if (
            settings.db_ssl_mode in ("require", "verify-ca", "verify-full")
            and "ssl=" not in settings.database_url
        ):
            if settings.db_ssl_mode in ("verify-ca", "verify-full"):
                ssl_ctx = ssl.create_default_context()
                ssl_ctx.verify_mode = ssl.CERT_REQUIRED
                ssl_ctx.check_hostname = settings.db_ssl_mode == "verify-full"
                connect_args["ssl"] = ssl_ctx
            else:
                connect_args["ssl"] = "require"

        _engine = create_async_engine(
            settings.database_url,
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            echo=settings.db_echo,
            pool_pre_ping=settings.db_pool_pre_ping,
            pool_timeout=settings.db_pool_timeout,
            pool_recycle=settings.db_pool_recycle,
            connect_args=connect_args if connect_args else {},
        )
        _session_factory = async_sessionmaker(
            bind=_engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the async session factory, initializing engine if needed."""
    get_engine()
    assert _session_factory is not None
    return _session_factory


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async database session."""
    settings = get_settings()
    session_factory = get_session_factory()
    async with session_factory() as session:
        try:
            if getattr(settings, "db_enforce_runtime_role", False):
                await enforce_runtime_role(session)
            yield session
        except BaseException:
            await session.rollback()
            raise
        finally:
            await session.close()


async def get_runtime_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async session running under ``finops_app_runtime``."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        try:
            await enforce_runtime_role(session)
            yield session
        except BaseException:
            await session.rollback()
            raise
        finally:
            await session.close()


async def enforce_runtime_role(session: AsyncSession) -> None:
    """Switch the current transaction to the non-BYPASSRLS ``finops_app_runtime`` role.

    Uses ``SET LOCAL ROLE`` so the role switch is scoped strictly to the current
    transaction and resets automatically when the connection returns to the pool.
    """
    bind = session.get_bind()
    dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
    if dialect_name == "postgresql":
        await session.execute(text("SET LOCAL ROLE finops_app_runtime"))


async def validate_runtime_db_identity(
    session: AsyncSession,
    app_env: str | None = None,
) -> dict[str, Any]:
    """Verify the active database identity does not hold superuser or BYPASSRLS privileges.

    In ``staging`` or ``production``, raises ``RuntimeError`` (fail closed) if
    ``current_user`` has ``rolsuper`` or ``rolbypassrls``. Never logs credentials or DSNs.
    """
    env_name = (app_env or get_settings().app_env).strip().lower()
    bind = session.get_bind()
    dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
    if dialect_name != "postgresql":
        return {
            "dialect": dialect_name,
            "app_env": env_name,
            "session_user": None,
            "current_user": None,
            "rolsuper": False,
            "rolbypassrls": False,
            "validated": True,
        }

    row = (
        await session.execute(
            text(
                """
                SELECT
                    session_user::text AS session_user,
                    current_user::text AS current_user,
                    r.rolsuper AS rolsuper,
                    r.rolbypassrls AS rolbypassrls
                FROM pg_roles r
                WHERE r.rolname = current_user
                """
            )
        )
    ).mappings().first()

    if row is None:
        raise RuntimeError("Unable to resolve current PostgreSQL runtime role.")

    info = {
        "dialect": "postgresql",
        "app_env": env_name,
        "session_user": str(row["session_user"]),
        "current_user": str(row["current_user"]),
        "rolsuper": bool(row["rolsuper"]),
        "rolbypassrls": bool(row["rolbypassrls"]),
    }

    if info["rolsuper"] or info["rolbypassrls"]:
        logger.warning(
            "unsafe_runtime_database_identity",
            app_env=env_name,
            current_user=info["current_user"],
            rolsuper=info["rolsuper"],
            rolbypassrls=info["rolbypassrls"],
        )
        if env_name in ("staging", "production"):
            raise RuntimeError(
                f"Unsafe database runtime role '{info['current_user']}' in {env_name}: "
                "rolsuper and rolbypassrls must both be FALSE."
            )
    else:
        logger.info(
            "validated_runtime_database_identity",
            app_env=env_name,
            current_user=info["current_user"],
            session_user=info["session_user"],
        )

    info["validated"] = not (info["rolsuper"] or info["rolbypassrls"])
    return info


_SAFE_TENANT_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


async def set_tenant_context(
    session: AsyncSession,
    tenant_id: str,
    *,
    require_context: bool = False,
) -> None:
    """Set transaction-local PostgreSQL RLS tenant context (pooled-connection safe).

    Uses ``SET LOCAL`` (via ``set_config(..., is_local => true)``) so the setting
    never leaks across pooled connections after commit/rollback.
    """
    clean = (tenant_id or "").strip()
    if not _SAFE_TENANT_ID_RE.match(clean):
        raise ValueError(f"Invalid tenant_id for RLS context: {tenant_id!r}")
    bind = session.get_bind()
    dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
    if dialect_name == "postgresql":
        await session.execute(
            text("SELECT set_config('app.current_tenant_id', :tid, true)"),
            {"tid": clean},
        )
        if require_context:
            await session.execute(
                text("SELECT set_config('app.require_tenant_context', 'on', true)")
            )


async def check_db_health(timeout_seconds: float = 2.0) -> dict[str, Any]:
    """Asynchronously probe database connectivity with SELECT 1.

    Returns a status dictionary detailing connectivity and any error message.
    Does not raise exceptions.
    """
    settings = get_settings()
    engine = get_engine()

    async def _probe() -> None:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    try:
        await asyncio.wait_for(_probe(), timeout=timeout_seconds)
        return {
            "status": "connected",
            "url_host": engine.url.host,
            "database": engine.url.database,
            "driver": engine.url.drivername,
        }
    except Exception as exc:
        logger.warning(
            "database_readiness_probe_failed",
            error_type=type(exc).__name__,
        )
        return {
            "status": "disconnected",
            "error": "database_unreachable",
            "configured_env": settings.app_env,
        }


async def close_db_engine() -> None:
    """Dispose of the database engine and connection pool during application shutdown."""
    global _engine, _session_factory
    if _engine is not None:
        logger.info("disposing_database_engine")
        await _engine.dispose()
        _engine = None
        _session_factory = None
