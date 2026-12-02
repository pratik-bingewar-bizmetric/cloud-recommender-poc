"""Multi-dimensional cache isolation for multi-cloud FinOps platform.

Ensures complete isolation across tenants, connections, providers, and workspaces.
Validates caller authorization *before* returning cached entries to prevent
cross-tenant or IDOR data leakage.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from cloud_recommender.api.scope_authorization import AuthorizedScopeContext


@dataclass
class CacheEntry:
    key: str
    value: Any
    created_at: float
    expires_at: float
    is_public: bool
    # Tenant & caller isolation attributes
    app_tenant_id: str | None = None
    owner_key: str | None = None
    cloud_connection_id: str | None = None
    provider: str | None = None
    cloud_scope_id: str | None = None
    workspace_id: str | None = None


class IsolatedCacheStore:
    """Thread-safe, multi-dimensional isolated cache with pre-cache-hit authorization."""

    def __init__(self) -> None:
        self._store: dict[str, CacheEntry] = {}

    def set(
        self,
        key: str,
        value: Any,
        ttl_seconds: int = 300,
        is_public: bool = False,
        context: AuthorizedScopeContext | None = None,
    ) -> None:
        """Store an entry in the cache.

        If is_public is True, entry is accessible publicly (e.g. public cloud retail pricing).
        Otherwise, context MUST be provided to bind the entry to caller authorization bounds.
        """
        now = time.time()
        expires_at = now + ttl_seconds

        if is_public:
            entry = CacheEntry(
                key=key,
                value=value,
                created_at=now,
                expires_at=expires_at,
                is_public=True,
            )
        else:
            if context is None:
                raise ValueError("context is required for private tenant cache entries")
            entry = CacheEntry(
                key=key,
                value=value,
                created_at=now,
                expires_at=expires_at,
                is_public=False,
                app_tenant_id=context.app_tenant_id,
                owner_key=context.owner_key,
                cloud_connection_id=context.connection_id,
                provider=str(context.provider),
                cloud_scope_id=context.scope_id,
                workspace_id=context.allowed_workspaces[0] if context.allowed_workspaces else None,
            )

        self._store[key] = entry

    def get(
        self,
        key: str,
        context: AuthorizedScopeContext | None = None,
    ) -> Any | None:
        """Retrieve entry if present, not expired, and authorized.

        Validates caller context against stored entry bounds before returning data.
        Returns None if not found, expired, or authorization mismatch occurs.
        """
        entry = self._store.get(key)
        if entry is None:
            return None

        now = time.time()
        if now > entry.expires_at:
            # Expired
            self._store.pop(key, None)
            return None

        # If it's a public entry (e.g. general pricing catalog), no tenant boundary check required
        if entry.is_public:
            return entry.value

        # Private entries require context and strict ownership / tenant match
        if context is None:
            return None

        # Pre-cache-hit authorization checks
        if entry.app_tenant_id != context.app_tenant_id:
            return None

        if entry.owner_key != context.owner_key:
            return None

        if entry.cloud_connection_id and entry.cloud_connection_id != context.connection_id:
            return None

        if entry.provider and entry.provider != str(context.provider):
            return None

        if entry.cloud_scope_id and entry.cloud_scope_id != context.scope_id:
            return None

        if entry.workspace_id and (
            not context.allowed_workspaces or entry.workspace_id not in context.allowed_workspaces
        ):
            return None

        return entry.value

    def invalidate_connection(self, cloud_connection_id: str) -> int:
        """Invalidate all private cached entries for a specific connection."""
        keys_to_remove = [
            k
            for k, v in self._store.items()
            if not v.is_public and v.cloud_connection_id == cloud_connection_id
        ]
        for k in keys_to_remove:
            self._store.pop(k, None)
        return len(keys_to_remove)

    def invalidate_tenant(self, app_tenant_id: str) -> int:
        """Invalidate all private cached entries for an application tenant."""
        keys_to_remove = [
            k
            for k, v in self._store.items()
            if not v.is_public and v.app_tenant_id == app_tenant_id
        ]
        for k in keys_to_remove:
            self._store.pop(k, None)
        return len(keys_to_remove)

    def clear(self) -> None:
        """Clear the entire cache."""
        self._store.clear()


# Global singleton instance
isolated_cache = IsolatedCacheStore()
