"""Microsoft Entra ID cryptographic JWT authentication and role-based authorization."""

from collections.abc import Callable
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

import jwt
import structlog
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from cloud_recommender.core.config import Settings, get_settings, is_hosted_runtime

logger = structlog.get_logger(__name__)

security = HTTPBearer(auto_error=False)

# --------------------------------------------------------------------------------------
# Authorization model (simplified: authenticated user + restricted operations)
#
# Layers (all applied to every protected route through ``enforce_route_policy``):
#   1. Authentication  - valid Entra JWT (401 otherwise).
#   2. Client approval - ``azp``/``appid`` must be in ENTRA_ALLOWED_CLIENT_IDS when configured
#                        (mandatory in production)                              -> 403.
#   3. API access      - delegated (user) tokens need a required scope (``scp``, default
#                        ``access_as_user``); application-only (daemon) tokens need the separate
#                        application permission ``FinOpsDaemon`` and nothing else   -> 403.
#   4. Operation class - see below                                              -> 403.
#
# Operation classes
#   P  public        : health/catalog/root, the login endpoints (POST /auth/connect,
#                      POST /auth/login, GET /auth/me session probe) and the Microsoft OAuth
#                      callback (authenticated by single-use state + PKCE + nonce + a
#                      browser-binding cookie), excluded from the protected routers.
#                      The reviewed per-route classification lives in
#                      tests/route_authorization_classification.py; a test fails for any
#                      registered route that is not classified there (deny-by-default review).
#   U  user          : any authenticated *user* (delegated token): every GET, plus the explicit
#                      non-GET list ``USER_NON_GET_ENDPOINTS``.
#   R  restricted    : needs the single role ``FinOpsAdmin`` on a *user* token. Default for any
#                      non-GET endpoint that is not explicitly classified (secure by default).
#   D  daemon        : application tokens may call ONLY ``DAEMON_ALLOWED_ENDPOINTS`` (read-only
#                      organization status endpoints). Daemon tokens never receive user or
#                      restricted permissions, and restricted/human-approval operations are
#                      unreachable for them.
# Personal-connection (owner) operations are introduced with the persistent connection layer
# (Stage B); until then the connection create/validate/configuration operations stay restricted.
# A valid signature + audience alone never grants access.
# --------------------------------------------------------------------------------------
ROLE_FINOPS_ADMIN = "FinOpsAdmin"
# Phase 05.8-H.2: may start provider ingestion (paid SQL stays behind the separate approval gate).
# An authenticated organization member without any FinOps role is an implicit viewer.
ROLE_FINOPS_ANALYST = "FinOpsAnalyst"
ROLE_FINOPS_DAEMON = "FinOpsDaemon"
RESTRICTED_ROLES: tuple[str, ...] = (ROLE_FINOPS_ADMIN,)
PROVIDER_REFRESH_ROLES: tuple[str, ...] = (ROLE_FINOPS_ANALYST, ROLE_FINOPS_ADMIN)


def has_any_role(user: "AuthenticatedUser", roles: tuple[str, ...]) -> bool:
    return bool(set(getattr(user, "roles", None) or []) & set(roles))


SAFE_METHODS: frozenset[str] = frozenset({"GET", "HEAD", "OPTIONS"})

_ROUTES = "cloud_recommender.api.routes"

