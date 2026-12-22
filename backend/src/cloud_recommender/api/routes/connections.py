"""API endpoints for managing, discovering, and validating cloud connections.

Two kinds of connections are served by the same contract:

- **owned**: created by the caller with their own cloud credentials (Azure service principal);
  persisted, encrypted at rest, visible and editable only by the owner (404 for anyone else).
- **organization**: connections of the platform's own identity (read-only for ordinary users).

The application user (Entra token / explicit development identity) is separate from the cloud
account being connected: cloud credentials never come from the user's login token.
"""

from datetime import UTC, datetime
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, HTTPException, Response, status

from cloud_recommender.api.connection_deps import (
    get_connection_manager,
    get_connection_repository,
)
from cloud_recommender.core.auth import AuthenticatedUser, get_current_user, owner_key_for
from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.schemas.common import CloudProvider
from cloud_recommender.schemas.connection_lifecycle import (
    ConnectionLifecycleActionResponse,
    ExternalIdResponse,
    RotateCredentialsRequest,
)
from cloud_recommender.schemas.connections import (
    CloudConnection,
    ConnectionValidationResponse,
    CreateConnectionRequest,
    UpdateConnectionRequest,
    ValidateConnectionRequest,
)
from cloud_recommender.services.azure_live.validation import is_guid
from cloud_recommender.services.connections.authorization import (
    ConnectionPermission,
    resolve_authorized_connection,
)
from cloud_recommender.services.connections.connection_manager import ConnectionManager
from cloud_recommender.services.connections.connection_service import ConnectionService
from cloud_recommender.services.inventory.azure_inventory import AzureInventoryService
from cloud_recommender.services.inventory.gcp_inventory import GcpInventoryService

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/connections", tags=["Cloud Connections & Auth Lifecycle"])

Manager = Annotated[ConnectionManager, Depends(get_connection_manager)]
CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
Repo = Annotated[object, Depends(get_connection_repository)]


async def _authorized_manage_owner(
    user: AuthenticatedUser, connection_id: str, repo: object, settings: Settings
) -> str:
    """Phase 05.8-H.2 (D5): authorize a lifecycle change and return the connection's real owner key.

    ``resolve_authorized_connection`` with ``MANAGE`` admits the owner of a personal connection or
    an organization ``FinOpsAdmin``, and keeps organization-shared / deployment / ambiguous
    connections admin-only (404 for a foreign tenant, 403 for an insufficient role). The resolved
    owner key — not the caller's — is used for the store operation, so an administrator acts on the
    real owner's record without ownership alone granting any unrelated privilege.
    """
    ctx = await resolve_authorized_connection(
        user, connection_id, ConnectionPermission.MANAGE, settings=settings, repo=repo
    )
    return ctx.owner_key


def get_connection_service(settings: Settings = Depends(get_settings)) -> ConnectionService:
    azure_service = AzureInventoryService(settings=settings)
    gcp_service = GcpInventoryService(settings=settings)
    return ConnectionService(
        settings=settings, azure_service=azure_service, gcp_service=gcp_service
    )


@router.get(
    "",
    response_model=list[CloudConnection],
    status_code=status.HTTP_200_OK,
    summary="List the caller's own connections and the organization's connections (no secrets)",
)
async def list_connections(
    user: CurrentUser,
    manager: Manager,
    service: ConnectionService = Depends(get_connection_service),
) -> list[CloudConnection]:
    """Owned (persistent) connections first, then organization connections.

    Credentials, secrets and tokens are NEVER returned. If the connection store is unavailable the
    request fails loudly with 503 ``DATABASE_UNAVAILABLE`` rather than returning a partial list.
    """
    organization = await service.list_connections()
    try:
        owned = await manager.list(owner_key_for(user))
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("owned_connections_database_unavailable", error_type=type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "provider": "application",
                "error_code": "DATABASE_UNAVAILABLE",
                "message": "Connection metadata store is temporarily unavailable.",
                "retryable": True,
            },
        ) from exc
    owned_scopes = {(c.provider.value, c.scope_id.lower()) for c in owned}
    filtered_org = [
        c for c in organization if (c.provider.value, c.scope_id.lower()) not in owned_scopes
    ]
    return [*owned, *filtered_org]


