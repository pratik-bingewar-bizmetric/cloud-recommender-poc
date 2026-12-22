"""SecretStore abstraction for cloud connection credentials (C1).

Supports:
- Production: Azure Key Vault-backed envelope encryption (fails closed if unavailable).
- Local development: Protected local key-ring + AES-GCM ciphertext storage.
- Session-only: Ephemeral in-memory store with TTL (never persisted to PostgreSQL or disk).
"""

from __future__ import annotations

import time
from typing import Any, Protocol

from cloud_recommender.core.config import Settings
from cloud_recommender.core.secret_vault import (
    CredentialCipher,
    SecretUnavailableError,
    build_cipher,
)


class SecretStore(Protocol):
    """Abstract secret storage contract for connection credentials."""

    def encrypt_secret(
        self, plaintext: str, connection_id: str, owner_key: str
    ) -> tuple[bytes, str]: ...
    def decrypt_secret(
        self, ciphertext: bytes, kid: str, connection_id: str, owner_key: str
    ) -> str: ...


class VaultBackedSecretStore:
    """Uses Azure Key Vault in production (`keyvault`) or protected local keyring in dev."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        if (settings.app_env or "").strip().lower() in ("production", "prod"):
            if settings.connection_key_provider != "keyvault" or not settings.key_vault_url:
                raise SecretUnavailableError(
                    "Production requires Azure Key Vault (CONNECTION_KEY_PROVIDER=keyvault and KEY_VAULT_URL)."
                )
        self._cipher: CredentialCipher = build_cipher(settings)

    def encrypt_secret(
        self, plaintext: str, connection_id: str, owner_key: str
    ) -> tuple[bytes, str]:
        return self._cipher.encrypt(plaintext, connection_id, owner_key)

    def decrypt_secret(
        self, ciphertext: bytes, kid: str, connection_id: str, owner_key: str
    ) -> str:
        return self._cipher.decrypt(ciphertext, kid, connection_id, owner_key)


class SessionOnlySecretStore:
    """Ephemeral in-memory store for session-only connections (never persisted to DB)."""

    def __init__(self, ttl_seconds: int = 28800) -> None:
        self._ttl_seconds = ttl_seconds
        self._store: dict[tuple[str, str], tuple[str, float, dict[str, Any]]] = {}

    def put(
        self,
        owner_key: str,
        connection_id: str,
        secret_json: str,
        metadata: dict[str, Any],
    ) -> None:
        self._store[(owner_key, connection_id)] = (
            secret_json,
            time.monotonic() + self._ttl_seconds,
            metadata,
        )

    def get(self, owner_key: str, connection_id: str) -> tuple[str, dict[str, Any]] | None:
        entry = self._store.get((owner_key, connection_id))
        if not entry:
            return None
        secret_json, exp, meta = entry
        if time.monotonic() > exp:
            self._store.pop((owner_key, connection_id), None)
            return None
        return secret_json, meta

    def list_metadata(self, owner_key: str) -> list[dict[str, Any]]:
        now = time.monotonic()
        out: list[dict[str, Any]] = []
        expired: list[tuple[str, str]] = []
        for (ok, cid), (_, exp, meta) in self._store.items():
            if now > exp:
                expired.append((ok, cid))
            elif ok == owner_key:
                out.append(meta)
        for k in expired:
            self._store.pop(k, None)
        return out

    def delete(self, owner_key: str, connection_id: str) -> bool:
        return self._store.pop((owner_key, connection_id), None) is not None


_session_secret_store: SessionOnlySecretStore | None = None


def get_session_secret_store() -> SessionOnlySecretStore:
    global _session_secret_store
    if _session_secret_store is None:
        _session_secret_store = SessionOnlySecretStore()
    return _session_secret_store
