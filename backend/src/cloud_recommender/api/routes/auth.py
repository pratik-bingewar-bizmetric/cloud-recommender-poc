"""Authentication and application session management routes (Service Principal-Only access).

Supports password-less, interactive-less enterprise access: users authenticate via
validated Azure Service Principal credentials directly against Microsoft Entra ID and ARM.
"""

from __future__ import annotations

from typing import Annotated

import httpx
import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.api.connection_deps import (
    get_azure_http_transport,
    get_session_store,
)
from cloud_recommender.core.app_sessions import (
    AppSessionStore,
    get_app_session_store,
)
from cloud_recommender.core.app_user_auth import (
    authenticate_user,
    create_user_account,
    ensure_auth_tables,
    ensure_bootstrap_admin,
    revoke_session,
    serialize_app_user,
    validate_session_cookie,
)
from cloud_recommender.core.auth import (
    RESTRICTED_ROLES,
    AuthenticatedUser,
    enforce_route_policy,
)
from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.core.machine_identity import find_provisioned_machine_identity
from cloud_recommender.db.session import get_db_session
from cloud_recommender.schemas.auth import (
    LogoutResponse,
    ServicePrincipalConnectRequest,
    ServicePrincipalConnectResponse,
    SessionInfoResponse,
)
from cloud_recommender.schemas.azure_live import DataAccessState
from cloud_recommender.services.azure_live.credentials import (
    AzureCredentialError,
    acquire_service_principal_token,
)
from cloud_recommender.services.azure_live.data_service import AzureLiveDataService
from cloud_recommender.services.azure_live.session_store import (
    AzureSessionStore,
    SlidingWindowLimiter,
    connect_attempt_limiter,
)

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/auth", tags=["Authentication & Application Sessions"])

# This router is mounted WITHOUT the router-level policy because POST /connect, POST /login and
# GET /me must be reachable before a session exists (they are the login endpoints). Every other
# operation here depends on ``enforce_route_policy`` directly, so it gets the same client/scope,
# daemon and FinOpsAdmin checks as the protected routers (Phase 05.8-H.1).
PolicyUser = Annotated[AuthenticatedUser, Depends(enforce_route_policy)]


def get_auth_attempt_limiter(
    settings: Settings = Depends(get_settings),
) -> SlidingWindowLimiter:
    connect_attempt_limiter.configure(settings.azure_live_connect_attempts_per_minute)
    return connect_attempt_limiter


