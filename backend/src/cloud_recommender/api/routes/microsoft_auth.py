"""Microsoft Organizational SSO & Delegated Graph Mail routes (Phase D9.3)."""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query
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
    MicrosoftAuthError,
    MicrosoftSsoService,
)

router = APIRouter(prefix="/auth/microsoft", tags=["Microsoft SSO"])
callback_router = APIRouter(prefix="/auth/microsoft", tags=["Microsoft SSO"])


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
    db: AsyncSession = Depends(get_db_session),
    user: AuthenticatedUser = Depends(get_current_user),
) -> MicrosoftLoginInitResponse:
    """Initiate OAuth2 Authorization Code + PKCE flow for delegated Microsoft Graph Mail.Send."""
    svc = MicrosoftSsoService()
    return await svc.initiate_login(
        db,
        user,
        return_to=payload.return_to,
        pending_request_context=payload.pending_request_context,
    )


@router.post("/disconnect", response_model=MicrosoftDisconnectResponse)
async def disconnect_microsoft_account(
    db: AsyncSession = Depends(get_db_session),
    user: AuthenticatedUser = Depends(get_current_user),
) -> MicrosoftDisconnectResponse:
    """Disconnect the Microsoft 365 account and invalidate local delegated tokens."""
    svc = MicrosoftSsoService()
    return await svc.disconnect(db, user)


@callback_router.get("/callback")
async def microsoft_oauth_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db_session),
) -> RedirectResponse:
    """Handle OAuth2 authorization code callback from Microsoft Entra ID.

    Authenticated via single-use state + PKCE code_verifier + OIDC nonce bound
    to the initiating FinOps user. Never places tokens in redirect URLs.
    """
    settings = get_settings()
    svc = MicrosoftSsoService(settings=settings)
    base_url = settings.access_request_app_base_url.rstrip("/")
    try:
        relative_target, _ = await svc.handle_callback(
            db,
            code=code,
            state=state,
            error=error,
            error_description=error_description,
        )
        return RedirectResponse(url=f"{base_url}{relative_target}", status_code=302)
    except MicrosoftAuthError as exc:
        err_qs = urlencode({"view": "settings", "section": "microsoft-account", "ms_status": "error", "ms_error": exc.code})
        return RedirectResponse(url=f"{base_url}/?{err_qs}", status_code=302)
    except Exception:
        raise HTTPException(status_code=500, detail="Microsoft authentication callback failed.") from None
