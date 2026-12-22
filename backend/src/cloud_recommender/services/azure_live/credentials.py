"""Service-principal token acquisition directly from Microsoft Entra ID.

OAuth2 client-credentials grant against the tenant's token endpoint. Deliberately NOT built on
the Azure CLI, ``DefaultAzureCredential`` or any ambient/server identity: the only identity
that can be used is the one whose tenant, client ID and secret the caller supplies.
"""

import re
import time
from dataclasses import dataclass, field

import httpx
import structlog

logger = structlog.get_logger(__name__)

ARM_SCOPE = "https://management.azure.com/.default"
_AADSTS = re.compile(r"AADSTS(\d{4,7})")

# AADSTS code -> (error category, safe user message). Descriptions from Entra are never echoed.
_CATEGORIES: dict[str, tuple[str, str]] = {
    "7000215": ("invalid_client_secret", "The client secret is incorrect."),
    "7000222": ("expired_client_secret", "The client secret has expired."),
    "700016": (
        "application_not_found",
        "No application with this client ID exists in the tenant.",
    ),
    "90002": ("tenant_not_found", "The tenant was not found."),
    "900023": ("tenant_not_found", "The tenant identifier is invalid."),
    "700027": ("invalid_client_credentials", "The client credentials were rejected."),
    "7000112": ("application_disabled", "The application is disabled in the tenant."),
    "500011": ("resource_principal_not_found", "The Azure Resource Manager API is not available."),
}


class AzureCredentialError(Exception):
    """Credential validation failed. ``str(error)`` is safe to show to the user."""

    def __init__(
        self, category: str, message: str, *, upstream: bool = False, aadsts: str | None = None
    ) -> None:
        super().__init__(message)
        self.category = category
        self.message = message
        self.upstream = upstream  # True when Entra could not be reached (502 rather than 400)
        self.aadsts = aadsts


@dataclass(frozen=True)
class AzureToken:
    """Short-lived ARM access token. Never printed: ``repr`` hides the value."""

    value: str = field(repr=False)
    expires_at: float  # epoch seconds


DATABRICKS_SCOPE = "2ff814a6-3304-4ab8-85cb-cd0e6f879c1d/.default"  # Azure Databricks resource
FABRIC_SCOPE = "https://api.fabric.microsoft.com/.default"


