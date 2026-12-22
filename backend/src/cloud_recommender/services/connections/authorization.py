"""Centralized authorized connection resolution (Phase 05.8-H.2, decision D2).

Every route that receives a client-supplied ``connection_id`` resolves it here BEFORE touching
provider credentials, database records or cached responses:

    ctx = await resolve_authorized_connection(user, connection_id, ConnectionPermission.READ)

Resolution (deny by default):

1. The caller's tenant is the request-bound RLS tenant (``core.auth.rls_tenant_for``); a real user
   without a tenant gets 403 ``TENANT_CONTEXT_REQUIRED``. There is no ``"default"`` tenant.
2. Persistent connections (``cloud_connections`` UUID ids) must belong to the caller's tenant. The
   owner always has access; other members of the same tenant only when the connection is
   organization-shared (``integration_config.organization_shared = true``).
3. Live session connections (Azure session store / AWS session-only secrets) are owner-only.
4. Deployment-registered connections (configuration-defined Databricks workspaces) are visible only
   to the organization they are bound to in ``ORGANIZATION_CONNECTION_TENANTS_JSON``.
5. Tenant-owned Databricks workspaces saved by a user (``cloud_connections`` provider
   ``databricks`` whose ``integration_config.connection_id`` matches) follow rule 2.
6. The local development identity (development/testing only, never hosted) may use any
   syntactically valid connection under its own ``dev`` tenant.

Anything else, including another tenant's connection, raises 404 ``CONNECTION_NOT_FOUND`` so a
cross-tenant id is indistinguishable from a missing one. Insufficient role raises 403.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import structlog
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select

from cloud_recommender.api.connection_deps import get_connection_repository
from cloud_recommender.core.auth import (
    PROVIDER_REFRESH_ROLES,
    RESTRICTED_ROLES,
    AuthenticatedUser,
    get_current_user,
    has_any_role,
    owner_key_for,
    rls_tenant_for,
)
from cloud_recommender.core.config import Settings, get_settings, is_hosted_runtime

logger = structlog.get_logger(__name__)

_SAFE_CONNECTION_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
BUILTIN_DEPLOYMENT_CONNECTION_IDS: frozenset[str] = frozenset(
    {"databricks-azure-dev", "databricks-azure-prod", "databricks-finops-dev"}
)
DEV_TENANT = "dev"


class ConnectionPermission(StrEnum):
    READ = "read"  # view persisted/derived data, exports, analysis
    OPERATE = "operate"  # start provider work (ingestion/enqueue): FinOpsAnalyst or FinOpsAdmin
    MANAGE = "manage"  # change the connection itself: owner, or FinOpsAdmin of the tenant


@dataclass(frozen=True)
class AuthorizedConnection:
    tenant_id: str
    owner_key: str
    connection_id: str
    shared: bool
    source: str  # persistent | session | deployment | databricks_record | development
    provider: str | None = None
    workspace_id: str | None = None

    def cache_scope(self) -> str:
        """Stable cache-key component binding a response to tenant + connection."""
        return f"{self.tenant_id}|{self.connection_id}"


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={"error_code": "CONNECTION_NOT_FOUND", "message": "Connection not found."},
    )


def _forbidden(code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN, detail={"error_code": code, "message": message}
    )


def is_development_identity_allowed(user: AuthenticatedUser, settings: Settings) -> bool:
    return bool(
        user.is_development_identity
        and settings.app_env in ("development", "testing")
        and not is_hosted_runtime()
    )


def authorized_tenant_for(user: AuthenticatedUser, settings: Settings | None = None) -> str:
    """The caller's data tenant (request-bound RLS tenant). Never falls back to ``default``."""
    settings = settings or get_settings()
    if user.is_development_identity:
        if not is_development_identity_allowed(user, settings):
            raise _forbidden("TENANT_CONTEXT_REQUIRED", "Missing tenant context.")
        return DEV_TENANT
    tenant = rls_tenant_for(user)
    if not tenant:
        raise _forbidden("TENANT_CONTEXT_REQUIRED", "Missing tenant context.")
    return tenant


def organization_connection_tenants(settings: Settings) -> dict[str, str]:
    raw = (getattr(settings, "organization_connection_tenants_json", None) or "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        logger.warning("organization_connection_tenants_invalid_json")
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        str(k).strip(): str(v).strip().lower()
        for k, v in data.items()
        if isinstance(k, str) and isinstance(v, str) and str(k).strip() and str(v).strip()
    }


def deployment_connection_ids(settings: Settings) -> set[str]:
    ids = set(BUILTIN_DEPLOYMENT_CONNECTION_IDS)
    raw = (getattr(settings, "databricks_workspaces_json", None) or "").strip()
    if raw:
        try:
            for item in json.loads(raw) or []:
                if isinstance(item, dict) and str(item.get("connection_id") or "").strip():
                    ids.add(str(item["connection_id"]).strip())
        except (ValueError, TypeError):
            pass
    return ids | set(organization_connection_tenants(settings))


