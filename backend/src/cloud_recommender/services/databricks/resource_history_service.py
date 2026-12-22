"""SCD Type-2 Resource Version History & Safe Deletion Service (Phase 05.2).

Implements Architecture v4 invariants:
- F07: Non-overlapping SCD Type-2 resource version history (``valid_from``, ``valid_to``)
  using ``FinopsResourceHistoryModel``.
- F20: Safe deletion detection: resources are marked ``SUSPECTED_MISSING`` and then
  ``CONFIRMED_DELETED`` ONLY after complete paginated scans. Failed or partial scans
  NEVER trigger missing/deletion transitions.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.db.models import FinopsResourceHistoryModel
from cloud_recommender.db.session import set_tenant_context


@dataclass(frozen=True)
class ResourceSnapshot:
    """Observed state of a cloud/Databricks resource during an inventory scan."""

    provider: str
    account_id: str
    region: str
    workspace_id: str
    native_resource_id: str
    resource_type: str
    state: str
    metadata_json: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ResourceReconcileResult:
    """Summary of SCD Type-2 transitions performed during a scan reconciliation."""

    scan_id: str
    is_complete_scan: bool
    created_versions: int
    closed_versions: int
    unchanged_count: int
    suspected_missing_count: int
    confirmed_deleted_count: int


def _resource_key(
    *,
    region: str,
    native_resource_id: str,
    resource_type: str,
) -> tuple[str, str, str]:
    return (region, native_resource_id, resource_type)


def _strip_internal_meta(meta: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in meta.items() if not k.startswith("_")}


class ResourceHistoryService:
    """Manages SCD Type-2 resource history and partial-scan-safe deletion detection."""

    def __init__(self, *, confirm_after_missing_scans: int = 2) -> None:
        if confirm_after_missing_scans < 1:
            raise ValueError("confirm_after_missing_scans must be >= 1")
        self.confirm_after_missing_scans = confirm_after_missing_scans

    async def reconcile_scan(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        provider: str,
        account_id: str,
        workspace_id: str,
        snapshots: Sequence[ResourceSnapshot],
        scan_id: str,
        is_complete_scan: bool,
        observed_at: datetime | None = None,
    ) -> ResourceReconcileResult:
        """Reconcile observed resource snapshots into non-overlapping SCD Type-2 rows.

        When ``is_complete_scan`` is False (e.g., interrupted pagination or API error),
        observed snapshots may still be recorded/updated, but missing resources are
        NEVER transitioned to ``SUSPECTED_MISSING`` or ``CONFIRMED_DELETED``.
        """
        await set_tenant_context(session, tenant_id)
        ref_now = observed_at or datetime.now(UTC)

        open_stmt = (
            select(FinopsResourceHistoryModel)
            .where(
                FinopsResourceHistoryModel.tenant_id == tenant_id,
                FinopsResourceHistoryModel.provider == provider,
                FinopsResourceHistoryModel.account_id == account_id,
                FinopsResourceHistoryModel.workspace_id == workspace_id,
                FinopsResourceHistoryModel.valid_to.is_(None),
            )
            .with_for_update()
        )
        open_rows = list((await session.execute(open_stmt)).scalars().all())
        open_by_key: dict[tuple[str, str, str], FinopsResourceHistoryModel] = {
            _resource_key(
                region=row.region,
                native_resource_id=row.native_resource_id,
                resource_type=row.resource_type,
            ): row
            for row in open_rows
        }

        created_versions = 0
        closed_versions = 0
        unchanged_count = 0
        suspected_missing_count = 0
        confirmed_deleted_count = 0
        seen_keys: set[tuple[str, str, str]] = set()

        for snap in snapshots:
            key = _resource_key(
                region=snap.region,
                native_resource_id=snap.native_resource_id,
                resource_type=snap.resource_type,
            )
            seen_keys.add(key)
            existing = open_by_key.get(key)
            clean_meta = _strip_internal_meta(dict(snap.metadata_json))

            if existing is None:
                session.add(
                    FinopsResourceHistoryModel(
                        tenant_id=tenant_id,
                        provider=provider,
                        account_id=account_id,
                        region=snap.region,
                        workspace_id=workspace_id,
                        native_resource_id=snap.native_resource_id,
                        resource_type=snap.resource_type,
                        valid_from=ref_now,
                        valid_to=None,
                        state=snap.state,
                        deletion_status="ACTIVE",
                        last_complete_scan_id=scan_id if is_complete_scan else None,
                        metadata_json=clean_meta,
                    )
                )
                created_versions += 1
                continue

            existing_clean_meta = _strip_internal_meta(dict(existing.metadata_json or {}))
            changed = (
                existing.state != snap.state
                or existing.deletion_status != "ACTIVE"
                or existing_clean_meta != clean_meta
            )

            if changed:
                existing.valid_to = ref_now
                closed_versions += 1
                session.add(
                    FinopsResourceHistoryModel(
                        tenant_id=tenant_id,
                        provider=provider,
                        account_id=account_id,
                        region=snap.region,
                        workspace_id=workspace_id,
                        native_resource_id=snap.native_resource_id,
                        resource_type=snap.resource_type,
                        valid_from=ref_now,
                        valid_to=None,
                        state=snap.state,
                        deletion_status="ACTIVE",
                        last_complete_scan_id=(
                            scan_id if is_complete_scan else existing.last_complete_scan_id
                        ),
                        metadata_json=clean_meta,
                    )
                )
                created_versions += 1
            else:
                if is_complete_scan:
                    existing.last_complete_scan_id = scan_id
                unchanged_count += 1

        # Safe deletion detection: ONLY when the paginated scan completed in full.
        if is_complete_scan:
            for key, row in open_by_key.items():
                if key in seen_keys:
                    continue
                if row.deletion_status == "CONFIRMED_DELETED":
                    continue

                prev_meta = dict(row.metadata_json or {})
                prev_missing = int(prev_meta.get("_missing_scans", 0))
                next_missing = prev_missing + 1
                next_meta = {**prev_meta, "_missing_scans": next_missing}

                if next_missing >= self.confirm_after_missing_scans:
                    next_status = "CONFIRMED_DELETED"
                    next_state = "DELETED"
                    confirmed_deleted_count += 1
                else:
                    next_status = "SUSPECTED_MISSING"
                    next_state = row.state
                    suspected_missing_count += 1

                row.valid_to = ref_now
                closed_versions += 1
                session.add(
                    FinopsResourceHistoryModel(
                        tenant_id=tenant_id,
                        provider=provider,
                        account_id=account_id,
                        region=row.region,
                        workspace_id=workspace_id,
                        native_resource_id=row.native_resource_id,
                        resource_type=row.resource_type,
                        valid_from=ref_now,
                        valid_to=None,
                        state=next_state,
                        deletion_status=next_status,
                        last_complete_scan_id=scan_id,
                        metadata_json=next_meta,
                    )
                )
                created_versions += 1

        await session.flush()
        return ResourceReconcileResult(
            scan_id=scan_id,
            is_complete_scan=is_complete_scan,
            created_versions=created_versions,
            closed_versions=closed_versions,
            unchanged_count=unchanged_count,
            suspected_missing_count=suspected_missing_count,
            confirmed_deleted_count=confirmed_deleted_count,
        )

    async def get_resource_versions(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        native_resource_id: str,
        workspace_id: str | None = None,
    ) -> list[FinopsResourceHistoryModel]:
        """Return chronological SCD Type-2 version history for a resource."""
        await set_tenant_context(session, tenant_id)
        stmt = select(FinopsResourceHistoryModel).where(
            FinopsResourceHistoryModel.tenant_id == tenant_id,
            FinopsResourceHistoryModel.native_resource_id == native_resource_id,
        )
        if workspace_id is not None:
            stmt = stmt.where(FinopsResourceHistoryModel.workspace_id == workspace_id)
        stmt = stmt.order_by(FinopsResourceHistoryModel.valid_from.asc())
        return list((await session.execute(stmt)).scalars().all())

    async def get_current_resources(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        workspace_id: str | None = None,
        include_deleted: bool = False,
    ) -> list[FinopsResourceHistoryModel]:
        """Return currently open (``valid_to IS NULL``) resource versions."""
        await set_tenant_context(session, tenant_id)
        stmt = select(FinopsResourceHistoryModel).where(
            FinopsResourceHistoryModel.tenant_id == tenant_id,
            FinopsResourceHistoryModel.valid_to.is_(None),
        )
        if workspace_id is not None:
            stmt = stmt.where(FinopsResourceHistoryModel.workspace_id == workspace_id)
        if not include_deleted:
            stmt = stmt.where(FinopsResourceHistoryModel.deletion_status != "CONFIRMED_DELETED")
        stmt = stmt.order_by(FinopsResourceHistoryModel.native_resource_id.asc())
        return list((await session.execute(stmt)).scalars().all())
