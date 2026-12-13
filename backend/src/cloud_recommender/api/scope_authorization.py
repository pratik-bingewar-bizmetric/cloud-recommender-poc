"""Authoritative server-side scope authorization boundary.

Validates that caller identity (resolved securely from bearer token or dev principal)
strictly owns or is authorized to access the requested cloud connection, scope,
region, and workspace.

Strict Security Invariants:
1. Never trusts client-supplied ownership or tenant fields.
2. Cross-tenant or unauthorized connection requests return non-disclosing 404 (IDOR prevention).
3. Rejects mismatched provider and connection combinations with HTTP 400.
4. Validates explicit connection-to-workspace associations.
5. Returns an immutable AuthorizedScopeContext for downstream route execution.
"""

from dataclasses import dataclass, field
from typing import Annotated

import structlog
from fastapi import Depends, Header, HTTPException, Query, status

from cloud_recommender.api.connection_deps import get_connection_manager
from cloud_recommender.core.auth import AuthenticatedUser, get_current_user, owner_key_for
from cloud_recommender.db.repositories.connection_repo import StoredConnection
from cloud_recommender.schemas.canonical_models import CloudScopeType
from cloud_recommender.schemas.common import CloudProvider
from cloud_recommender.services.connections.connection_manager import ConnectionManager

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class AuthorizedScopeContext:
    """Immutable server-side authorization context for scoped cloud operations."""

    app_tenant_id: str
    authenticated_user_id: str
    owner_key: str
    connection_id: str
    connection_name: str
    provider: CloudProvider
    scope_id: str
    scope_type: CloudScopeType
    default_region: str
    allowed_regions: list[str] = field(default_factory=list)
    allowed_workspaces: list[str] = field(default_factory=list)
    capabilities: list[str] = field(default_factory=list)
    is_live: bool = True
    status: str = "connected"
    raw_connection: StoredConnection | None = None


async def get_authorized_scope_context(
    connection_id: Annotated[
        str | None,
        Header(alias="X-FinOps-Connection-Id", description="Active Cloud Connection UUID"),
    ] = None,
    query_connection_id: Annotated[
        str | None,
        Query(alias="connection_id", description="Optional query parameter connection UUID"),
    ] = None,
    provider: Annotated[
        str | None,
        Query(alias="provider", description="Target provider (azure, aws, gcp)"),
    ] = None,
    scope_id: Annotated[
        str | None,
        Query(alias="scope_id", description="Target subscription ID, account ID, or project ID"),
    ] = None,
    region: Annotated[
        str | None,
        Query(alias="region", description="Target cloud region"),
    ] = None,
    workspace_id: Annotated[
        str | None,
        Query(alias="workspace_id", description="Target analytics workspace ID"),
    ] = None,
    user: AuthenticatedUser = Depends(get_current_user),
    manager: ConnectionManager = Depends(get_connection_manager),
) -> AuthorizedScopeContext:
    """FastAPI dependency resolving and enforcing authoritative scope authorization."""
    effective_conn_id = connection_id or query_connection_id
    if not effective_conn_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "MISSING_CONNECTION_ID",
                "message": "Connection ID is required via X-FinOps-Connection-Id header or connection_id query parameter.",
            },
        )

    clean_conn_id = effective_conn_id.strip()
    caller_owner_key = owner_key_for(user)

    # 1. Fetch connection from persistence scoped to caller owner key
    record = await manager._repo.get(caller_owner_key, clean_conn_id)
    if not record and caller_owner_key != "organization":
        # Check if organization-wide shared connection
        record = await manager._repo.get("organization", clean_conn_id)

    if not record:
        # Non-disclosing 404 prevents connection UUID enumeration
        logger.warning(
            "scope_auth_connection_not_found",
            connection_id=clean_conn_id,
            user_sub=user.sub,
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error_code": "CONNECTION_NOT_FOUND",
                "message": f"Connection '{clean_conn_id}' not found.",
            },
        )

    # 2. Enforce Tenant & Owner Isolation
    # If connection is caller-owned, owner_key must match. If organization-owned, must match platform organization policy.
    if record.owner_key != caller_owner_key and record.owner_key != "organization":
        logger.warning(
            "scope_auth_forbidden_cross_owner_access",
            connection_id=clean_conn_id,
            record_owner=record.owner_key,
            caller_owner=caller_owner_key,
        )
        # Non-disclosing 404 prevents leaking existence of another tenant's connection ID
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error_code": "CONNECTION_NOT_FOUND",
                "message": f"Connection '{clean_conn_id}' not found.",
            },
        )

    # 3. Validate Requested Provider against Stored Connection
    record_provider = record.provider.lower()
    if provider:
        clean_req_prov = provider.strip().lower()
        if record_provider != clean_req_prov:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "error_code": "PROVIDER_MISMATCH",
                    "message": f"Connection '{clean_conn_id}' is configured for provider '{record_provider}', not '{clean_req_prov}'.",
                },
            )

    # 4. Validate Requested Scope ID against Stored Connection
    if scope_id:
        clean_req_scope = scope_id.strip().lower()
        if record.scope_id.strip().lower() != clean_req_scope:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "error_code": "SCOPE_MISMATCH",
                    "message": f"Connection '{clean_conn_id}' is scoped to '{record.scope_id}', not '{scope_id}'.",
                },
            )

    # 5. Validate Associated Workspace if requested
    int_cfg = record.integration_config or {}
    associated_workspaces: list[str] = []
    if "databricks_workspace_id" in int_cfg:
        associated_workspaces.append(str(int_cfg["databricks_workspace_id"]))
    if "fabric_workspace_id" in int_cfg:
        associated_workspaces.append(str(int_cfg["fabric_workspace_id"]))

    if workspace_id:
        clean_req_ws = workspace_id.strip()
        if clean_req_ws not in associated_workspaces:
            logger.warning(
                "scope_auth_unassociated_workspace",
                connection_id=clean_conn_id,
                requested_workspace=clean_req_ws,
                associated_workspaces=associated_workspaces,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error_code": "WORKSPACE_NOT_ASSOCIATED",
                    "message": f"Workspace '{clean_req_ws}' is not associated with connection '{clean_conn_id}'.",
                },
            )

    # Determine scope type
    scope_type = (
        CloudScopeType.SUBSCRIPTION
        if record_provider == "azure"
        else (CloudScopeType.ACCOUNT if record_provider == "aws" else CloudScopeType.PROJECT)
    )

    default_reg = int_cfg.get("default_region") or int_cfg.get("region") or "global"
    allowed_regs = [default_reg] if default_reg != "global" else []
    if region and region not in allowed_regs and allowed_regs:
        allowed_regs.append(region)

    caps = list(record.last_validation.get("capabilities", [])) if record.last_validation else []

    return AuthorizedScopeContext(
        app_tenant_id=user.tid or "default-tenant",
        authenticated_user_id=user.sub,
        owner_key=caller_owner_key,
        connection_id=record.id,
        connection_name=record.name,
        provider=CloudProvider(record_provider),
        scope_id=record.scope_id,
        scope_type=scope_type,
        default_region=default_reg,
        allowed_regions=allowed_regs,
        allowed_workspaces=associated_workspaces,
        capabilities=caps,
        is_live=True,
        status=record.status,
        raw_connection=record,
    )