@router.post(
    "",
    response_model=CloudConnection,
    status_code=status.HTTP_201_CREATED,
    summary="Create (validate, encrypt and save) a cloud connection",
)
async def create_connection(
    request: CreateConnectionRequest,
    user: CurrentUser,
    manager: Manager,
    service: ConnectionService = Depends(get_connection_service),
) -> CloudConnection:
    """Azure, GCP and AWS connections are validated with supplied credentials and saved encrypted.

    The owner is taken from the validated token, never from the request.
    """
    if request.provider in (CloudProvider.AZURE, CloudProvider.GCP, CloudProvider.AWS):
        return await manager.create(owner_key_for(user), request)
    return await service.create_connection(request)


@router.post(
    "/validate",
    response_model=ConnectionValidationResponse,
    status_code=status.HTTP_200_OK,
    summary="Validate access for a connection or scope",
)
async def validate_connection(
    request: ValidateConnectionRequest,
    user: CurrentUser,
    manager: Manager,
    service: ConnectionService = Depends(get_connection_service),
) -> ConnectionValidationResponse:
    """Validate an owned connection with its stored credential, explicit SP credentials, or an organization scope."""
    if request.provider == CloudProvider.AZURE and (
        request.auth_method == "service_principal"
        or request.azure_client_id
        or request.azure_client_secret
    ):
        from cloud_recommender.services.azure_live.validation import require_guid

        t_id = (
            require_guid(request.azure_tenant_id or "", "azure_tenant_id")
            if request.azure_tenant_id
            else None
        )
        c_id = (
            require_guid(request.azure_client_id or "", "azure_client_id")
            if request.azure_client_id
            else None
        )
        c_sec = (
            request.azure_client_secret.get_secret_value() if request.azure_client_secret else None
        )
        sub_id = require_guid(request.scope_id, "scope_id")
        if not (t_id and c_id and c_sec):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "provider": "azure",
                    "error_code": "MISSING_REQUIRED_FIELDS",
                    "message": "Tenant ID, Client ID, and Client Secret are required for Service Principal validation.",
                    "retryable": False,
                },
            )
        validation = await manager._validate(
            "service_principal",
            t_id,
            c_id,
            c_sec,
            sub_id,
            None,
            None,
            None,
        )
        validation.pop("token", None)
        overall = manager._overall_status(validation)
        return ConnectionValidationResponse(
            success=(overall == "connected"),
            connection_id=request.connection_id or f"sp-{sub_id[:8]}",
            provider=CloudProvider.AZURE,
            scope_id=sub_id,
            scope_name=sub_id,
            status=overall,  # type: ignore[arg-type]
            details="; ".join(
                f"{i['integration']}: {i['state']}" for i in validation.get("integrations", [])
            ),
            is_live=True,
        )
    if request.connection_id and is_guid(request.connection_id):
        validated = await manager.validate(owner_key_for(user), request.connection_id)
        ok = validated.status == "connected"
        details = "; ".join(
            f"{i.integration}: {i.state.value}" + (f" ({i.message})" if i.message else "")
            for i in validated.integrations
        )
        if not details and validated.warnings:
            details = "; ".join(validated.warnings)
        return ConnectionValidationResponse(
            success=ok,
            connection_id=validated.id,
            provider=validated.provider,
            scope_id=validated.scope_id,
            scope_name=validated.name,
            status=validated.status,
            details=details,
            permissions_verified=list(validated.capabilities),
            is_live=True,
        )
    return await service.validate_connection(
        provider=request.provider,
        scope_id=request.scope_id,
        connection_id=request.connection_id,
    )


@router.get(
    "/{connection_id}", response_model=CloudConnection, summary="Get one of your connections"
)
async def get_connection(
    connection_id: str, user: CurrentUser, manager: Manager
) -> CloudConnection:
    return await manager.get(owner_key_for(user), connection_id)


@router.post(
    "/{connection_id}/validate",
    response_model=CloudConnection,
    summary="Re-validate your connection with its stored credential (reconnect)",
)
async def validate_owned_connection(
    connection_id: str, user: CurrentUser, manager: Manager
) -> CloudConnection:
    return await manager.validate(owner_key_for(user), connection_id)


