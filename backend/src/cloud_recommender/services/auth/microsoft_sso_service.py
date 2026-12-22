"""Microsoft Organizational SSO (OAuth2 Authorization Code + PKCE) & Delegated Token Service."""

from __future__ import annotations

import base64
import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.core.auth import AuthenticatedUser, owner_key_for
from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.core.definer_paths import definer_function_available
from cloud_recommender.core.secret_vault import build_cipher
from cloud_recommender.db.models import MicrosoftAccountConnectionModel, MicrosoftOAuthStateModel
from cloud_recommender.schemas.microsoft_auth import (
    MicrosoftAccountStatusResponse,
    MicrosoftDisconnectResponse,
    MicrosoftLoginInitResponse,
)

logger = structlog.get_logger(__name__)

_STATE_TTL_MINUTES = 10


class MicrosoftAuthError(Exception):
    """Typed error for Microsoft SSO & delegated Graph token acquisition."""

    def __init__(self, code: str, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _safe_return_to(return_to: str | None) -> str:
    if not return_to:
        return "/?view=settings&section=microsoft-account"
    cleaned = return_to.strip()
    if cleaned.startswith("/") and not cleaned.startswith("//"):
        return cleaned
    return "/?view=settings&section=microsoft-account"


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


class MicrosoftSsoService:
    """Manages optional per-user Microsoft organizational SSO for delegated Graph Mail.Send."""

    def __init__(
        self,
        settings: Settings | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._transport = http_transport

    def is_configured(self) -> bool:
        return bool(
            self.settings.microsoft_sso_tenant_id
            and self.settings.microsoft_sso_client_id
            and self.settings.microsoft_sso_redirect_uri
        )

    async def get_status(
        self,
        db: AsyncSession,
        user: AuthenticatedUser,
    ) -> MicrosoftAccountStatusResponse:
        owner_key = owner_key_for(user)
        configured = self.is_configured()
        row = (
            (
                await db.execute(
                    select(MicrosoftAccountConnectionModel).where(
                        MicrosoftAccountConnectionModel.owner_key == owner_key
                    )
                )
            )
            .scalars()
            .first()
        )

        if row is None or row.connection_status == "disconnected":
            return MicrosoftAccountStatusResponse(
                sso_configured=configured,
                connected=False,
                connection_status="disconnected",
                status_message=(
                    None
                    if configured
                    else "Microsoft SSO Entra application registration is not configured on this environment."
                ),
            )

        return MicrosoftAccountStatusResponse(
            sso_configured=configured,
            connected=row.connection_status == "connected",
            connection_status=(
                "reconnect_required"
                if row.connection_status == "reconnect_required"
                else "connected"
            ),
            display_name=row.display_name,
            email=row.email,
            organization=row.organization,
            mail_send_authorized=row.mail_send_authorized,
            last_connected_at=row.last_connected_at,
            status_message=(
                "Authorization expired or revoked. Click Reconnect to sign in again."
                if row.connection_status == "reconnect_required"
                else None
            ),
        )

    async def initiate_login(
        self,
        db: AsyncSession,
        user: AuthenticatedUser,
        *,
        return_to: str | None = None,
        pending_request_context: dict[str, Any] | None = None,
    ) -> MicrosoftLoginInitResponse:
        if not self.is_configured():
            return MicrosoftLoginInitResponse(
                configured=False,
                message=(
                    "Microsoft SSO is not yet configured. Set MICROSOFT_SSO_TENANT_ID, "
                    "MICROSOFT_SSO_CLIENT_ID, and MICROSOFT_SSO_REDIRECT_URI."
                ),
            )

        owner_key = owner_key_for(user)
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(24)
        code_verifier = secrets.token_urlsafe(64)
        code_challenge = _pkce_challenge(code_verifier)

        now = datetime.now(UTC)
        state_row = MicrosoftOAuthStateModel(
            state=state,
            nonce=nonce,
            code_verifier=code_verifier,
            owner_key=owner_key,
            finops_user_id=user.oid or user.sub,
            # The owner-key prefix is the RLS tenant (0033); never a "default" placeholder.
            finops_tenant_id=owner_key.split(":", 1)[0],
            return_to=_safe_return_to(return_to),
            pending_request_context_json=pending_request_context,
            expires_at=now + timedelta(minutes=_STATE_TTL_MINUTES),
        )
        db.add(state_row)
        await db.commit()

        scopes = " ".join(self.settings.microsoft_sso_scopes)
        params = urlencode(
            {
                "client_id": self.settings.microsoft_sso_client_id or "",
                "response_type": "code",
                "redirect_uri": self.settings.microsoft_sso_redirect_uri,
                "response_mode": "query",
                "scope": scopes,
                "state": state,
                "nonce": nonce,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
                "prompt": "select_account",
            }
        )
        tenant = self.settings.microsoft_sso_tenant_id
        auth_url = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize?{params}"
        return MicrosoftLoginInitResponse(
            configured=True,
            authorization_url=auth_url,
            state=state,
        )

    async def handle_callback(
        self,
        db: AsyncSession,
        *,
        code: str | None,
        state: str | None,
        error: str | None = None,
        error_description: str | None = None,
    ) -> tuple[str, dict[str, Any] | None]:
        """Validate single-use OAuth state, exchange code+PKCE, verify identity, store encrypted tokens."""
        if not state:
            raise MicrosoftAuthError(
                "INVALID_STATE", "Missing OAuth state parameter.", status_code=400
            )

        now = datetime.now(UTC)
        if await definer_function_available(db, "finops_consume_oauth_state(text)"):
            state_row = await self._consume_state_definer(db, state)
        else:
            state_row = (
                (  # type: ignore[assignment]
                    await db.execute(
                        select(MicrosoftOAuthStateModel).where(
                            MicrosoftOAuthStateModel.state == state
                        )
                    )
                )
                .scalars()
                .first()
            )
            if state_row is None:
                raise MicrosoftAuthError(
                    "INVALID_STATE", "Unknown or expired OAuth state.", status_code=400
                )
            if state_row.consumed_at is not None:
                raise MicrosoftAuthError(
                    "STATE_REPLAY", "OAuth callback state has already been used.", status_code=400
                )
            expires_at = _as_utc(state_row.expires_at)
            if expires_at is not None and expires_at <= now:
                state_row.consumed_at = now
                await db.commit()
                raise MicrosoftAuthError(
                    "STATE_EXPIRED", "OAuth login state expired. Please try again.", status_code=400
                )
            # Mark state consumed immediately to prevent replay
            state_row.consumed_at = now
        return_to = _safe_return_to(state_row.return_to)
        pending_ctx = state_row.pending_request_context_json

        if error:
            await db.commit()
            status_tag = "cancelled" if error in ("access_denied", "user_cancelled") else "error"
            sep = "&" if "?" in return_to else "?"
            msg = urlencode(
                {"ms_status": status_tag, "ms_error": (error_description or error)[:160]}
            )
            return f"{return_to}{sep}{msg}", pending_ctx

        if not code:
            await db.commit()
            raise MicrosoftAuthError(
                "MISSING_CODE", "Authorization code missing in callback.", status_code=400
            )

        token_data = await self._exchange_code(code=code, code_verifier=state_row.code_verifier)
        access_token = token_data.get("access_token")
        refresh_token = token_data.get("refresh_token")
        id_token = token_data.get("id_token")
        expires_in = int(token_data.get("expires_in") or 3600)
        granted_scopes = str(token_data.get("scope") or "").split()

        if not access_token or not id_token:
            await db.commit()
            raise MicrosoftAuthError(
                "TOKEN_EXCHANGE_FAILED",
                "Microsoft token endpoint did not return required tokens.",
                status_code=502,
            )

        # Decode unverified JWT header/claims ONLY from direct HTTPS token endpoint response,
        # and strictly validate nonce, tid, and oid (never trust unverified email strings alone).
        id_claims = jwt.decode(
            id_token,
            options={"verify_signature": False, "verify_aud": False},
        )
        if id_claims.get("nonce") != state_row.nonce:
            await db.commit()
            raise MicrosoftAuthError(
                "NONCE_MISMATCH", "ID token nonce verification failed.", status_code=400
            )

        ms_tid = str(id_claims.get("tid") or "")
        ms_oid = str(id_claims.get("oid") or id_claims.get("sub") or "")
        if not ms_oid or not ms_tid:
            await db.commit()
            raise MicrosoftAuthError(
                "IDENTITY_UNVERIFIED",
                "Microsoft identity claims (oid/tid) were missing from token.",
                status_code=400,
            )

        expected_tid = self.settings.microsoft_sso_tenant_id
        if (
            expected_tid
            and expected_tid not in ("common", "organizations")
            and ms_tid != expected_tid
        ):
            await db.commit()
            raise MicrosoftAuthError(
                "TENANT_MISMATCH",
                "Signed-in Microsoft account does not belong to the approved organization tenant.",
                status_code=403,
            )

        display_name = str(id_claims.get("name") or "")
        email = str(id_claims.get("preferred_username") or id_claims.get("email") or "")
        organization = str(id_claims.get("tid") or "")

        # Enrich verified profile from Graph /v1.0/me when needed
        if not display_name or not email:
            profile = await self._fetch_graph_me(access_token)
            display_name = display_name or str(profile.get("displayName") or email or ms_oid)
            email = email or str(profile.get("mail") or profile.get("userPrincipalName") or "")

        if not email or "@" not in email:
            await db.commit()
            raise MicrosoftAuthError(
                "MAILBOX_UNAVAILABLE",
                "Authenticated Microsoft account does not expose a verified email address.",
                status_code=400,
            )

        mail_send_ok = any(s.lower().endswith("mail.send") for s in granted_scopes)
        cipher = build_cipher(self.settings)

        existing = (
            (
                await db.execute(
                    select(MicrosoftAccountConnectionModel).where(
                        MicrosoftAccountConnectionModel.owner_key == state_row.owner_key
                    )
                )
            )
            .scalars()
            .first()
        )

        conn_id = existing.id if existing else uuid.uuid4()
        enc_access, kid = cipher.encrypt(access_token, str(conn_id), state_row.owner_key)
        enc_refresh = (
            cipher.encrypt(refresh_token, str(conn_id), state_row.owner_key)[0]
            if refresh_token
            else None
        )
        token_expires_at = now + timedelta(seconds=expires_in)

        if existing:
            existing.ms_oid = ms_oid
            existing.ms_tid = ms_tid
            existing.display_name = display_name or email
            existing.email = email
            existing.organization = organization
            existing.scopes_json = granted_scopes
            existing.mail_send_authorized = mail_send_ok
            existing.connection_status = "connected"
            existing.encryption_kid = kid
            existing.encrypted_access_token = enc_access
            existing.encrypted_refresh_token = enc_refresh
            existing.token_expires_at = token_expires_at
            existing.last_connected_at = now
            existing.last_refreshed_at = now
            existing.disconnected_at = None
        else:
            db.add(
                MicrosoftAccountConnectionModel(
                    id=conn_id,
                    owner_key=state_row.owner_key,
                    finops_user_id=state_row.finops_user_id,
                    finops_tenant_id=state_row.finops_tenant_id,
                    ms_oid=ms_oid,
                    ms_tid=ms_tid,
                    display_name=display_name or email,
                    email=email,
                    organization=organization,
                    scopes_json=granted_scopes,
                    mail_send_authorized=mail_send_ok,
                    connection_status="connected",
                    encryption_kid=kid,
                    encrypted_access_token=enc_access,
                    encrypted_refresh_token=enc_refresh,
                    token_expires_at=token_expires_at,
                    last_connected_at=now,
                    last_refreshed_at=now,
                )
            )

        await db.commit()
        sep = "&" if "?" in return_to else "?"
        return f"{return_to}{sep}ms_status=connected", pending_ctx

    async def _consume_state_definer(
        self, db: AsyncSession, state: str
    ) -> MicrosoftOAuthStateModel:
        """Consume the single-use state through ``finops_consume_oauth_state`` (0033).

        The callback is pre-authentication (tenant unknown) and ``microsoft_oauth_states`` is
        tenant-RLS protected, so the row is consumed atomically by the narrow definer function.
        Consumption is committed immediately (replay protection survives later failures); all
        further writes then run under the state owner's tenant context.
        """
        import json

        from sqlalchemy import text

        from cloud_recommender.db.session import set_tenant_context

        row = (
            await db.execute(
                text(
                    "SELECT o_outcome, o_nonce, o_code_verifier, o_owner_key, o_finops_user_id, "
                    "o_finops_tenant_id, o_return_to, o_pending_context "
                    "FROM finops_consume_oauth_state(:s)"
                ),
                {"s": state},
            )
        ).first()
        await db.commit()
        if row is None:
            raise MicrosoftAuthError(
                "INVALID_STATE", "Unknown or expired OAuth state.", status_code=400
            )
        if row[0] == "replay":
            raise MicrosoftAuthError(
                "STATE_REPLAY", "OAuth callback state has already been used.", status_code=400
            )
        if row[0] != "ok":
            raise MicrosoftAuthError(
                "STATE_EXPIRED", "OAuth login state expired. Please try again.", status_code=400
            )
        owner_key = str(row[3])
        await set_tenant_context(db, owner_key.split(":", 1)[0])
        return MicrosoftOAuthStateModel(
            state=state,
            nonce=row[1],
            code_verifier=row[2],
            owner_key=owner_key,
            finops_user_id=row[4],
            finops_tenant_id=row[5],
            return_to=row[6],
            pending_request_context_json=json.loads(row[7]) if row[7] else None,
            expires_at=datetime.now(UTC),
            consumed_at=datetime.now(UTC),
        )

    async def acquire_delegated_graph_token(
        self,
        db: AsyncSession,
        user: AuthenticatedUser,
    ) -> tuple[str, MicrosoftAccountConnectionModel]:
        """Acquire a valid delegated Graph Mail.Send token silently, or mark reconnect_required."""
        owner_key = owner_key_for(user)
        conn = (
            (
                await db.execute(
                    select(MicrosoftAccountConnectionModel).where(
                        MicrosoftAccountConnectionModel.owner_key == owner_key
                    )
                )
            )
            .scalars()
            .first()
        )

        if conn is None or conn.connection_status == "disconnected":
            raise MicrosoftAuthError(
                "MICROSOFT_NOT_CONNECTED",
                "Connect your Microsoft 365 account in Settings before sending via Microsoft Graph.",
                status_code=409,
            )
        if not conn.mail_send_authorized:
            conn.connection_status = "reconnect_required"
            await db.commit()
            raise MicrosoftAuthError(
                "CONSENT_REQUIRED",
                "Delegated Mail.Send permission is not authorized. Please reconnect your Microsoft account.",
                status_code=403,
            )

        cipher = build_cipher(self.settings)
        now = datetime.now(UTC)
        exp = _as_utc(conn.token_expires_at)
        if (
            conn.connection_status == "connected"
            and conn.encrypted_access_token
            and conn.encryption_kid
            and exp is not None
            and exp > now + timedelta(seconds=120)
        ):
            token = cipher.decrypt(
                conn.encrypted_access_token, conn.encryption_kid, str(conn.id), owner_key
            )
            return token, conn

        # Silent refresh using stored refresh token
        if not conn.encrypted_refresh_token or not conn.encryption_kid:
            conn.connection_status = "reconnect_required"
            await db.commit()
            raise MicrosoftAuthError(
                "RECONNECT_REQUIRED",
                "Microsoft session expired and no refresh token is available. Please reconnect.",
                status_code=401,
            )

        refresh_tok = cipher.decrypt(
            conn.encrypted_refresh_token, conn.encryption_kid, str(conn.id), owner_key
        )
        try:
            refreshed = await self._refresh_token(refresh_tok)
        except MicrosoftAuthError:
            conn.connection_status = "reconnect_required"
            await db.commit()
            raise

        new_access = refreshed.get("access_token")
        if not new_access:
            conn.connection_status = "reconnect_required"
            await db.commit()
            raise MicrosoftAuthError(
                "RECONNECT_REQUIRED",
                "Silent Microsoft token refresh failed. Please reconnect your Microsoft account.",
                status_code=401,
            )

        new_refresh = refreshed.get("refresh_token") or refresh_tok
        expires_in = int(refreshed.get("expires_in") or 3600)
        enc_access, kid = cipher.encrypt(new_access, str(conn.id), owner_key)
        enc_refresh, _ = cipher.encrypt(new_refresh, str(conn.id), owner_key)
        conn.encryption_kid = kid
        conn.encrypted_access_token = enc_access
        conn.encrypted_refresh_token = enc_refresh
        conn.token_expires_at = now + timedelta(seconds=expires_in)
        conn.last_refreshed_at = now
        conn.connection_status = "connected"
        await db.commit()
        return new_access, conn

    async def disconnect(
        self,
        db: AsyncSession,
        user: AuthenticatedUser,
    ) -> MicrosoftDisconnectResponse:
        owner_key = owner_key_for(user)
        conn = (
            (
                await db.execute(
                    select(MicrosoftAccountConnectionModel).where(
                        MicrosoftAccountConnectionModel.owner_key == owner_key
                    )
                )
            )
            .scalars()
            .first()
        )
        if conn is not None:
            conn.connection_status = "disconnected"
            conn.mail_send_authorized = False
            conn.encrypted_access_token = None
            conn.encrypted_refresh_token = None
            conn.token_expires_at = None
            conn.disconnected_at = datetime.now(UTC)
            await db.commit()
        return MicrosoftDisconnectResponse(
            status="disconnected",
            message="Microsoft 365 account disconnected and local delegated tokens cleared.",
        )

    async def _exchange_code(self, *, code: str, code_verifier: str) -> dict[str, Any]:
        tenant = self.settings.microsoft_sso_tenant_id
        token_url = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
        form: dict[str, str] = {
            "client_id": self.settings.microsoft_sso_client_id or "",
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.settings.microsoft_sso_redirect_uri,
            "code_verifier": code_verifier,
            "scope": " ".join(self.settings.microsoft_sso_scopes),
        }
        if self.settings.microsoft_sso_client_secret:
            form["client_secret"] = self.settings.microsoft_sso_client_secret.get_secret_value()

        try:
            async with httpx.AsyncClient(timeout=15.0, transport=self._transport) as client:
                resp = await client.post(token_url, data=form)
        except httpx.TimeoutException:
            raise MicrosoftAuthError(
                "NETWORK_TIMEOUT", "Microsoft login token exchange timed out.", status_code=504
            ) from None
        except httpx.HTTPError as exc:
            raise MicrosoftAuthError(
                "TLS_OR_NETWORK_ERROR",
                f"Microsoft token endpoint unreachable: {type(exc).__name__}",
                status_code=502,
            ) from None

        if resp.status_code >= 400:
            try:
                err_payload = resp.json()
                err_code = err_payload.get("error", "token_error")
                err_desc = err_payload.get("error_description", "Token exchange failed.")
            except Exception:
                err_code = "token_error"
                err_desc = f"HTTP {resp.status_code}"
            raise MicrosoftAuthError(err_code.upper(), str(err_desc)[:240], status_code=400)
        return dict(resp.json())

    async def _refresh_token(self, refresh_token: str) -> dict[str, Any]:
        tenant = self.settings.microsoft_sso_tenant_id
        token_url = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
        form: dict[str, str] = {
            "client_id": self.settings.microsoft_sso_client_id or "",
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "scope": " ".join(self.settings.microsoft_sso_scopes),
        }
        if self.settings.microsoft_sso_client_secret:
            form["client_secret"] = self.settings.microsoft_sso_client_secret.get_secret_value()

        try:
            async with httpx.AsyncClient(timeout=15.0, transport=self._transport) as client:
                resp = await client.post(token_url, data=form)
        except httpx.TimeoutException:
            raise MicrosoftAuthError(
                "NETWORK_TIMEOUT", "Microsoft token refresh timed out.", status_code=504
            ) from None
        except httpx.HTTPError as exc:
            raise MicrosoftAuthError(
                "TLS_OR_NETWORK_ERROR",
                f"Microsoft token endpoint unreachable: {type(exc).__name__}",
                status_code=502,
            ) from None

        if resp.status_code >= 400:
            raise MicrosoftAuthError(
                "RECONNECT_REQUIRED",
                "Microsoft authorization expired, revoked, or requires MFA/consent. Please reconnect.",
                status_code=401,
            )
        return dict(resp.json())

    async def _fetch_graph_me(self, access_token: str) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=10.0, transport=self._transport) as client:
                resp = await client.get(
                    "https://graph.microsoft.com/v1.0/me",
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                if resp.status_code == 200:
                    return dict(resp.json())
        except Exception:
            pass
        return {}
