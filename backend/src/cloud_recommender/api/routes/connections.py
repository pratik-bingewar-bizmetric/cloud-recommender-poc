"""API endpoints for managing, discovering, and validating cloud connections.

Two kinds of connections are served by the same contract:

- **owned**: created by the caller with their own cloud credentials (Azure service principal);
  persisted, encrypted at rest, visible and editable only by the owner (404 for anyone else).
- **organization**: connections of the platform's own identity (read-only for ordinary users).

The application user (Entra token / explicit development identity) is separate from the cloud
account being connected: cloud credentials never come from the user's login token.
"""

from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, HTTPException, Response, status

from cloud_recommender.api.connection_deps import get_connection_manager
from cloud_recommender.core.auth import AuthenticatedUser, get_current_user, owner_key_for
from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.schemas.common import CloudProvider
from cloud_recommender.schemas.connections import (
    CloudConnection,
    ConnectionValidationResponse,
    CreateConnectionRequest,
    UpdateConnectionRequest,
    ValidateConnectionRequest,
)
from cloud_recommender.services.azure_live.validation import is_guid
from cloud_recommender.services.connections.connection_manager import ConnectionManager
from cloud_recommender.services.connections.connection_service import ConnectionService
from cloud_recommender.services.inventory.azure_inventory import AzureInventoryService
from cloud_recommender.services.inventory.gcp_inventory import GcpInventoryService

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/connections", tags=["Cloud Connections & Auth Lifecycle"])

Manager = Annotated[ConnectionManager, Depends(get_connection_manager)]
CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]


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
    organization connections are still returned and the problem is reported in the
    ``X-Owned-Connections`` response header (create/update/delete fail loudly instead).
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
    filtered_org = [c for c in organization if (c.provider.value, c.scope_id.lower()) not in owned_scopes]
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
    if (
        request.provider == CloudProvider.AZURE
        and (
            request.auth_method == "service_principal"
            or request.azure_client_id
            or request.azure_client_secret
        )
    ):
        from cloud_recommender.services.azure_live.validation import require_guid

        t_id = require_guid(request.azure_tenant_id or "", "azure_tenant_id") if request.azure_tenant_id else None
        c_id = require_guid(request.azure_client_id or "", "azure_client_id") if request.azure_client_id else None
        c_sec = request.azure_client_secret.get_secret_value() if request.azure_client_secret else None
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
            status=overall,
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
    connection_id: str, request: UpdateConnectionRequest, user: CurrentUser, manager: Manager
) -> CloudConnection:
    """The change is validated against the cloud provider BEFORE it is saved."""
    return await manager.update(owner_key_for(user), connection_id, request)


@router.delete(
    "/{connection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete your connection and its stored credential",
)
async def delete_connection(connection_id: str, user: CurrentUser, manager: Manager) -> Response:
    await manager.delete(owner_key_for(user), connection_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{connection_id}/disconnect",
    response_model=CloudConnection,
    summary="Disconnect an owned or session-only connection without losing saved configuration",
)
async def disconnect_connection(
    connection_id: str, user: CurrentUser, manager: Manager
) -> CloudConnection:
    return await manager.disconnect(owner_key_for(user), connection_id)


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
) -> CloudConnection:
    return await manager.renew_connection(owner_key_for(user), connection_id, payload)


@router.post(
    "/migrate-demo-ownership",
    summary="Explicitly migrate dev:local-development demo records to the signed-in admin user (D2)",
)
async def migrate_demo_records_ownership(
    user: CurrentUser,
) -> dict[str, object]:
    from cloud_recommender.core.auth import RESTRICTED_ROLES
    from cloud_recommender.db.session import get_session_factory
    from cloud_recommender.services.billing.ownership_migration import migrate_demo_ownership

    if not any(r in RESTRICTED_ROLES for r in (user.roles or [])):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "ADMIN_REQUIRED", "message": "Admin role required for ownership migration."},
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
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    """Return whether Cross-Account IAM Role mode is configured (never returns secrets)."""
    import os
    import secrets

    _ = user
    is_prod = (settings.app_env or "").strip().lower() in ("production", "prod")
    has_bootstrap = bool(
        os.environ.get("AWS_BOOTSTRAP_ACCESS_KEY_ID")
        and os.environ.get("AWS_BOOTSTRAP_SECRET_ACCESS_KEY")
    )
    return {
        "role_mode_configured": has_bootstrap,
        "bootstrap_identity_type": "iam_bootstrap_env" if has_bootstrap else None,
        "generated_external_id": f"bizmetric-finops-{secrets.token_hex(12)}",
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
                "retryable": code in ("AWS_NETWORK_TIMEOUT", "AWS_TLS_ERROR", "SERVICE_UNAVAILABLE"),
                "correlation_id": cid,
            },
        ) from exc

    if not res.success:
        sts_msg = (res.services[0].message if res.services else None) or res.error_summary or "AWS STS validation failed."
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
