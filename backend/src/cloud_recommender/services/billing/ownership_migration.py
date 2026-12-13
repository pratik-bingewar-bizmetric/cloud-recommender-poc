"""Phase D2: Explicit Authorized Ownership Migration for Existing Demo Financial Records."""

from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def migrate_demo_ownership(
    db: AsyncSession,
    *,
    source_owner_key: str = "dev:local-development",
    target_owner_key: str,
    target_tid: str = "bizmetric",
    target_oid: str = "admin",
) -> dict[str, Any]:
    """Rebind authorized demo records from local dev identity to designated app user.

    Preserves account, subscription, and workspace isolation; never introduces global fallbacks.
    """
    if not target_owner_key or target_owner_key == source_owner_key:
        return {"migrated": False, "reason": "Target owner_key matches source or is empty."}

    updated_counts: dict[str, int] = {}
    for table in (
        "azure_provider_billing_services",
        "azure_token_telemetry",
        "azure_billing_snapshots",
        "azure_billing_sync_states",
        "aws_ai_billing_snapshots",
        "aws_ai_billing_query_periods",
        "aws_ai_metric_queries",
        "aws_ai_metric_datapoints",
        "aws_bedrock_invocation_records",
        "aws_ai_recommendation_sets",
        "aws_observability_metric_points",
    ):
        try:
            res = await db.execute(
                text(
                    f"UPDATE {table} SET owner_key = :target "
                    f"WHERE owner_key = :source"
                ),
                {"target": target_owner_key, "source": source_owner_key},
            )
            updated_counts[table] = int(getattr(res, "rowcount", 0) or 0)
        except Exception:
            # Table may not exist in minimal unit-test schemas; skip safely
            updated_counts[table] = 0

    try:
        conn_res = await db.execute(
            text(
                "UPDATE cloud_connections SET owner_tid = :tid, owner_oid = :oid "
                "WHERE (owner_tid = 'dev' AND owner_oid = 'local-development') "
                "OR (owner_tid = 'org:bizmetric' AND owner_oid = 'user:admin')"
            ),
            {"tid": target_tid, "oid": target_oid},
        )
        updated_counts["cloud_connections"] = int(getattr(conn_res, "rowcount", 0) or 0)
    except Exception:
        updated_counts["cloud_connections"] = 0

    await db.commit()
    return {
        "migrated": True,
        "source_owner_key": source_owner_key,
        "target_owner_key": target_owner_key,
        "updated_counts": updated_counts,
    }
