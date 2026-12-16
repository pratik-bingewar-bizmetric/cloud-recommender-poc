"""Tenant scope & connection authorization helper for FinOps endpoints (Phase 05.1-G).

Enforces:
- Server-side tenant/owner authorization for connections and workspaces
- Non-disclosing 404 for cross-tenant connection access
- Transaction-local PostgreSQL RLS context (via ``set_tenant_context``)
"""

from __future__ import annotations

import uuid

from fastapi import Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.api.connection_deps import get_connection_manager
from cloud_recommender.core.auth import AuthenticatedUser, get_current_user, owner_key_for
from cloud_recommender.db.session import get_db_session, set_tenant_context
from cloud_recommender.services.connections.connection_manager import ConnectionManager


def _is_uuid(val: str) -> bool:
    try:
        uuid.UUID(val)
        return True
    except (ValueError, TypeError):
        return False


async def enforce_finops_tenant_scope(
    connection_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
    manager: ConnectionManager = Depends(get_connection_manager),
    session: AsyncSession = Depends(get_db_session),
) -> str:
    """Validate caller ownership of ``connection_id`` and bind PostgreSQL RLS tenant context.

    Returns the validated ``owner_key`` (tenant identifier).
    """
    owner_key = owner_key_for(user)
    await set_tenant_context(session, owner_key)

    clean_id = (connection_id or "").strip()
    if _is_uuid(clean_id):
        record = await manager._repo.get(owner_key, clean_id)
        if not record and owner_key != "organization":
            record = await manager._repo.get("organization", clean_id)
        if not record or (record.owner_key != owner_key and record.owner_key != "organization"):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error_code": "CONNECTION_NOT_FOUND",
                    "message": f"Connection '{clean_id}' not found.",
                },
            )
    return owner_key