@router.patch(
    "/{connection_id}",
    response_model=CloudConnection,
    summary="Edit, reconnect or rotate the credential of your connection",
)
async def update_connection(
    connection_id: str,
    request: UpdateConnectionRequest,
    user: CurrentUser,
    manager: Manager,
    repo: Repo,
    settings: Settings = Depends(get_settings),
) -> CloudConnection:
    """The change is validated against the cloud provider BEFORE it is saved."""
    owner = await _authorized_manage_owner(user, connection_id, repo, settings)
    return await manager.update(owner, connection_id, request)


@router.delete(
    "/{connection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete your connection and its stored credential",
)
async def delete_connection(
    connection_id: str,
    user: CurrentUser,
    manager: Manager,
    repo: Repo,
    settings: Settings = Depends(get_settings),
) -> Response:
    owner = await _authorized_manage_owner(user, connection_id, repo, settings)
    await manager.delete(owner, connection_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{connection_id}/disconnect",
    response_model=CloudConnection,
    summary="Disconnect an owned or session-only connection without losing saved configuration",
)
async def disconnect_connection(
    connection_id: str,
    user: CurrentUser,
    manager: Manager,
    repo: Repo,
    settings: Settings = Depends(get_settings),
) -> CloudConnection:
    owner = await _authorized_manage_owner(user, connection_id, repo, settings)
    return await manager.disconnect(owner, connection_id)


@router.post(
    "/{connection_id}/renew",
    response_model=CloudConnection,
    summary="Renew credentials in-place using the same existing connection UUID (D2)",
)
async def renew_connection_credentials(
    connection_id: str,
    payload: dict[str, object],
    user: CurrentUser,
    manager: Manager,
    repo: Repo,
    settings: Settings = Depends(get_settings),
) -> CloudConnection:
    owner = await _authorized_manage_owner(user, connection_id, repo, settings)
    return await manager.renew_connection(owner, connection_id, payload)


@router.post(
    "/migrate-demo-ownership",
    summary="Explicitly migrate dev:local-development demo records to the signed-in admin user (D2)",
)
async def migrate_demo_records_ownership(
    user: CurrentUser,
) -> dict[str, object]:
    from cloud_recommender.core.auth import RESTRICTED_ROLES
    from cloud_recommender.core.config import get_settings, is_hosted_runtime
    from cloud_recommender.db.session import get_session_factory
    from cloud_recommender.services.billing.ownership_migration import migrate_demo_ownership

    # Phase 05.8-H.2 (D6): claiming the shared demo identity's records is a privilege escalation
    # in any multi-tenant deployment, so the route only exists for local development.
    if get_settings().app_env != "development" or is_hosted_runtime():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error_code": "ROUTE_DISABLED_OUTSIDE_DEVELOPMENT",
                "message": "Demo ownership migration is only available in local development.",
            },
        )
    if not any(r in RESTRICTED_ROLES for r in (user.roles or [])):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error_code": "ADMIN_REQUIRED",
                "message": "Admin role required for ownership migration.",
            },
        )
    target_owner = owner_key_for(user)
    async with get_session_factory()() as db:
        return await migrate_demo_ownership(
            db,
            target_owner_key=target_owner,
            target_tid=user.tid or "bizmetric",
            target_oid=user.sub,
        )


