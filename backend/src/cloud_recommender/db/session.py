"""SQLAlchemy 2.0 asynchronous database engine and session factory."""

import asyncio
import contextvars
import re
import ssl
from collections.abc import AsyncGenerator
from typing import Any

import structlog
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session

from cloud_recommender.core.config import get_settings

logger = structlog.get_logger(__name__)

# Lazy engine and session factory references.
# Engine is NOT created on module import.
_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None

# Request/task-scoped RLS tenant, bound by authentication (copied into child tasks automatically).
_rls_tenant: contextvars.ContextVar[str | None] = contextvars.ContextVar("rls_tenant", default=None)
_RLS_TENANT_INFO_KEY = "rls_tenant_id"


def bind_rls_tenant(tenant_id: str | None) -> contextvars.Token[str | None]:
    """Bind the RLS tenant for the current request/task. Invalid values bind nothing (fail closed)."""
    clean = (tenant_id or "").strip()
    return _rls_tenant.set(clean if clean and _SAFE_TENANT_ID_RE.match(clean) else None)


def current_rls_tenant() -> str | None:
    return _rls_tenant.get()


class RlsSession(Session):
    """Session class whose every transaction re-applies tenant context and verifies the runtime role."""


def _rls_after_begin(session: Session, _transaction: Any, connection: Any) -> None:
    """Runs at the start of EVERY transaction (incl. after commit/rollback and on pooled reuse).

    ``set_config(..., true)`` is transaction-local, so context never leaks between pooled uses; it
    is re-applied here from the session (explicit ``set_tenant_context``) or the bound request tenant.
    With enforcement on, the effective role is verified and the transaction fails closed otherwise.
    """
    if connection.dialect.name != "postgresql":
        return
    tenant = session.info.get(_RLS_TENANT_INFO_KEY) or _rls_tenant.get() or ""
    row = connection.execute(
        text("SELECT current_user::text, set_config('app.current_tenant_id', :tid, true)"),
        {"tid": tenant},
    ).first()
    expected = session.info.get("rls_expected_role")
    if expected and (row is None or row[0] != expected):
        raise RuntimeError(
            f"Database transaction is not running as the restricted runtime role '{expected}'."
        )