def _check_permission(
    ctx: AuthorizedConnection, user: AuthenticatedUser, permission: ConnectionPermission
) -> AuthorizedConnection:
    if permission is ConnectionPermission.OPERATE and not has_any_role(
        user, PROVIDER_REFRESH_ROLES
    ):
        raise _forbidden(
            "INSUFFICIENT_ROLE_FOR_PROVIDER_REFRESH",
            "Starting provider ingestion requires the FinOpsAnalyst or FinOpsAdmin role.",
        )
    if permission is ConnectionPermission.MANAGE:
        is_owner = ctx.owner_key == owner_key_for(user) and not ctx.shared
        if not is_owner and not has_any_role(user, RESTRICTED_ROLES):
            raise _forbidden(
                "CONNECTION_MANAGE_FORBIDDEN",
                "Only the connection owner or a FinOpsAdmin of the organization may change it.",
            )
    return ctx


async def _persistent_row(
    connection_id: str, tenant: str, owner: str, settings: Settings, repo: Any | None
) -> Any | None:
    """A cloud_connections record of ``tenant``: the caller's own first, then a same-tenant one.

    Uses the request's ``ConnectionRepository`` when given (so dependency overrides and the
    in-memory store are honoured); otherwise the store selected by ``CONNECTION_STORE``.
    Lookup failures fail closed (treated as not found).
    """
    from cloud_recommender.db.repositories.connection_repo import (
        InMemoryConnectionRepository,
        SqlConnectionRepository,
        in_memory_connection_repository,
    )

    if repo is None and settings.connection_store == "memory":
        repo = in_memory_connection_repository
    try:
        if repo is not None:
            own = await repo.get(owner, connection_id)
            if own is not None:
                return own
            if isinstance(repo, InMemoryConnectionRepository):
                row = repo._rows.get(connection_id)
                if row is not None and row.owner_key.split(":", 1)[0].lower() == tenant.lower():
                    return row
                return None
        try:
            parsed = uuid.UUID(connection_id)
        except ValueError:
            return None
        from cloud_recommender.db.models import CloudConnectionModel
        from cloud_recommender.db.session import get_session_factory, set_tenant_context

        stmt = select(CloudConnectionModel).where(CloudConnectionModel.id == parsed)
        if isinstance(repo, SqlConnectionRepository):
            session = repo._session
            await set_tenant_context(session, tenant)
            model = (await session.execute(stmt)).scalar_one_or_none()
        else:
            async with get_session_factory()() as session:
                await set_tenant_context(session, tenant)
                model = (await session.execute(stmt)).scalar_one_or_none()
    except Exception as exc:  # noqa: BLE001 - fail closed: unknown means not authorized
        logger.debug("persistent_connection_lookup_unavailable", error=type(exc).__name__)
        return None
    if model is None or str(model.owner_tid).lower() != tenant.lower():
        return None
    return model


async def _databricks_record(connection_id: str, tenant: str) -> Any | None:
    """A Databricks workspace saved by a member of ``tenant`` (cloud_connections, provider databricks)."""
    from cloud_recommender.db.models import CloudConnectionModel
    from cloud_recommender.db.session import get_session_factory, set_tenant_context

    try:
        async with get_session_factory()() as session:
            await set_tenant_context(session, tenant)
            rows = (
                (
                    await session.execute(
                        select(CloudConnectionModel).where(
                            CloudConnectionModel.provider == "databricks"
                        )
                    )
                )
                .scalars()
                .all()
            )
    except Exception as exc:  # noqa: BLE001 - fail closed: unknown means not authorized
        logger.debug("databricks_connection_lookup_unavailable", error=type(exc).__name__)
        return None
    for row in rows:
        cfg = dict(row.integration_config or {})
        if str(row.owner_tid).lower() != tenant.lower():
            continue
        if (
            str(row.id) == connection_id
            or str(row.scope_id or "") == connection_id
            or str(cfg.get("connection_id") or "") == connection_id
            or str(row.credential_client_id or "") == connection_id[:64]
        ):
            return row
    return None


def _row_owner_key(row: Any) -> str:
    owner_key = getattr(row, "owner_key", None)
    if owner_key:
        return str(owner_key)
    return f"{row.owner_tid}:{row.owner_oid}"


def _ctx_from_row(
    row: Any,
    user: AuthenticatedUser,
    tenant: str,
    connection_id: str,
    source: str,
    permission: ConnectionPermission = ConnectionPermission.READ,
) -> AuthorizedConnection:
    owner = _row_owner_key(row)
    cfg = dict(getattr(row, "integration_config", None) or {})
    shared = owner != owner_key_for(user)
    org_shared = cfg.get("organization_shared") is True
    if shared and not org_shared:
        # A personal connection owned by another member of the same tenant. It stays hidden (404)
        # for everyone — preserving data isolation for READ/OPERATE — EXCEPT an organization
        # FinOpsAdmin performing a lifecycle MANAGE action (Phase 05.8-H.2, D5: the owner OR an
        # organization FinOpsAdmin may manage a personal connection). The elevated access is scoped
        # to MANAGE only, so admin role never widens data visibility.
        if permission is ConnectionPermission.MANAGE and has_any_role(user, RESTRICTED_ROLES):
            return AuthorizedConnection(
                tenant_id=tenant,
                owner_key=owner,
                connection_id=connection_id,
                shared=False,
                source=source,
                provider=str(getattr(row, "provider", "") or "") or None,
                workspace_id=str(getattr(row, "scope_id", "") or "") or None,
            )
        raise _not_found()
    return AuthorizedConnection(
        tenant_id=tenant,
        owner_key=owner,
        connection_id=connection_id,
        shared=shared,
        source=source,
        provider=str(getattr(row, "provider", "") or "") or None,
        workspace_id=str(getattr(row, "scope_id", "") or "") or None,
    )