@router.get(
    "/aws/bootstrap-status",
    summary="Get AWS Cross-Account Role bootstrap readiness and generated External ID",
)
async def get_aws_bootstrap_status(
    user: CurrentUser,
    manager: Manager,
    connection_id: str | None = None,
    draft_key: str = "default",
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    """Return whether Cross-Account IAM Role mode is configured (never returns secrets)."""
    ext_info = await _resolve_authoritative_external_id(
        user=user,
        settings=settings,
        manager=manager,
        connection_id=connection_id,
        draft_key=draft_key,
        rotate=False,
    )
    has_bootstrap = bool(
        (settings.aws_bootstrap_access_key_id and settings.aws_bootstrap_secret_access_key)
        or settings.aws_platform_principal_arn
    )
    is_prod = (settings.app_env or "").strip().lower() in ("production", "prod")
    return {
        "role_mode_configured": has_bootstrap,
        "bootstrap_identity_type": (
            "iam_bootstrap_env"
            if (settings.aws_bootstrap_access_key_id and settings.aws_bootstrap_secret_access_key)
            else ("workload_identity" if settings.aws_platform_principal_arn else None)
        ),
        "platform_principal_arn": settings.aws_platform_principal_arn,
        "default_region": settings.aws_default_region,
        "generated_external_id": ext_info.external_id,
        "cli_profile_allowed": not is_prod,
    }


@router.post(
    "/aws/test",
    summary="Test AWS credentials via STS GetCallerIdentity without persisting or calling paid APIs",
)
async def test_aws_connection_c1(
    request: CreateConnectionRequest,
    user: CurrentUser,
) -> dict[str, object]:
    """Validate AWS credentials via STS GetCallerIdentity and return sanitized status."""
    from uuid import uuid4

    from cloud_recommender.services.aws.auth_service import AwsAuthenticationError
    from cloud_recommender.services.aws.connectivity_service import get_aws_connectivity_service

    _ = user
    cid = str(uuid4())
    sk = request.aws_secret_access_key.get_secret_value() if request.aws_secret_access_key else ""
    st = request.aws_session_token.get_secret_value() if request.aws_session_token else None
    svc = get_aws_connectivity_service()
    try:
        res = await svc.test_connection(
            account_id=request.scope_id or request.aws_account_id or None,
            default_region=request.aws_region or "eu-north-1",
            auth_method=request.aws_auth_method or "access_keys",
            profile_name=request.aws_profile,
            role_arn=request.aws_role_arn,
            external_id=request.aws_external_id,
            access_key_id=request.aws_access_key_id,
            secret_access_key=sk,
            session_token=st,
            connection_name=request.name,
            include_discovery=False,
        )
    except AwsAuthenticationError as exc:
        code = exc.error_code or "AWS_INVALID_CREDENTIALS"
        http_status = (
            status.HTTP_504_GATEWAY_TIMEOUT
            if code == "AWS_NETWORK_TIMEOUT"
            else status.HTTP_502_BAD_GATEWAY
            if code in ("AWS_TLS_ERROR", "SERVICE_UNAVAILABLE")
            else status.HTTP_401_UNAUTHORIZED
        )
        raise HTTPException(
            status_code=http_status,
            detail={
                "provider": "aws",
                "error_code": code,
                "message": str(exc),
                "retryable": code
                in ("AWS_NETWORK_TIMEOUT", "AWS_TLS_ERROR", "SERVICE_UNAVAILABLE"),
                "correlation_id": cid,
            },
        ) from exc

    if not res.success:
        sts_msg = (
            (res.services[0].message if res.services else None)
            or res.error_summary
            or "AWS STS validation failed."
        )
        lower = sts_msg.lower()
        if "does not match" in lower:
            err_code = "AWS_ACCOUNT_MISMATCH"
        elif "expired" in lower:
            err_code = "AWS_SESSION_EXPIRED"
        elif "signature" in lower:
            err_code = "AWS_SIGNATURE_INVALID"
        elif "session token" in lower:
            err_code = "AWS_SESSION_TOKEN_MISSING"
        elif "timeout" in lower:
            err_code = "AWS_NETWORK_TIMEOUT"
        elif "tls" in lower or "certificate" in lower:
            err_code = "AWS_TLS_ERROR"
        else:
            err_code = "AWS_INVALID_CREDENTIALS"
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "provider": "aws",
                "error_code": err_code,
                "message": sts_msg,
                "retryable": err_code in ("AWS_NETWORK_TIMEOUT", "AWS_TLS_ERROR"),
                "correlation_id": cid,
            },
        )
    return res.model_dump(mode="json")


async def _resolve_authoritative_external_id(
    *,
    user: AuthenticatedUser,
    settings: Settings,
    manager: ConnectionManager | None,
    connection_id: str | None = None,
    draft_key: str = "default",
    rotate: bool = False,
) -> ExternalIdResponse:
    """Single authoritative ExternalId resolver backed by persisted connection or stable HMAC draft."""
    from cloud_recommender.core.secret_vault import build_key_provider
    from cloud_recommender.services.aws.autonomous_auth import generate_unique_external_id

    owner = owner_key_for(user)
    if connection_id and manager is not None:
        stored = await manager._owned(owner, connection_id)
        if stored.external_id and not rotate:
            return ExternalIdResponse(
                external_id=stored.external_id,
                platform_principal_arn=settings.aws_platform_principal_arn,
                tenant_id=user.tid,
                generated_at=datetime.now(UTC),
            )

    try:
        ring = build_key_provider(settings).load()
        secret_bytes = ring.keys.get(ring.active_kid) or next(iter(ring.keys.values()))
    except Exception:
        secret_bytes = f"{settings.app_name}:{user.tid}".encode()

    gen = 2 if rotate else 1
    ext_id = generate_unique_external_id(
        owner,
        connection_id or draft_key or "default",
        hmac_secret=secret_bytes,
        generation=gen,
    )
    return ExternalIdResponse(
        external_id=ext_id,
        platform_principal_arn=settings.aws_platform_principal_arn,
        tenant_id=user.tid,
        generated_at=datetime.now(UTC),
    )