@router.post(
    "/connect",
    response_model=ServicePrincipalConnectResponse,
    status_code=status.HTTP_200_OK,
    summary="Authenticate via Azure Service Principal and obtain application session",
)
async def connect(
    payload: ServicePrincipalConnectRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    app_store: Annotated[AppSessionStore, Depends(get_app_session_store)],
    azure_store: Annotated[AzureSessionStore, Depends(get_session_store)],
    limiter: Annotated[SlidingWindowLimiter, Depends(get_auth_attempt_limiter)],
    transport: Annotated[httpx.AsyncBaseTransport | None, Depends(get_azure_http_transport)],
) -> ServicePrincipalConnectResponse:
    """Machine login for an explicitly provisioned service principal (Phase 05.8-H.2, D1).

    The service principal must be listed in ``SERVICE_PRINCIPAL_LOGIN_IDENTITIES_JSON`` (bound to
    one organization with scoped, non-admin roles). Unknown service principals are rejected with
    403 before any call to Entra ID / ARM. Valid cloud credentials alone never grant an
    application session, organization membership or role; the session's roles and tenant come
    only from the provisioning record.
    """
    # Rate limit by client_id + tenant_id
    rate_key = f"{payload.tenant_id}:{payload.client_id}"
    limiter.check(rate_key)

    identity = find_provisioned_machine_identity(
        settings, tenant_id=payload.tenant_id, client_id=payload.client_id
    )
    if identity is None:
        logger.warning("service_principal_login_rejected_not_provisioned")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error_code": "SERVICE_PRINCIPAL_NOT_PROVISIONED",
                "message": (
                    "This service principal is not provisioned for application sign-in. Cloud "
                    "credentials do not grant application access; ask an administrator to "
                    "provision the identity for your organization, or sign in as a user."
                ),
            },
        )

    # 1. Acquire ARM token directly from Microsoft Entra ID
    try:
        azure_token = await acquire_service_principal_token(
            authority_url=settings.azure_authority_url,
            tenant_id=payload.tenant_id,
            client_id=payload.client_id,
            client_secret=payload.client_secret.get_secret_value(),
            timeout=float(settings.azure_live_request_timeout_seconds),
            transport=transport,
        )
    except AzureCredentialError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY
            if exc.upstream
            else status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "ENTRA_UNAVAILABLE" if exc.upstream else "INVALID_AZURE_CREDENTIALS",
                "category": exc.category,
                "message": exc.message,
                "aadsts": exc.aadsts,
            },
        ) from None

    # Derive temporary owner key for subscription verification
    temp_owner = f"{payload.tenant_id}:{payload.client_id}"
    azure_session = azure_store.create(
        owner_key=temp_owner,
        tenant_id=payload.tenant_id,
        client_id=payload.client_id,
        token=azure_token,
    )

    data_service = AzureLiveDataService(azure_session, settings, transport)

    # 2. Verify subscription access via ARM
    sub_domain = await data_service.verify_subscription(payload.subscription_id)
    if sub_domain.state == DataAccessState.PERMISSION_DENIED:
        azure_store.discard(azure_session.connection_id)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error_code": "SUBSCRIPTION_ACCESS_DENIED",
                "message": (
                    f"Service Principal does not have Reader access to subscription "
                    f"'{payload.subscription_id}'. Please assign the Reader role."
                ),
            },
        )

    if sub_domain.state not in (DataAccessState.ACCESSIBLE, DataAccessState.EMPTY):
        azure_store.discard(azure_session.connection_id)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "SUBSCRIPTION_UNAVAILABLE",
                "message": sub_domain.message
                or "Unable to access the specified Azure subscription.",
            },
        )

    # Extract subscription display name and state
    subscription_name = payload.subscription_id
    sub_state = "Enabled"
    if sub_domain.items and len(sub_domain.items) > 0:
        first_item = sub_domain.items[0]
        if isinstance(first_item, dict):
            subscription_name = first_item.get("display_name") or payload.subscription_id
            sub_state = first_item.get("state") or "Enabled"

    if sub_state.lower() == "disabled":
        azure_store.discard(azure_session.connection_id)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "SUBSCRIPTION_DISABLED",
                "message": f"Azure subscription '{payload.subscription_id}' is disabled.",
            },
        )

    # 3. Probe permissions (Cost Management and Monitoring)
    has_cost_permission = True
    try:
        cost_domain = await data_service.cost(payload.subscription_id, "month_to_date")
        if cost_domain.state == DataAccessState.PERMISSION_DENIED:
            has_cost_permission = False
    except Exception:
        has_cost_permission = False

    permissions = {
        "reader": True,
        "cost_management_reader": has_cost_permission,
        "monitoring_reader": True,
    }

    # 4. Generate application session
    raw_session_token, app_session = app_store.create_session(
        account_name=payload.account_name,
        tenant_id=payload.tenant_id,
        subscription_id=payload.subscription_id,
        subscription_name=subscription_name,
        client_id=payload.client_id,
        connection_id=azure_session.connection_id,
        roles=list(identity.roles),
        permissions=permissions,
        organization=identity.organization,
    )

    # Re-bind the azure session store entry to the session's owner key: organization:account_id
    # (the application tenant is the provisioned organization, not the cloud credential tenant).
    official_owner = f"{identity.organization}:{app_session.account_id}"
    azure_store.discard(azure_session.connection_id)
    azure_store.create(
        owner_key=official_owner,
        tenant_id=payload.tenant_id,
        client_id=payload.client_id,
        token=azure_token,
        connection_id=azure_session.connection_id,
    )

    logger.info(
        "app_session_created",
        session_id=app_session.session_id,
        account_id=app_session.account_id,
        tenant_id=app_session.tenant_id,
        subscription_id=app_session.subscription_id,
    )

    return ServicePrincipalConnectResponse(
        session_token=raw_session_token,
        session_id=app_session.session_id,
        account_id=app_session.account_id,
        account_name=app_session.account_name,
        connection_id=app_session.connection_id,
        tenant_id=app_session.tenant_id,
        subscription_id=app_session.subscription_id,
        subscription_name=app_session.subscription_name,
        roles=app_session.roles,
        organization=app_session.organization,
        permissions=app_session.permissions,
        created_at=app_session.created_at,
        expires_at=app_session.expires_at,
    )


