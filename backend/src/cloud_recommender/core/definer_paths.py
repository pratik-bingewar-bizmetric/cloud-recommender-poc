"""Detect the Phase 05.8-H.2 SECURITY DEFINER paths (migration 2026_12_17_0033).

On a schema at 0033 the six pre-auth / cross-tenant tables are tenant-RLS protected and MUST be
reached through their narrow definer functions. On an older schema (for example a developer
database that has not been migrated) those tables have no RLS yet and the direct ORM path is the
equivalent behaviour. The check is per transaction and reads only the catalog.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def is_postgres(session: AsyncSession) -> bool:
    bind = session.get_bind()
    return getattr(getattr(bind, "dialect", None), "name", "") == "postgresql"


async def definer_function_available(session: AsyncSession, signature: str) -> bool:
    """True when ``public.<signature>`` exists (PostgreSQL only), e.g. ``f(text)``."""
    if not is_postgres(session):
        return False
    found = (
        await session.execute(
            text("SELECT to_regprocedure(:sig) IS NOT NULL"), {"sig": f"public.{signature}"}
        )
    ).scalar()
    return bool(found)