# Class U: non-GET endpoints open to any authenticated user. Each one persists nothing that
# affects other users beyond attributed audit records / advisory status, executes no SQL or
# warehouse compute, and mutates no cloud resource. Keyed by "<module>.<function>".
USER_NON_GET_ENDPOINTS: frozenset[str] = frozenset(
    {
        # read-only computations
        f"{_ROUTES}.analysis.analyze_requirements",
        f"{_ROUTES}.architecture.generate_architecture",
        f"{_ROUTES}.finops.simulate_scenario",
        f"{_ROUTES}.inventory.analyze_azure_subscription",
        f"{_ROUTES}.inventory.analyze_gcp_project",
        f"{_ROUTES}.inventory.analyze_aws_account",
        f"{_ROUTES}.inventory.compare_multi_cloud",
        f"{_ROUTES}.monitoring.get_monitoring_overview",
        f"{_ROUTES}.monitoring.get_resource_monitoring_detail",
        f"{_ROUTES}.monitoring.search_monitoring_logs",
        f"{_ROUTES}.monitoring.get_token_economics",
        f"{_ROUTES}.pricing.simulate_costs",
        # organization (Databricks) connectivity checks: REST only, no SQL, no compute
        f"{_ROUTES}.databricks.test_databricks_connection",
        f"{_ROUTES}.databricks.refresh_workspace_discovery",
        f"{_ROUTES}.finops.validate_ingestion",
        f"{_ROUTES}.finops.preview_ingestion",
        # advisory records with actor attribution (zero-execution: nothing is applied)
        f"{_ROUTES}.finops.record_decision_action",
        f"{_ROUTES}.finops.update_finops_anomaly_status",
        # shared price cache refresh, throttled by a cooldown (see core/refresh_guard.py)
        f"{_ROUTES}.pricing.refresh_prices",
        # live Azure connection (user-supplied service principal); ownership is enforced by the
        # owner-bound session store (404 for another user's connection)
        f"{_ROUTES}.azure_live.connect_azure",
        f"{_ROUTES}.azure_live.validate_azure_connection",
        f"{_ROUTES}.azure_live.disconnect_azure",
        # application session management (the public login endpoints POST /auth/connect and
        # POST /auth/login are deliberately outside the protected routers: they issue sessions)
        f"{_ROUTES}.auth.logout",
        # Phase 05.8-H.1: per-user presence leases. Tenant and user are derived from the token;
        # the client only supplies its tab id. Every signed-in user (not only FinOpsAdmin) must be
        # able to keep and end their own presence, otherwise automatic refresh silently stops.
        f"{_ROUTES}.refresh.presence_heartbeat",
        f"{_ROUTES}.refresh.presence_logout",
        # Phase 05.8-H.2 (D3): any member may reload persisted data (refresh_kind=persisted_data,
        # no provider work); provider_ingestion is role-checked inside the handler
        # (FinOpsAnalyst/FinOpsAdmin, else 403 INSUFFICIENT_ROLE_FOR_PROVIDER_REFRESH).
        f"{_ROUTES}.refresh.trigger_scoped_refresh",
        # owner-bound persistent connections (ownership enforced by the repository: 404 otherwise)
        f"{_ROUTES}.connections.create_connection",
        f"{_ROUTES}.connections.validate_connection",
        f"{_ROUTES}.connections.validate_owned_connection",
        f"{_ROUTES}.connections.update_connection",
        f"{_ROUTES}.connections.delete_connection",
        # Phase 05.8-H.2 (D5): connection lifecycle management. The static gate admits any
        # authenticated user; each handler then enforces resolve_authorized_connection(MANAGE),
        # which allows the owner of a personal connection or an organization FinOpsAdmin, and keeps
        # organization-shared / deployment / ambiguous connections FinOpsAdmin-only.
        f"{_ROUTES}.connections.disconnect_connection",
        f"{_ROUTES}.connections.renew_connection_credentials",
        f"{_ROUTES}.connections.rotate_connection_credentials",
        # Phase 05.8-H.2 (D4): per-user, owner-scoped notification management. Tenant and owner come
        # from the validated token; synthetic test delivery is rate limited.
        f"{_ROUTES}.notifications.subscribe_push_device",
        f"{_ROUTES}.notifications.delete_push_subscription",
        f"{_ROUTES}.notifications.send_or_schedule_push_test",
        f"{_ROUTES}.notifications.cancel_scheduled_push_test",
        f"{_ROUTES}.notifications.update_notification_preferences",
        f"{_ROUTES}.notifications.mark_notification_read",
        f"{_ROUTES}.notifications.mark_all_notifications_read",
        # GCP Service Account connections and validation
        f"{_ROUTES}.gcp.test_gcp_connection",
        f"{_ROUTES}.gcp.create_gcp_connection",
        f"{_ROUTES}.gcp.delete_gcp_connection",
        # AWS connections and validation
        f"{_ROUTES}.aws.test_aws_connection",
        f"{_ROUTES}.aws.create_aws_connection",
        f"{_ROUTES}.aws.delete_aws_connection",
        # Phase D9 — Unified Workload Optimization & Access Request Management
        f"{_ROUTES}.workload_optimization.check_workload_access",
        f"{_ROUTES}.access_requests.create_access_request",
        f"{_ROUTES}.access_requests.one_click_access_request",
        f"{_ROUTES}.access_requests.one_click_batch_access_request",
        f"{_ROUTES}.access_requests.retry_email_access_request",
        f"{_ROUTES}.access_requests.approve_access_request",
        f"{_ROUTES}.access_requests.reject_access_request",
        f"{_ROUTES}.access_requests.request_more_information",
        f"{_ROUTES}.access_requests.remind_access_request",
        f"{_ROUTES}.access_requests.cancel_access_request",
        f"{_ROUTES}.access_requests.revalidate_access_request",
        # Phase D9.3 — Optional Microsoft SSO for Delegated Graph Mail
        f"{_ROUTES}.microsoft_auth.initiate_microsoft_login",
        f"{_ROUTES}.microsoft_auth.disconnect_microsoft_account",
    }
)