async def acquire_service_principal_token(
    *,
    scope: str = ARM_SCOPE,
    authority_url: str,
    tenant_id: str,
    client_id: str,
    client_secret: str,
    timeout: float = 15.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AzureToken:
    """Exchange the service principal credentials for an ARM token (client credentials).

    Uses ``azure.identity.ClientSecretCredential`` when no custom HTTP test transport is injected.
    Never falls back to Azure CLI or ``DefaultAzureCredential``.
    """
    if transport is None and authority_url.rstrip("/") == "https://login.microsoftonline.com":
        import asyncio

        from azure.core.exceptions import ClientAuthenticationError
        from azure.identity import ClientSecretCredential

        def _fetch_sync() -> AzureToken:
            cred = ClientSecretCredential(
                tenant_id=tenant_id,
                client_id=client_id,
                client_secret=client_secret,
            )
            tok = cred.get_token(scope)
            return AzureToken(value=tok.token, expires_at=float(tok.expires_on))

        try:
            return await asyncio.to_thread(_fetch_sync)
        except ClientAuthenticationError as exc:
            msg = str(exc)
            m = _AADSTS.search(msg)
            code = m.group(1) if m else None
            category, safe_msg = _CATEGORIES.get(
                code or "",
                ("authentication_failed", "Azure Service Principal authentication failed."),
            )
            logger.warning("entra_identity_auth_failed", category=category, aadsts=code)
            raise AzureCredentialError(category, safe_msg, aadsts=code) from None
        except Exception as exc:
            logger.warning("entra_identity_request_failed", error_type=type(exc).__name__)
            raise AzureCredentialError(
                "entra_unreachable",
                "Microsoft Entra ID could not be reached. Try again shortly.",
                upstream=True,
            ) from None

    url = f"{authority_url.rstrip('/')}/{tenant_id}/oauth2/v2.0/token"
    form = {
        "grant_type": "client_credentials",
        "client_id": client_id,
        "client_secret": client_secret,
        "scope": scope,
    }
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
            response = await client.post(url, data=form)
    except httpx.HTTPError as exc:
        # Log the exception *type* only: messages may embed request details.
        logger.warning("entra_token_request_failed", error_type=type(exc).__name__)
        err_str = str(exc).lower()
        is_tls = "ssl" in err_str or "certificate" in err_str or "tls" in err_str
        raise AzureCredentialError(
            "entra_tls_error" if is_tls else "entra_unreachable",
            (
                "TLS certificate verification failed communicating with Microsoft Entra ID."
                if is_tls
                else "Microsoft Entra ID could not be reached. Try again shortly."
            ),
            upstream=True,
        ) from None

    if response.status_code == 200:
        try:
            payload = response.json()
            token = str(payload["access_token"])
            lifetime = int(payload.get("expires_in", 3600))
        except (ValueError, KeyError, TypeError):
            raise AzureCredentialError(
                "invalid_token_response",
                "Microsoft Entra ID returned an unexpected response.",
                upstream=True,
            ) from None
        return AzureToken(value=token, expires_at=time.time() + max(lifetime, 60))

    if response.status_code >= 500 or response.status_code == 429:
        raise AzureCredentialError(
            "entra_unavailable",
            "Microsoft Entra ID is temporarily unavailable. Try again shortly.",
            upstream=True,
        )

    aadsts: str | None = None
    try:
        body = response.json()
        description = str(body.get("error_description", ""))
        found = _AADSTS.search(description)
        aadsts = found.group(1) if found else None
    except ValueError:
        pass
    category, message = _CATEGORIES.get(
        aadsts or "",
        (
            "invalid_credentials",
            "The service principal credentials were rejected by Microsoft Entra ID.",
        ),
    )
    logger.info("entra_token_request_rejected", category=category, aadsts=aadsts)
    raise AzureCredentialError(category, message, aadsts=f"AADSTS{aadsts}" if aadsts else None)


async def acquire_managed_identity_token(
    *,
    resource: str = "https://management.azure.com",
    environ: "dict[str, str] | None" = None,
    timeout: float = 10.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AzureToken:
    """Token for the platform managed identity (App Service / Container Apps), no user secret.

    Selected explicitly (``auth_method=managed_identity``); never used as a silent fallback.
    """
    import os

    env = os.environ if environ is None else environ
    endpoint, header = env.get("IDENTITY_ENDPOINT"), env.get("IDENTITY_HEADER")
    if not endpoint or not header:
        raise AzureCredentialError(
            "managed_identity_unavailable",
            "No managed identity is assigned to this backend.",
        )
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
            response = await client.get(
                endpoint,
                params={"api-version": "2019-08-01", "resource": resource},
                headers={"X-IDENTITY-HEADER": header},
            )
    except httpx.HTTPError:
        raise AzureCredentialError(
            "managed_identity_unreachable",
            "The managed identity endpoint could not be reached.",
            upstream=True,
        ) from None
    if response.status_code != 200:
        raise AzureCredentialError(
            "managed_identity_rejected", "The managed identity could not obtain an Azure token."
        )
    payload = response.json()
    return AzureToken(
        value=str(payload["access_token"]),
        expires_at=float(payload.get("expires_on", time.time() + 3000)),
    )


def acquire_cli_token(tenant_id: str | None = None) -> AzureToken:
    """Token from the local Azure CLI session using AzureCliCredential.

    Local development only; explicitly selected. Never used as a silent
    fallback for Service Principal credentials.
    """
    try:
        from azure.core.exceptions import ClientAuthenticationError
        from azure.identity import AzureCliCredential, CredentialUnavailableError
    except ImportError:
        raise AzureCredentialError(
            "cli_unavailable", "azure-identity is not installed on this machine."
        ) from None

    try:
        cred = AzureCliCredential(tenant_id=tenant_id or None, process_timeout=30)  # type: ignore[arg-type]
        tok = cred.get_token("https://management.azure.com/.default")
        return AzureToken(
            value=str(tok.token), expires_at=float(tok.expires_on or (time.time() + 3000))
        )
    except CredentialUnavailableError as exc:
        raise AzureCredentialError(
            "cli_not_logged_in",
            f"The Azure CLI has no active login (run 'az login'): {exc}",
        ) from None
    except ClientAuthenticationError as exc:
        raise AzureCredentialError(
            "cli_failed",
            f"Azure CLI authentication failed: {exc}",
        ) from None
    except Exception as exc:
        raise AzureCredentialError(
            "cli_failed",
            f"Azure CLI credential error: {exc}",
        ) from None