async def resolve_authorized_connection(
    user: AuthenticatedUser,
    connection_id: str,
    permission: ConnectionPermission = ConnectionPermission.READ,
    *,
    settings: Settings | None = None,
    repo: Any | None = None,
) -> AuthorizedConnection:
    """Authorize ``connection_id`` for ``user`` or raise 404 (missing/foreign) / 403 (role)."""
    settings = settings or get_settings()
    if not isinstance(user, AuthenticatedUser):
        raise _forbidden("AUTHENTICATION_REQUIRED", "Authentication is required.")
    tenant = authorized_tenant_for(user, settings)
    cid = (connection_id or "").strip()
    if not _SAFE_CONNECTION_ID.match(cid):
        raise _not_found()

    if is_development_identity_allowed(user, settings):
        ctx = AuthorizedConnection(
            tenant_id=DEV_TENANT,
            owner_key=owner_key_for(user),
            connection_id=cid,
            shared=False,
            source="development",
        )
        return _check_permission(ctx, user, permission)

    owner = owner_key_for(user)

    # Live session connections (owner-only, in-memory).
    from cloud_recommender.services.azure_live.session_store import azure_session_store

    az = azure_session_store._sessions.get(cid)
    if az is not None and az.owner_key == owner:
        return _check_permission(
            AuthorizedConnection(tenant, owner, cid, False, "session", "azure"), user, permission
        )
    from cloud_recommender.services.connections.secret_store import get_session_secret_store

    if get_session_secret_store().get(owner, cid) is not None:
        return _check_permission(
            AuthorizedConnection(tenant, owner, cid, False, "session", "aws"), user, permission
        )

    # Persistent tenant-owned connections.
    row = await _persistent_row(cid, tenant, owner, settings, repo)
    if row is not None:
        return _check_permission(
            _ctx_from_row(row, user, tenant, cid, "persistent", permission), user, permission
        )

    # User-saved Databricks workspaces of this tenant (checked before deployment fallback
    # so tenant-owned connections with logical IDs like 'databricks-azure-dev' remain visible).
    record = await _databricks_record(cid, tenant)
    if record is not None:
        return _check_permission(
            _ctx_from_row(record, user, tenant, cid, "databricks_record", permission),
            user,
            permission,
        )

    # Deployment-registered connections: explicit organization binding only.
    bound = organization_connection_tenants(settings).get(cid)
    if cid in deployment_connection_ids(settings):
        if bound and bound == tenant.lower():
            ctx = AuthorizedConnection(
                tenant_id=tenant,
                owner_key=f"organization:{bound}",
                connection_id=cid,
                shared=True,
                source="deployment",
                provider="databricks",
            )
            return _check_permission(ctx, user, permission)
        raise _not_found()
    raise _not_found()


async def filter_authorized_connection_ids(
    user: AuthenticatedUser, connection_ids: list[str], *, settings: Settings | None = None
) -> set[str]:
    """Subset of ``connection_ids`` the caller may read (used to filter listings)."""
    allowed: set[str] = set()
    for cid in connection_ids:
        try:
            await resolve_authorized_connection(
                user, cid, ConnectionPermission.READ, settings=settings
            )
        except HTTPException:
            continue
        allowed.add(cid)
    return allowed


def _route_connection_id(request: Request) -> str | None:
    """``connection_id`` from the path, the query string, or the route's declared query default."""
    cid = request.path_params.get("connection_id") or request.query_params.get("connection_id")
    if cid:
        return str(cid)
    route = request.scope.get("route")
    dependant = getattr(route, "dependant", None)
    for param in getattr(dependant, "query_params", []) or []:
        if getattr(param, "name", None) == "connection_id" or getattr(param, "alias", None) == (
            "connection_id"
        ):
            default = getattr(getattr(param, "field_info", None), "default", None)
            if isinstance(default, str) and default:
                return default
    return None


async def authorize_route_connection(
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    repo: Any = Depends(get_connection_repository),
) -> AuthorizedConnection | None:
    """Router-level dependency: authorize the route's connection before the handler runs.

    Resolves path/query ``connection_id`` (including a route's default) and stores the result on
    ``request.state.authorized_connection``; handlers that take the connection from the request
    body call ``resolve_authorized_connection`` themselves.
    """
    cid = _route_connection_id(request)
    if cid is None:
        return None
    ctx = await resolve_authorized_connection(
        user, cid, ConnectionPermission.READ, settings=settings, repo=repo
    )
    request.state.authorized_connection = ctx
    return ctx