# Class D: the only endpoints an application-only (daemon) token may call. Read-only
# organization status endpoints; no user data, no mutation, no restricted operation.
DAEMON_ALLOWED_ENDPOINTS: frozenset[str] = frozenset(
    {
        f"{_ROUTES}.databricks.list_databricks_connections",
        f"{_ROUTES}.databricks.get_workspace_health",
        f"{_ROUTES}.finops.get_ingestion_status",
        f"{_ROUTES}.finops.get_ingestion_runs",
    }
)


class AuthenticatedUser(BaseModel):
    """Normalized identity representation of an authenticated Entra ID caller."""

    sub: str = Field(description="Subject identifier (unique user or service principal ID)")
    oid: str | None = Field(default=None, description="Microsoft Entra object ID")
    tid: str | None = Field(default=None, description="Microsoft Entra tenant ID")
    name: str | None = Field(default=None, description="Display name of the user or caller")
    preferred_username: str | None = Field(default=None, description="User principal name or email")
    roles: list[str] = Field(
        default_factory=list, description="Application roles assigned in Entra ID"
    )
    scopes: list[str] = Field(
        default_factory=list, description="Delegated permission scopes granted"
    )
    raw_claims: dict[str, Any] = Field(
        default_factory=dict, description="Complete verified JWT claims payload"
    )
    is_authenticated: bool = Field(
        default=True, description="Whether the token was cryptographically verified"
    )
    client_id: str | None = Field(
        default=None, description="Calling application (azp for v2 tokens, appid for v1 tokens)"
    )
    is_development_identity: bool = Field(
        default=False, description="True only for the explicit local-development identity"
    )
    is_session_token: bool = Field(
        default=False, description="True for application session bearer tokens"
    )
    session_id: str | None = Field(
        default=None, description="Active session ID if authenticated via app session"
    )
    is_application_token: bool = Field(
        default=False,
        description="True for application-only (daemon) tokens, i.e. tokens without a `scp` claim",
    )


