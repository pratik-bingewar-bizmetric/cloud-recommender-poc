"""Microsoft Organizational SSO & Delegated Graph Mail routes (Phase D9.3)."""

from __future__ import annotations

import hashlib
import hmac
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.core.auth import AuthenticatedUser, get_current_user
from cloud_recommender.core.config import get_settings
from cloud_recommender.db.session import get_db_session
from cloud_recommender.schemas.microsoft_auth import (
    MicrosoftAccountStatusResponse,
    MicrosoftDisconnectResponse,
    MicrosoftLoginInitRequest,
    MicrosoftLoginInitResponse,
)
from cloud_recommender.services.auth.microsoft_sso_service import (
    _STATE_TTL_MINUTES,
    MicrosoftAuthError,
    MicrosoftSsoService,
)

router = APIRouter(prefix="/auth/microsoft", tags=["Microsoft SSO"])
callback_router = APIRouter(prefix="/auth/microsoft", tags=["Microsoft SSO"])

# Browser binding for the OAuth state (Phase 05.8-H.1). The state row binds the flow to the
# initiating FinOps user, but without a browser binding an attacker could start a flow under their
# own account and send the authorization URL to a victim; the victim's Microsoft tokens would then
# be stored under the attacker's account (login CSRF / session swap). The initiating browser gets
# an HttpOnly cookie holding a hash of the state; the callback rejects a state that does not match
# it. SameSite=Lax is sent on the top-level redirect back from login.microsoftonline.com.
OAUTH_BINDING_COOKIE = "finops_ms_oauth_binding"


def _binding_path() -> str:
    return f"{get_settings().api_v1_str.rstrip('/')}/auth/microsoft"


def _binding_value(state: str) -> str:
    return hashlib.sha256(state.encode("utf-8")).hexdigest()


def _is_https(request: Request) -> bool:
    return (
        get_settings().app_env == "production"
        or request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto", "").lower() == "https"
    )


@router.get("/status", response_model=MicrosoftAccountStatusResponse)
async def get_microsoft_status(
    db: AsyncSession = Depends(get_db_session),
    user: AuthenticatedUser = Depends(get_current_user),
) -> MicrosoftAccountStatusResponse:
    """Return current user's optional Microsoft 365 account connection status."""
    svc = MicrosoftSsoService()
    return await svc.get_status(db, user)


@router.post("/login", response_model=MicrosoftLoginInitResponse)
async def initiate_microsoft_login(
    payload: MicrosoftLoginInitRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db_session),
    user: AuthenticatedUser = Depends(get_current_user),
) -> MicrosoftLoginInitResponse:
    """Initiate OAuth2 Authorization Code + PKCE flow for delegated Microsoft Graph Mail.Send."""
    svc = MicrosoftSsoService()
    result = await svc.initiate_login(
        db,
        user,
        return_to=payload.return_to,
        pending_request_context=payload.pending_request_context,
    )
    if result.configured and result.state:
        response.set_cookie(
            key=OAUTH_BINDING_COOKIE,
            value=_binding_value(result.state),
            httponly=True,
            secure=_is_https(request),
            samesite="lax",
            max_age=_STATE_TTL_MINUTES * 60,
            path=_binding_path(),
        )
    return result


@router.post("/disconnect", response_model=MicrosoftDisconnectResponse)
async def disconnect_microsoft_account(
    db: AsyncSession = Depends(get_db_session),
    user: AuthenticatedUser = Depends(get_current_user),
) -> MicrosoftDisconnectResponse:
    """Disconnect the Microsoft 365 account and invalidate local delegated tokens."""
    svc = MicrosoftSsoService()
    return await svc.disconnect(db, user)


def _error_redirect(base_url: str, code: str) -> RedirectResponse:
    err_qs = urlencode(
        {"view": "settings", "section": "microsoft-account", "ms_status": "error", "ms_error": code}
    )
    return RedirectResponse(url=f"{base_url}/?{err_qs}", status_code=302)


@callback_router.get("/callback")
async def microsoft_oauth_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db_session),
) -> RedirectResponse:
    """Handle OAuth2 authorization code callback from Microsoft Entra ID.

    Public by protocol (the browser arrives from login.microsoftonline.com without an API token).
    Authenticated via single-use state + PKCE code_verifier + OIDC nonce bound to the initiating
    FinOps user, plus the browser-binding cookie set by POST /login. The redirect target is the
    configured application base URL plus a validated relative path; the token-exchange
    redirect_uri comes from configuration only. Never places tokens in redirect URLs.
    """
    settings = get_settings()
    base_url = settings.access_request_app_base_url.rstrip("/")
    binding = request.cookies.get(OAUTH_BINDING_COOKIE) or ""
    if state and not hmac.compare_digest(binding, _binding_value(state)):
        # Not consumed and the cookie is left alone: the legitimate initiating browser can still
        # complete its own flow.
        return _error_redirect(base_url, "STATE_BINDING_MISMATCH")
    svc = MicrosoftSsoService(settings=settings)
    try:
        relative_target, _ = await svc.handle_callback(
            db,
            code=code,
            state=state,
            error=error,
            error_description=error_description,
        )
        redirect = RedirectResponse(url=f"{base_url}{relative_target}", status_code=302)
    except MicrosoftAuthError as exc:
        redirect = _error_redirect(base_url, exc.code)
    except Exception:
        raise HTTPException(
            status_code=500, detail="Microsoft authentication callback failed."
        ) from None
    redirect.delete_cookie(OAUTH_BINDING_COOKIE, path=_binding_path())
    return redirect