@router.get(
    "/session",
    response_model=SessionInfoResponse,
    summary="Get details of the currently active application session",
)
async def get_session(
    user: PolicyUser,
    app_store: Annotated[AppSessionStore, Depends(get_app_session_store)],
) -> SessionInfoResponse:
    """Retrieve metadata and permissions for the authenticated session."""
    session_id = user.session_id or str(user.raw_claims.get("session_id") or "")
    session = app_store.get_session_by_id(session_id) if session_id else None

    if session:
        return SessionInfoResponse(
            session_id=session.session_id,
            account_id=session.account_id,
            account_name=session.account_name,
            connection_id=session.connection_id,
            tenant_id=session.tenant_id,
            subscription_id=session.subscription_id,
            subscription_name=session.subscription_name,
            roles=session.roles,
            permissions=session.permissions,
            created_at=session.created_at,
            expires_at=session.expires_at,
            last_used_at=session.last_used_at,
        )

    # Fallback for tokens minted outside app_session_store (e.g. test Entra JWTs)
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    claims = user.raw_claims
    return SessionInfoResponse(
        session_id=session_id or f"sess-jwt-{user.sub[:8]}",
        account_id=str(claims.get("account_id") or user.sub),
        account_name=str(claims.get("account_name") or user.name or "Azure Enterprise Account"),
        connection_id=str(claims.get("connection_id") or f"conn-{user.sub[:8]}"),
        tenant_id=str(
            claims.get("tenant_id") or user.tid or "00000000-0000-0000-0000-000000000000"
        ),
        subscription_id=str(
            claims.get("subscription_id") or "00000000-0000-0000-0000-000000000000"
        ),
        subscription_name=str(claims.get("subscription_name") or "Enterprise Subscription"),
        roles=list(user.roles),  # never implied: no roles means viewer
        permissions=claims.get("permissions")
        or {
            "reader": True,
            "cost_management_reader": True,
            "monitoring_reader": True,
        },
        created_at=now - timedelta(minutes=5),
        expires_at=now + timedelta(hours=8),
        last_used_at=now,
    )


@router.post(
    "/logout",
    response_model=LogoutResponse,
    summary="Revoke active application session",
)
async def logout(
    request: Request,
    response: Response,
    user: PolicyUser,
    settings: Annotated[Settings, Depends(get_settings)],
    app_store: Annotated[AppSessionStore, Depends(get_app_session_store)],
    azure_store: Annotated[AzureSessionStore, Depends(get_session_store)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> LogoutResponse:
    """Revoke the calling user's active application session and clear session cookies."""
    cookie_tok = request.cookies.get(settings.session_cookie_name)
    if cookie_tok:
        await revoke_session(db, cookie_tok)
    if user.session_id:
        app_store.revoke_session(user.session_id)

    connection_id = str(user.raw_claims.get("connection_id") or "")
    if connection_id:
        azure_store.discard(connection_id)

    is_https = (
        settings.app_env == "production"
        or request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto", "").lower() == "https"
    )
    response.delete_cookie(
        settings.session_cookie_name, path="/", samesite=settings.cookie_samesite, secure=is_https
    )
    response.delete_cookie(
        settings.csrf_cookie_name, path="/", samesite=settings.cookie_samesite, secure=is_https
    )
    logger.info("app_session_revoked", session_id=user.session_id, user_sub=user.sub)
    return LogoutResponse(status="logged_out", message="Application session revoked successfully.")


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=200)
    password: str = Field(..., min_length=1, max_length=256)
    remember_me: bool = False


class CreateUserRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=120)
    email: str | None = None
    display_name: str = "FinOps User"
    password: str = Field(..., min_length=8, max_length=256)
    roles: list[str] = Field(default_factory=lambda: ["FinOpsViewer"])