class EntraTokenValidator:
    """Cryptographic validator for Microsoft Entra ID issued RS256 JWTs."""

    def __init__(
        self,
        settings: Settings | None = None,
        jwks_client: Any = None,
        test_keys: dict[str, Any] | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.tenant_id = (self.settings.entra_tenant_id or "").strip()
        self.audience = (self.settings.entra_audience or "").strip() or None
        self.test_keys = test_keys or {}

        # Valid Microsoft Entra ID token issuers (v1 and v2 formats)
        self.valid_issuers: list[str] = []
        if self.tenant_id:
            self.valid_issuers = [
                f"https://login.microsoftonline.com/{self.tenant_id}/v2.0",
                f"https://sts.windows.net/{self.tenant_id}/",
            ]

        # Initialize PyJWKClient for live key retrieval if not in test/override mode
        self.jwks_client = jwks_client
        if not self.jwks_client and not self.test_keys and self.tenant_id:
            jwks_url = f"https://login.microsoftonline.com/{self.tenant_id}/discovery/v2.0/keys"
            try:
                self.jwks_client = jwt.PyJWKClient(
                    jwks_url,
                    cache_keys=True,
                    max_cached_keys=16,
                )
            except Exception as exc:
                logger.warning("entra_jwks_client_init_failed", error=str(exc))

    def _get_signing_key(self, token: str) -> Any:
        """Resolve public key from unverified JWT header using JWKS or test keys."""
        try:
            unverified_header = jwt.get_unverified_header(token)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error_code": "MALFORMED_TOKEN",
                    "message": f"Unable to parse JWT header: {exc}",
                },
            ) from exc

        kid = unverified_header.get("kid")
        alg = unverified_header.get("alg")

        if alg != "RS256":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error_code": "UNSUPPORTED_ALGORITHM",
                    "message": f"Unsupported token algorithm '{alg}'. RS256 is required.",
                },
            )

        # Check injected test keys first (for isolated offline tests)
        if kid and kid in self.test_keys:
            return self.test_keys[kid]
        if "default" in self.test_keys:
            return self.test_keys["default"]

        # Retrieve live key from Microsoft JWKS
        if self.jwks_client:
            try:
                signing_key = self.jwks_client.get_signing_key_from_jwt(token)
                return signing_key.key
            except Exception as exc:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail={
                        "error_code": "KEY_NOT_FOUND",
                        "message": f"Public key for token kid '{kid}' not found in JWKS: {exc}",
                    },
                ) from exc

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "error_code": "JWKS_UNAVAILABLE",
                "message": "Signing keys could not be resolved from Entra ID JWKS endpoint.",
            },
        )

    def validate_token(self, token: str) -> AuthenticatedUser:
        """Cryptographically verify token signature, expiry, not-before, audience, issuer, tenant.

        Fails closed: a missing tenant or audience configuration rejects every token (401).
        """
        if not self.tenant_id or not self.audience or not self.valid_issuers:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error_code": "AUTH_NOT_CONFIGURED",
                    "message": (
                        "Bearer tokens cannot be validated because ENTRA_TENANT_ID and "
                        "ENTRA_AUDIENCE are not configured."
                    ),
                },
            )

        public_key = self._get_signing_key(token)

        try:
            payload: dict[str, Any] = jwt.decode(
                token,
                key=public_key,
                algorithms=["RS256"],
                audience=self.audience,
                issuer=self.valid_issuers,
                options={
                    "verify_signature": True,
                    "verify_exp": True,
                    "verify_nbf": True,
                    "verify_iat": True,
                    "verify_aud": True,
                    "verify_iss": True,
                    "require": ["exp", "nbf", "iss", "aud"],
                },
            )
        except jwt.ExpiredSignatureError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error_code": "TOKEN_EXPIRED",
                    "message": "The Entra ID authentication token has expired.",
                },
            ) from exc
        except jwt.InvalidAudienceError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error_code": "INVALID_AUDIENCE",
                    "message": (
                        f"Token audience does not match configured backend audience: {exc}"
                    ),
                },
            ) from exc
        except jwt.MissingRequiredClaimError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error_code": "MALFORMED_TOKEN",
                    "message": f"Token is missing a required claim: {exc.claim}.",
                },
            ) from exc
        except jwt.InvalidIssuerError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error_code": "INVALID_ISSUER",
                    "message": f"Token issuer does not match Microsoft Entra tenant: {exc}",
                },
            ) from exc
        except jwt.InvalidSignatureError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error_code": "INVALID_SIGNATURE",
                    "message": "Cryptographic signature verification failed for Entra ID token.",
                },
            ) from exc
        except jwt.PyJWTError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error_code": "MALFORMED_TOKEN",
                    "message": f"Token decoding failed: {exc}",
                },
            ) from exc

        # Explicit tenant ID check for multi-tenant token isolation
        token_tid = payload.get("tid")
        if not token_tid or str(token_tid).lower() != self.tenant_id.lower():
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error_code": "INVALID_TENANT",
                    "message": (
                        "Token tenant does not match the configured Microsoft Entra tenant."
                    ),
                },
            )

        # Parse roles and scopes
        raw_roles = payload.get("roles", [])
        roles = [raw_roles] if isinstance(raw_roles, str) else list(raw_roles)

        raw_scp = payload.get("scp", "")
        scopes = raw_scp.split(" ") if isinstance(raw_scp, str) and raw_scp else []

        return AuthenticatedUser(
            sub=str(payload.get("sub", payload.get("oid", "unknown-user"))),
            oid=payload.get("oid"),
            tid=payload.get("tid"),
            name=payload.get("name"),
            preferred_username=payload.get("preferred_username") or payload.get("upn"),
            roles=roles,
            scopes=scopes,
            raw_claims=payload,
            is_authenticated=True,
            client_id=str(payload.get("azp") or payload.get("appid") or "") or None,
            is_application_token=not scopes,
        )