@router.post(
    "/aws/external-id",
    response_model=ExternalIdResponse,
    status_code=status.HTTP_200_OK,
    summary="Resolve or rotate the authoritative tenant-bound ExternalId for AWS Cross-Account AssumeRole",
)
async def generate_aws_external_id(
    user: CurrentUser,
    manager: Manager,
    connection_id: str | None = None,
    draft_key: str = "default",
    rotate: bool = False,
    settings: Settings = Depends(get_settings),
) -> ExternalIdResponse:
    return await _resolve_authoritative_external_id(
        user=user,
        settings=settings,
        manager=manager,
        connection_id=connection_id,
        draft_key=draft_key,
        rotate=rotate,
    )


@router.post(
    "/{connection_id}/rotate",
    response_model=ConnectionLifecycleActionResponse,
    status_code=status.HTTP_200_OK,
    summary="Atomically validate and rotate stored credentials for a connection",
)
async def rotate_connection_credentials(
    connection_id: str,
    body: RotateCredentialsRequest,
    user: CurrentUser,
    manager: Manager,
    repo: Repo,
    settings: Settings = Depends(get_settings),
) -> ConnectionLifecycleActionResponse:
    owner = await _authorized_manage_owner(user, connection_id, repo, settings)
    payload = {
        "auth_method": body.auth_method,
        "azure_tenant_id": body.azure_tenant_id,
        "azure_client_id": body.azure_client_id,
        "azure_client_secret": (
            body.azure_client_secret.get_secret_value() if body.azure_client_secret else None
        ),
        "azure_certificate_pem": (
            body.azure_certificate_pem.get_secret_value() if body.azure_certificate_pem else None
        ),
        "aws_access_key_id": body.aws_access_key_id,
        "aws_secret_access_key": (
            body.aws_secret_access_key.get_secret_value() if body.aws_secret_access_key else None
        ),
        "aws_session_token": (
            body.aws_session_token.get_secret_value() if body.aws_session_token else None
        ),
        "aws_role_arn": body.aws_role_arn,
        "aws_external_id": body.aws_external_id,
        "credential_expires_at": body.credential_expires_at,
    }
    res = await manager.rotate_credentials(owner, connection_id, payload)
    return ConnectionLifecycleActionResponse(**res)


@router.post(
    "/{connection_id}/disable",
    response_model=ConnectionLifecycleActionResponse,
    status_code=status.HTTP_200_OK,
    summary="Disable a connection and pause background ingestion",
)
async def disable_connection(
    connection_id: str,
    user: CurrentUser,
    manager: Manager,
) -> ConnectionLifecycleActionResponse:
    res = await manager.set_connection_enabled(owner_key_for(user), connection_id, enabled=False)
    return ConnectionLifecycleActionResponse(**res)


@router.post(
    "/{connection_id}/enable",
    response_model=ConnectionLifecycleActionResponse,
    status_code=status.HTTP_200_OK,
    summary="Re-enable a previously disabled connection",
)
async def enable_connection(
    connection_id: str,
    user: CurrentUser,
    manager: Manager,
) -> ConnectionLifecycleActionResponse:
    res = await manager.set_connection_enabled(owner_key_for(user), connection_id, enabled=True)
    return ConnectionLifecycleActionResponse(**res)


@router.post(
    "/{connection_id}/archive",
    response_model=ConnectionLifecycleActionResponse,
    status_code=status.HTTP_200_OK,
    summary="Archive a connection while preserving historical billing and audit lineage",
)
async def archive_connection(
    connection_id: str,
    user: CurrentUser,
    manager: Manager,
) -> ConnectionLifecycleActionResponse:
    res = await manager.archive_connection(owner_key_for(user), connection_id)
    return ConnectionLifecycleActionResponse(**res)