event.listen(RlsSession, "after_begin", _rls_after_begin)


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
        session_info: dict[str, Any] = {}
        if getattr(settings, "runtime_role_enforced", False):
            runtime_role = getattr(settings, "db_runtime_role", "finops_app_runtime")

            def _set_runtime_role(dbapi_conn: Any, _record: Any) -> None:
                # Session-level role for the connection's whole life: survives commit/rollback and
                # pool reuse. The login identity is itself unprivileged (validated at startup).
                # Committed immediately: the driver opens an implicit transaction, and a rolled-back
                # SET ROLE would silently revert to the login identity.
                cur = dbapi_conn.cursor()
                cur.execute(f'SET SESSION ROLE "{runtime_role}"')
                cur.close()
                dbapi_conn.commit()

            event.listen(_engine.sync_engine, "connect", _set_runtime_role)
            session_info["rls_expected_role"] = runtime_role
        _session_factory = async_sessionmaker(
            bind=_engine,
            class_=AsyncSession,
            sync_session_class=RlsSession,
            expire_on_commit=False,
            autoflush=False,
            info=session_info,
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the async session factory, initializing engine if needed."""
    get_engine()
    assert _session_factory is not None
    return _session_factory


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async database session."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        try:
            # Restricted role is applied per connection at the engine level when enforced and
            # verified at every transaction begin; SET LOCAL ROLE here is defence in depth.
            settings = get_settings()
            enforced = getattr(settings, "runtime_role_enforced", None)
            if enforced is None:
                enforced = bool(getattr(settings, "db_enforce_runtime_role", False))
            if enforced:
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

    In ``direct_restricted`` identity mode this is a no-op — the login identity is used
    directly and tenant isolation relies on RLS policies with ``app.current_tenant_id``.
    """
    settings = get_settings()
    if getattr(settings, "db_identity_mode", "runtime_role") == "direct_restricted":
        return
    bind = session.get_bind()
    dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
    if dialect_name == "postgresql":
        role = getattr(settings, "db_runtime_role", "finops_app_runtime")
        await session.execute(text(f'SET LOCAL ROLE "{role}"'))


async def validate_runtime_db_identity(
    session: AsyncSession,
    app_env: str | None = None,
    *,
    runtime_role: str | None = None,
    enforce: bool | None = None,
) -> dict[str, Any]:
    """Verify the LOGIN identity (``session_user``) and effective role are restricted.

    Supports two identity modes controlled by ``Settings.db_identity_mode``:

    **runtime_role** (default): Fails when enforcement applies and the login is not a member
    of the NOLOGIN runtime role, or the runtime role doesn't exist, or any reachable role is
    SUPERUSER/BYPASSRLS/CREATEROLE.

    **direct_restricted**: The login identity is validated directly — it must not be SUPERUSER,
    BYPASSRLS, or CREATEROLE. No runtime role membership is required. Tenant isolation relies
    on forced RLS with ``app.current_tenant_id``.

    Never logs credentials or DSNs.
    """
    settings = get_settings()
    identity_mode = settings.db_identity_mode
    env_name = (app_env or settings.app_env).strip().lower()

    if identity_mode == "direct_restricted":
        return await _validate_direct_restricted_identity(session, env_name)

    if enforce is not None:
        must_enforce = enforce
    else:
        must_enforce = env_name in ("staging", "production") or settings.runtime_role_enforced
    role = runtime_role or settings.db_runtime_role
    bind = session.get_bind()
    dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
    if dialect_name != "postgresql":
        return {"dialect": dialect_name, "app_env": env_name, "validated": True}

    row = (
        (
            await session.execute(
                text(
                    """
                WITH RECURSIVE reach(oid) AS (
                    SELECT r.oid FROM pg_roles r WHERE r.rolname = session_user
                    UNION
                    SELECT m.roleid FROM pg_auth_members m JOIN reach ON m.member = reach.oid
                )
                SELECT
                    session_user::text AS session_user,
                    current_user::text AS current_user,
                    bool_or(r.rolsuper) AS any_super,
                    bool_or(r.rolbypassrls) AS any_bypassrls,
                    bool_or(r.rolcreaterole) AS any_createrole,
                    bool_or(r.rolname IN ('pg_write_all_data', 'pg_read_all_data',
                                          'pg_execute_server_program')) AS any_dangerous_builtin,
                    bool_or(r.rolname = :role) AS member_of_runtime,
                    (SELECT rr.rolcanlogin OR rr.rolsuper OR rr.rolbypassrls
                       FROM pg_roles rr WHERE rr.rolname = :role) AS runtime_role_unsafe
                FROM reach JOIN pg_roles r ON r.oid = reach.oid
                """
                ),
                {"role": role},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise RuntimeError("Unable to resolve the PostgreSQL runtime identity.")

    problems: list[str] = []
    if row["any_super"]:
        problems.append(
            "login identity is or can reach a SUPERUSER role "
            "(rolsuper and rolbypassrls must both be FALSE)"
        )
    if row["any_bypassrls"]:
        problems.append(
            "login identity is or can reach a BYPASSRLS role "
            "(rolsuper and rolbypassrls must both be FALSE)"
        )
    if row["any_createrole"]:
        problems.append("login identity is or can reach a CREATEROLE role")
    if row["any_dangerous_builtin"]:
        problems.append("login identity is a member of a pg_*_all_data/server-program role")
    if not row["member_of_runtime"]:
        problems.append(f"login identity is not a member of runtime role '{role}'")
    if row["runtime_role_unsafe"] is None:
        problems.append(f"runtime role '{role}' does not exist")
    elif row["runtime_role_unsafe"]:
        problems.append(f"runtime role '{role}' must be NOLOGIN, NOSUPERUSER, NOBYPASSRLS")
    if must_enforce and row["current_user"] != role:
        problems.append(f"effective role is '{row['current_user']}', expected '{role}'")

    info = {
        "dialect": "postgresql",
        "app_env": env_name,
        "identity_mode": "runtime_role",
        "session_user": str(row["session_user"]),
        "current_user": str(row["current_user"]),
        "rolsuper": bool(row["any_super"]),
        "rolbypassrls": bool(row["any_bypassrls"]),
        "enforced": must_enforce,
        "problems": problems,
        "validated": not problems,
    }
    if problems:
        logger.warning("unsafe_runtime_database_identity", app_env=env_name, problems=problems)
        if must_enforce:
            raise RuntimeError("Unsafe database runtime identity: " + "; ".join(problems))
    else:
        logger.info(
            "validated_runtime_database_identity",
            app_env=env_name,
            session_user=info["session_user"],
            current_user=info["current_user"],
        )
    return info


async def _validate_direct_restricted_identity(
    session: AsyncSession,
    env_name: str,
) -> dict[str, Any]:
    """Validate the login identity for direct_restricted mode.

    The login must not be SUPERUSER, BYPASSRLS, CREATEROLE, or a member of dangerous
    built-in roles.  It also must not own tables that have FORCE ROW LEVEL SECURITY with
    a ``definer_owner_access`` policy — such ownership lets the runtime bypass tenant RLS
    on those tables (the policy grants unrestricted access when ``current_user`` equals
    the table owner).

    Use a dedicated non-owner login (provisioned via ``finops_grant_api_access()``) so
    that ``definer_owner_access`` only matches inside SECURITY DEFINER functions.
    No NOLOGIN group role is required.
    """
    bind = session.get_bind()
    dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
    if dialect_name != "postgresql":
        return {
            "dialect": dialect_name,
            "app_env": env_name,
            "identity_mode": "direct_restricted",
            "validated": True,
        }

    row = (
        (
            await session.execute(
                text(
                    """
                WITH RECURSIVE reach(oid) AS (
                    SELECT r.oid FROM pg_roles r WHERE r.rolname = session_user
                    UNION
                    SELECT m.roleid FROM pg_auth_members m JOIN reach ON m.member = reach.oid
                )
                SELECT
                    session_user::text AS session_user,
                    current_user::text AS current_user,
                    bool_or(r.rolsuper) AS any_super,
                    bool_or(r.rolbypassrls) AS any_bypassrls,
                    bool_or(r.rolcreaterole) AS any_createrole,
                    bool_or(r.rolname IN ('pg_write_all_data', 'pg_read_all_data',
                                          'pg_execute_server_program')) AS any_dangerous_builtin
                FROM reach JOIN pg_roles r ON r.oid = reach.oid
                """
                ),
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise RuntimeError("Unable to resolve the PostgreSQL runtime identity.")

    problems: list[str] = []
    if row["any_super"]:
        problems.append("login identity is or can reach a SUPERUSER role")
    if row["any_bypassrls"]:
        problems.append("login identity is or can reach a BYPASSRLS role")
    if row["any_createrole"]:
        problems.append("login identity is or can reach a CREATEROLE role")
    if row["any_dangerous_builtin"]:
        problems.append("login identity is a member of a pg_*_all_data/server-program role")

    owned_rls_tables = (
        (
            await session.execute(
                text(
                    """
                SELECT c.relname::text
                FROM pg_catalog.pg_class c
                JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                JOIN pg_catalog.pg_policy p ON p.polrelid = c.oid
                WHERE n.nspname = 'public'
                  AND c.relkind = 'r'
                  AND c.relrowsecurity
                  AND c.relforcerowsecurity
                  AND c.relowner = (SELECT r.oid FROM pg_catalog.pg_roles r
                                    WHERE r.rolname = session_user)
                  AND p.polname = 'definer_owner_access'
                ORDER BY c.relname
                """
                ),
            )
        )
        .scalars()
        .all()
    )

    if owned_rls_tables:
        problems.append(
            f"login identity owns {len(owned_rls_tables)} table(s) with FORCE RLS and "
            f"definer_owner_access policy, which defeats tenant isolation: "
            f"{', '.join(str(t) for t in owned_rls_tables)}. "
            f"Use a dedicated non-owner API login provisioned via "
            f"finops_grant_api_access('<login>')"
        )

    info = {
        "dialect": "postgresql",
        "app_env": env_name,
        "identity_mode": "direct_restricted",
        "session_user": str(row["session_user"]),
        "current_user": str(row["current_user"]),
        "rolsuper": bool(row["any_super"]),
        "rolbypassrls": bool(row["any_bypassrls"]),
        "owned_rls_tables": [str(t) for t in owned_rls_tables],
        "enforced": True,
        "problems": problems,
        "validated": not problems,
    }
    if problems:
        logger.warning("unsafe_direct_restricted_identity", app_env=env_name, problems=problems)
        raise RuntimeError("Unsafe database identity (direct_restricted): " + "; ".join(problems))

    logger.info(
        "validated_direct_restricted_identity",
        app_env=env_name,
        identity_mode="direct_restricted",
        session_user=info["session_user"],
    )
    return info


async def list_schedulable_tenant_ids(session: AsyncSession) -> list[str]:
    """Tenant ids eligible for scheduling, via the narrow SECURITY DEFINER directory function.

    Returns identifiers only (no financial data) so the restricted worker can iterate tenants
    and then set per-tenant RLS context for all real work.
    """
    rows = (await session.execute(text("SELECT tenant_id FROM finops_schedulable_tenants()"))).all()
    return [str(r[0]) for r in rows if r[0]]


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
    # Remember it so the after_begin hook re-applies it to every later transaction of this session.
    session.info[_RLS_TENANT_INFO_KEY] = clean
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