@lru_cache
def get_token_validator() -> EntraTokenValidator:
    """Return cached EntraTokenValidator instance."""
    settings = get_settings()
    return EntraTokenValidator(settings=settings)


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    settings: Settings = Depends(get_settings),
    validator: EntraTokenValidator = Depends(get_token_validator),
) -> AuthenticatedUser:
    """Resolve the caller identity and bind its tenant for database row-level security.

    The bound tenant is applied by the session layer at the start of every transaction of this
    request (and tasks it spawns), so tenant-owned tables fail closed for anything else.
    """
    user = await _resolve_current_user(request, credentials, settings, validator)
    from cloud_recommender.db.session import bind_rls_tenant

    bind_rls_tenant(rls_tenant_for(user))
    return user


def rls_tenant_for(user: AuthenticatedUser) -> str | None:
    """Tenant used for RLS: the token tenant, else the owner-key tenant prefix (never client input)."""
    if user.tid:
        return user.tid
    owner = owner_key_for(user)
    prefix = owner.split(":", 1)[0] if ":" in owner else ""
    return prefix if prefix and prefix != "no-tenant" else None


async def _resolve_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
    settings: Settings,
    validator: EntraTokenValidator,
) -> AuthenticatedUser:
    """Resolve the caller identity from Bearer token or HTTP-only PostgreSQL session cookie."""
    token = credentials.credentials if credentials and credentials.credentials else None
    if token:
        if token.startswith("finops_sess_"):
            from cloud_recommender.core.app_sessions import get_app_session_store

            session_store = get_app_session_store()
            session = session_store.get_session_by_token(token)
            if not session:
                token_hash = session_store.hash_token(token)
                cached = session_store.get_session_by_hash(token_hash)
                if cached:
                    if cached.revoked_at is not None:
                        raise HTTPException(
                            status_code=status.HTTP_401_UNAUTHORIZED,
                            detail={
                                "error_code": "SESSION_REVOKED",
                                "message": "The application session has been revoked. Please reconnect.",
                            },
                            headers={"WWW-Authenticate": "Bearer"},
                        )
                    if datetime.now(UTC) >= cached.expires_at:
                        raise HTTPException(
                            status_code=status.HTTP_401_UNAUTHORIZED,
                            detail={
                                "error_code": "SESSION_EXPIRED",
                                "message": "The application session has expired. Please reconnect.",
                            },
                            headers={"WWW-Authenticate": "Bearer"},
                        )
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail={
                        "error_code": "INVALID_SESSION_TOKEN",
                        "message": "The application session token is invalid or does not exist.",
                    },
                    headers={"WWW-Authenticate": "Bearer"},
                )
            if not session.organization:
                # D1: the application tenant comes only from an explicit provisioning record,
                # never from the cloud credential's tenant (no silent fallback).
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail={
                        "error_code": "SESSION_NOT_PROVISIONED",
                        "message": "The session is not bound to a provisioned organization.",
                    },
                    headers={"WWW-Authenticate": "Bearer"},
                )

            return AuthenticatedUser(
                sub=session.account_id,
                oid=session.account_id,
                tid=session.organization,
                name=session.account_name,
                preferred_username=f"{session.client_id}@{session.tenant_id}",
                roles=list(session.roles),
                scopes=["access_as_user"],
                raw_claims={
                    "session_id": session.session_id,
                    "account_id": session.account_id,
                    "account_name": session.account_name,
                    "subscription_id": session.subscription_id,
                    "subscription_name": session.subscription_name,
                    "connection_id": session.connection_id,
                    "tenant_id": session.tenant_id,
                    "organization": session.organization,
                    "client_id": session.client_id,
                    "permissions": session.permissions,
                },
                is_authenticated=True,
                client_id=session.client_id,
                is_session_token=True,
                session_id=session.session_id,
            )

        return validator.validate_token(token)

    # Check HTTP-only PostgreSQL session cookie (Phase D1)
    session_cookie = request.cookies.get(settings.session_cookie_name)
    if session_cookie:
        from cloud_recommender.core.app_user_auth import validate_session_cookie
        from cloud_recommender.db.session import get_session_factory

        async with get_session_factory()() as db:
            found = await validate_session_cookie(db, session_cookie)
        if not found:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error_code": "INVALID_SESSION_COOKIE",
                    "message": "Your session has expired or is invalid. Please sign in again.",
                },
            )
        app_user, app_sess = found
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            csrf_hdr = (request.headers.get("X-CSRF-Token") or "").strip()
            if not csrf_hdr or csrf_hdr != app_sess.csrf_token:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "error_code": "CSRF_TOKEN_INVALID",
                        "message": "Missing or invalid CSRF token.",
                    },
                )
        return AuthenticatedUser(
            sub=app_user.username,
            oid=str(app_user.id),
            tid=app_user.organization,
            name=app_user.display_name,
            preferred_username=app_user.email or app_user.username,
            roles=list(app_user.roles or []),
            scopes=["access_as_user"],
            raw_claims={"owner_key": app_sess.owner_key, "username": app_user.username},
            is_authenticated=True,
            is_session_token=True,
            session_id=str(app_sess.id),
        )

    if settings.app_auth_enabled or settings.entra_auth_enabled or settings.app_env == "production":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "error_code": "AUTHENTICATION_REQUIRED",
                "message": "Sign in required to access this endpoint.",
            },
            headers={"WWW-Authenticate": "Bearer"},
        )

    if (
        settings.dev_auth_enabled
        and settings.app_env in ("development", "testing")
        and not is_hosted_runtime()
    ):
        logger.warning("development_authentication_identity_used")
        return AuthenticatedUser(
            sub="local-dev-user",
            name="Local FinOps Developer",
            preferred_username="developer@local.internal",
            roles=list(settings.dev_auth_roles),
            is_authenticated=True,
            is_development_identity=True,
        )

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={
            "error_code": "AUTHENTICATION_REQUIRED",
            "message": (
                "Authentication is required. Configure ENTRA_AUTH_ENABLED=true "
                "(or DEV_AUTH_ENABLED=true for local development only)."
            ),
        },
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_authenticated_user(
    user: AuthenticatedUser = Depends(get_current_user),
) -> AuthenticatedUser:
    """Enforce that the caller is authenticated (identity only; see ``require_api_access``)."""
    return user


