"""Phase D9.3: Microsoft SSO & Delegated Graph Mail schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class MicrosoftAccountStatusResponse(BaseModel):
    """Safe user-facing status of the optional Microsoft 365 account connection.

    Never exposes OAuth tokens, client secrets, or internal token metadata.
    """

    sso_configured: bool = Field(
        default=False,
        description="Whether an approved Entra app registration is configured on the backend.",
    )
    connected: bool = Field(default=False)
    connection_status: Literal["disconnected", "connected", "reconnect_required"] = Field(
        default="disconnected"
    )
    display_name: str | None = Field(default=None)
    email: str | None = Field(default=None)
    organization: str | None = Field(default=None)
    mail_send_authorized: bool = Field(default=False)
    last_connected_at: datetime | None = Field(default=None)
    status_message: str | None = Field(default=None)


class MicrosoftLoginInitRequest(BaseModel):
    """Initiates the backend-managed OAuth2 Authorization Code + PKCE flow."""

    return_to: str | None = Field(
        default=None,
        max_length=512,
        description="Optional relative same-origin path/query to restore after callback.",
    )
    pending_request_context: dict[str, Any] | None = Field(
        default=None,
        description="Optional pending access request intent preserved across redirect.",
    )


class MicrosoftLoginInitResponse(BaseModel):
    """Authorization URL for Microsoft official login redirect."""

    configured: bool
    authorization_url: str | None = None
    state: str | None = None
    message: str | None = None


class MicrosoftDisconnectResponse(BaseModel):
    """Disconnect confirmation."""

    status: str = "disconnected"
    message: str

