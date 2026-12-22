"""Autonomous Azure SDK authentication and tenant-scoped credential cache (Phase 05.8-D).

Supports:
- service_principal (ClientSecretCredential)
- service_principal_certificate (CertificateCredential)
- managed_identity (ManagedIdentityCredential)
- workload_identity (WorkloadIdentityCredential)
- azure_cli (AzureCliCredential, development/testing ONLY; never silent fallback)
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from azure.core.credentials import TokenCredential
from azure.identity import (
    AzureCliCredential,
    CertificateCredential,
    ClientSecretCredential,
    ManagedIdentityCredential,
    WorkloadIdentityCredential,
)

from cloud_recommender.services.azure_live.credentials import (
    ARM_SCOPE,
    AzureCredentialError,
    AzureToken,
)

SUPPORTED_AZURE_AUTH_METHODS: frozenset[str] = frozenset(
    {
        "service_principal",
        "service_principal_certificate",
        "managed_identity",
        "workload_identity",
        "azure_cli",
    }
)


@dataclass
class _CachedAzureCredential:
    credential: TokenCredential
    auth_method: str
    tenant_id: str | None
    client_id: str | None
    credential_version: int
    secret_expires_at: datetime | None
    last_token_expires_at: float | None = None


class AutonomousAzureAuthProvider:
    """Tenant- and connection-scoped Azure SDK credential manager with zero env mutation."""

    def __init__(self, max_cache_entries: int = 256) -> None:
        self._lock = threading.Lock()
        self._cache: dict[tuple[str, str, int], _CachedAzureCredential] = {}
        self._max_cache_entries = max_cache_entries

    def invalidate_connection(self, tenant_id: str, connection_id: str) -> int:
        """Evict all cached SDK credentials for a connection after rotation or disable."""
        with self._lock:
            keys = [k for k in self._cache if k[0] == tenant_id and k[1] == connection_id]
            for k in keys:
                self._cache.pop(k, None)
            return len(keys)

    def build_credential(
        self,
        *,
        tenant_id: str,
        connection_id: str,
        auth_method: str,
        app_env: str,
        azure_tenant_id: str | None = None,
        client_id: str | None = None,
        client_secret: str | None = None,
        certificate_pem: bytes | None = None,
        credential_version: int = 1,
        secret_expires_at: datetime | None = None,
    ) -> TokenCredential:
        """Construct or reuse a tenant/connection-bound Azure TokenCredential."""
        method = (auth_method or "").strip().lower()
        if method not in SUPPORTED_AZURE_AUTH_METHODS:
            raise AzureCredentialError(
                "unsupported_auth_method",
                f"Unsupported Azure authentication method: {auth_method!r}",
            )

        env_norm = (app_env or "development").strip().lower()
        if method == "azure_cli" and env_norm in ("staging", "production"):
            raise AzureCredentialError(
                "cli_disabled_in_production",
                "Azure CLI authentication is disabled in staging and production; use Service Principal or Managed Identity.",
            )

        cache_key = (tenant_id, connection_id, credential_version)
        with self._lock:
            existing = self._cache.get(cache_key)
            if existing is not None and existing.auth_method == method:
                return existing.credential

            cred: TokenCredential
            if method == "service_principal":
                if not (azure_tenant_id and client_id and client_secret):
                    raise AzureCredentialError(
                        "missing_credentials",
                        "Azure Service Principal requires Tenant ID, Client ID, and Client Secret.",
                    )
                cred = ClientSecretCredential(
                    tenant_id=azure_tenant_id.strip(),
                    client_id=client_id.strip(),
                    client_secret=client_secret,
                )
            elif method == "service_principal_certificate":
                if not (azure_tenant_id and client_id and certificate_pem):
                    raise AzureCredentialError(
                        "missing_credentials",
                        "Service Principal Certificate requires Tenant ID, Client ID, and PEM certificate.",
                    )
                cred = CertificateCredential(
                    tenant_id=azure_tenant_id.strip(),
                    client_id=client_id.strip(),
                    certificate_data=certificate_pem,
                )
            elif method == "managed_identity":
                cred = ManagedIdentityCredential(client_id=client_id.strip() if client_id else None)
            elif method == "workload_identity":
                cred = WorkloadIdentityCredential(
                    tenant_id=azure_tenant_id.strip() if azure_tenant_id else None,
                    client_id=client_id.strip() if client_id else None,
                )
            else:
                # Explicit development-only CLI path (never used as silent fallback for SP)
                cred = (
                    AzureCliCredential(tenant_id=azure_tenant_id.strip(), process_timeout=30)
                    if azure_tenant_id and azure_tenant_id.strip()
                    else AzureCliCredential(process_timeout=30)
                )

            if len(self._cache) >= self._max_cache_entries:
                oldest_key = next(iter(self._cache))
                self._cache.pop(oldest_key, None)

            self._cache[cache_key] = _CachedAzureCredential(
                credential=cred,
                auth_method=method,
                tenant_id=azure_tenant_id,
                client_id=client_id,
                credential_version=credential_version,
                secret_expires_at=secret_expires_at,
            )
            return cred

    def get_access_token(
        self,
        *,
        tenant_id: str,
        connection_id: str,
        auth_method: str,
        app_env: str,
        scope: str = ARM_SCOPE,
        azure_tenant_id: str | None = None,
        client_id: str | None = None,
        client_secret: str | None = None,
        certificate_pem: bytes | None = None,
        credential_version: int = 1,
        secret_expires_at: datetime | None = None,
    ) -> dict[str, Any]:
        """Acquire or auto-renew an Azure access token via SDK without touching expired client secrets."""
        if secret_expires_at is not None and secret_expires_at <= datetime.now(UTC):
            raise AzureCredentialError(
                "expired_client_secret",
                "The Azure Service Principal credential has expired and requires rotation.",
            )

        cred = self.build_credential(
            tenant_id=tenant_id,
            connection_id=connection_id,
            auth_method=auth_method,
            app_env=app_env,
            azure_tenant_id=azure_tenant_id,
            client_id=client_id,
            client_secret=client_secret,
            certificate_pem=certificate_pem,
            credential_version=credential_version,
            secret_expires_at=secret_expires_at,
        )
        try:
            tok = cred.get_token(scope)
        except Exception as exc:
            msg = str(exc)
            if "AADSTS7000222" in msg or "expired" in msg.lower():
                raise AzureCredentialError(
                    "expired_client_secret",
                    "The Azure client secret has expired and requires rotation.",
                ) from None
            if "AADSTS7000215" in msg or "invalid_client" in msg.lower():
                raise AzureCredentialError(
                    "invalid_client_secret",
                    "The Azure client secret is invalid.",
                ) from None
            raise AzureCredentialError(
                "azure_sdk_auth_failed",
                f"Azure SDK authentication failed ({type(exc).__name__}).",
            ) from None

        with self._lock:
            entry = self._cache.get((tenant_id, connection_id, credential_version))
            if entry is not None:
                entry.last_token_expires_at = float(tok.expires_on)

        return {
            "token": AzureToken(value=tok.token, expires_at=float(tok.expires_on)),
            "token_expires_at": datetime.fromtimestamp(float(tok.expires_on), UTC),
            "secret_expires_at": secret_expires_at,
            "token_ttl_seconds": max(0, int(float(tok.expires_on) - time.time())),
        }


_autonomous_azure_auth = AutonomousAzureAuthProvider()


def get_autonomous_azure_auth() -> AutonomousAzureAuthProvider:
    return _autonomous_azure_auth