def describe_auth_mode(settings: Settings) -> tuple[str, str]:
    """Return (mode, hint) describing how protected endpoints authenticate callers.

    Modes: ``entra`` (bearer tokens required), ``development_identity`` (tokenless requests get
    the local development identity) or ``none`` (every protected request returns 401 until
    authentication is configured). Used for an actionable startup message; contains no secrets.
    """
    if settings.app_auth_enabled:
        return (
            "app_session",
            "Application username/password login with PostgreSQL sessions is active.",
        )
    if settings.entra_auth_enabled:
        return "entra", "Microsoft Entra bearer tokens are required."
    if settings.dev_auth_enabled and settings.app_env in ("development", "testing"):
        roles = ",".join(settings.dev_auth_roles) or "none"
        return (
            "development_identity",
            f"Tokenless requests use the local development identity (roles: {roles}). "
            "Local development only.",
        )
    return (
        "none",
        "Protected endpoints will return 401. For local development set DEV_AUTH_ENABLED=true "
        '(and DEV_AUTH_ROLES=["FinOpsAdmin"] for restricted operations) in the .env file the '
        "backend loads, or enable Entra authentication.",
    )


def owner_key_for(user: AuthenticatedUser) -> str:
    """Ownership key derived from the validated token: tenant + object id (never client input)."""
    if (
        user.is_session_token
        and isinstance(user.raw_claims, dict)
        and user.raw_claims.get("owner_key")
    ):
        return str(user.raw_claims["owner_key"])
    if user.is_development_identity:
        return "dev:local-development"
    return f"{user.tid or 'no-tenant'}:{user.oid or user.sub}"