@router.post("/login", status_code=status.HTTP_200_OK)
async def app_login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
    limiter: Annotated[SlidingWindowLimiter, Depends(get_auth_attempt_limiter)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, object]:
    """Authenticate username/email + password (Argon2id) and set HTTP-only session + CSRF cookies."""
    client_ip = request.client.host if request.client else "unknown"
    limiter.check(f"login:{client_ip}:{payload.username.strip().lower()}")

    result = await authenticate_user(
        db,
        username_or_email=payload.username,
        password=payload.password,
        remember_me=payload.remember_me,
        settings=settings,
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "error_code": "INVALID_CREDENTIALS",
                "message": "Invalid username/email or password.",
            },
        )

    raw_token, csrf_token, user, expires_at = result
    is_https = (
        settings.app_env == "production"
        or request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto", "").lower() == "https"
    )
    max_age = int(
        settings.remember_me_days * 86400
        if payload.remember_me
        else settings.session_ttl_hours * 3600
    )
    samesite = settings.cookie_samesite
    if samesite == "none" and not is_https:
        samesite = "lax"
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        httponly=True,
        secure=is_https,
        samesite=samesite,
        max_age=max_age,
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        httponly=False,
        secure=is_https,
        samesite=samesite,
        max_age=max_age,
        path="/",
    )
    return {
        "authenticated": True,
        "csrf_token": csrf_token,
        "expires_at": expires_at.isoformat(),
        "user": {
            "id": str(user.id),
            "username": user.username,
            "email": user.email,
            "display_name": user.display_name,
            "organization": user.organization,
            "roles": list(user.roles or []),
        },
    }


@router.get("/me", status_code=status.HTTP_200_OK)
async def app_me(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, object]:
    """Return current authenticated user from PostgreSQL session cookie (or dev mode when app_auth_enabled=false)."""
    cookie_tok = request.cookies.get(settings.session_cookie_name)
    if cookie_tok:
        found = await validate_session_cookie(db, cookie_tok)
        if found:
            app_user, app_sess = found
            return {
                "authenticated": True,
                "app_auth_enabled": settings.app_auth_enabled,
                "csrf_token": app_sess.csrf_token,
                "user": serialize_app_user(app_user, app_sess),
            }

    if (
        not settings.app_auth_enabled
        and not settings.entra_auth_enabled
        and settings.dev_auth_enabled
        and settings.app_env in ("development", "testing")
    ):
        return {
            "authenticated": True,
            "app_auth_enabled": False,
            "user": {
                "username": "local-dev-user",
                "display_name": "Local FinOps Developer",
                "organization": "dev",
                "roles": list(settings.dev_auth_roles),
                "owner_key": "dev:local-development",
            },
        }

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"error_code": "AUTHENTICATION_REQUIRED", "message": "Not signed in."},
    )


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def provision_user(
    payload: CreateUserRequest,
    admin: PolicyUser,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, object]:
    """Admin-controlled user provisioning (no public self-registration).

    The new account is bound to the administrator's own organization (tenant), derived from the
    validated identity; it can never be created in another organization.
    """
    if not any(r in RESTRICTED_ROLES for r in (admin.roles or [])):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "ADMIN_REQUIRED", "message": "Admin role required."},
        )
    organization = admin.tid or ("bizmetric" if admin.is_development_identity else None)
    if not organization:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "TENANT_CONTEXT_REQUIRED", "message": "Missing tenant context."},
        )
    await ensure_auth_tables(db)
    user = await create_user_account(
        db,
        username=payload.username,
        email=payload.email,
        display_name=payload.display_name,
        password=payload.password,
        organization=organization,
        roles=payload.roles,
    )
    return {
        "id": str(user.id),
        "username": user.username,
        "email": user.email,
        "display_name": user.display_name,
        "roles": list(user.roles or []),
    }


@router.post("/bootstrap", status_code=status.HTTP_200_OK)
async def bootstrap_admin_check(
    admin: PolicyUser,
    settings: Annotated[Settings, Depends(get_settings)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, object]:
    """Ensure bootstrap admin exists when APP_BOOTSTRAP_PASSWORD is configured."""
    if not any(r in RESTRICTED_ROLES for r in (admin.roles or [])):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "ADMIN_REQUIRED", "message": "Admin role required."},
        )
    user = await ensure_bootstrap_admin(db, settings)
    return {"provisioned": user is not None, "username": user.username if user else None}