def actor_for(user: AuthenticatedUser) -> str:
    """Stable audit identity derived from the validated token (never from request input)."""
    if not isinstance(
        user, AuthenticatedUser
    ):  # route invoked directly, outside dependency injection
        return "unattributed"
    return user.preferred_username or user.name or user.oid or user.sub


def _forbidden(error_code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"error_code": error_code, "message": message},
    )


def require_api_access(
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedUser:
    """Baseline authorization: approved client + scope (user tokens) or daemon permission."""
    if user.is_development_identity or user.is_session_token:
        return user

    allowed_clients = {c.lower() for c in settings.entra_allowed_client_ids}
    if allowed_clients and (user.client_id or "").lower() not in allowed_clients:
        raise _forbidden(
            "UNAPPROVED_CLIENT_APPLICATION",
            "The calling application is not approved to use this API.",
        )

    if user.is_application_token:
        if ROLE_FINOPS_DAEMON not in user.roles:
            raise _forbidden(
                "INSUFFICIENT_APPLICATION_PERMISSION",
                "The application token does not carry the required application permission.",
            )
    elif not set(user.scopes) & set(settings.entra_required_scopes):
        raise _forbidden(
            "INSUFFICIENT_SCOPE",
            "The token does not carry a required scope for this API.",
        )
    return user


def _endpoint_id(request: Request) -> str | None:
    endpoint = getattr(request.scope.get("route"), "endpoint", None)
    if endpoint is None:
        return None
    return f"{endpoint.__module__}.{endpoint.__qualname__}"


def enforce_route_policy(
    request: Request,
    user: AuthenticatedUser = Depends(require_api_access),
) -> AuthenticatedUser:
    """Router-level policy: operation class U / R for users, class D for daemon tokens."""
    endpoint = _endpoint_id(request)

    if user.is_application_token:
        if endpoint not in DAEMON_ALLOWED_ENDPOINTS:
            raise _forbidden(
                "OPERATION_NOT_PERMITTED_FOR_APPLICATION",
                "Application tokens may only call the designated read-only status endpoints.",
            )
        return user

    if request.method in SAFE_METHODS or endpoint in USER_NON_GET_ENDPOINTS:
        return user

    if not set(user.roles) & set(RESTRICTED_ROLES):
        raise _forbidden(
            "INSUFFICIENT_PERMISSIONS",
            f"This operation requires the application role {list(RESTRICTED_ROLES)}.",
        )
    return user


def require_roles(*allowed_roles: str) -> Callable[..., AuthenticatedUser]:
    """FastAPI dependency factory enforcing that caller holds at least one of the specified roles."""

    def role_checker(
        user: AuthenticatedUser = Depends(get_current_user),
    ) -> AuthenticatedUser:
        if not allowed_roles:
            return user
        if not any(role in user.roles for role in allowed_roles):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error_code": "INSUFFICIENT_PERMISSIONS",
                    "message": (
                        f"Caller lacks required roles. Required one of: {list(allowed_roles)}. "
                        f"Assigned roles: {user.roles}."
                    ),
                },
            )
        return user

    return role_checker
