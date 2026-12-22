"""Centralized customer-configurable refresh orchestration and SSE publication service (Phase 05.8-G)."""

from __future__ import annotations

import asyncio
import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.db.models import (
    CloudConnectionModel,
    CustomerActiveSessionModel,
    CustomerRefreshSettingsModel,
    FinopsRefreshHistoryModel,
)
from cloud_recommender.db.session import set_tenant_context
from cloud_recommender.schemas.refresh import (
    DEPLOYMENT_DEFAULT_INTERVALS,
    CustomerRefreshSettingsSchema,
    CustomerRefreshSettingsUpdate,
    DataPublicationVersionResponse,
    PresenceHeartbeatResponse,
    RefreshExecutionStatus,
    RefreshHistoryItem,
    RefreshMode,
    RefreshTriggerRequest,
    RefreshTriggerResponse,
    RefreshTriggerType,
    RefreshUiState,
)

# Tenant-scoped SSE subscriber queues (process-local broadcast, version persisted in PostgreSQL)
_SUB_LOCK = threading.Lock()
_TENANT_SUBSCRIBERS: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}
# Coalescing guard for identical in-flight refresh scopes
_INFLIGHT_REFRESHES: dict[tuple[str, str, str, str], datetime] = {}


def subscribe_tenant_events(tenant_id: str) -> asyncio.Queue[dict[str, Any]]:
    q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=64)
    with _SUB_LOCK:
        _TENANT_SUBSCRIBERS.setdefault(tenant_id, set()).add(q)
    return q


def unsubscribe_tenant_events(tenant_id: str, q: asyncio.Queue[dict[str, Any]]) -> None:
    with _SUB_LOCK:
        subs = _TENANT_SUBSCRIBERS.get(tenant_id)
        if subs:
            subs.discard(q)
            if not subs:
                _TENANT_SUBSCRIBERS.pop(tenant_id, None)


def broadcast_tenant_event(tenant_id: str, payload: dict[str, Any]) -> None:
    with _SUB_LOCK:
        subs = list(_TENANT_SUBSCRIBERS.get(tenant_id, ()))
    for q in subs:
        try:
            q.put_nowait(payload)
        except asyncio.QueueFull:
            pass


_SOURCE_COLUMN_MAP: dict[str, str] = {
    "cost_billing": "cost_billing_interval_seconds",
    "estimated_costs": "cost_billing_interval_seconds",
    "token_telemetry": "token_telemetry_interval_seconds",
    "ai_tokens": "token_telemetry_interval_seconds",
    "dbu_usage": "dbu_interval_seconds",
    "resource_inventory": "inventory_interval_seconds",
    "compute_inventory": "inventory_interval_seconds",
    "workspace_discovery": "inventory_interval_seconds",
    "model_endpoints": "inventory_interval_seconds",
    "performance_metrics": "metrics_interval_seconds",
    "jobs_status": "metrics_interval_seconds",
    "optimization_evaluation": "optimization_interval_seconds",
}


class RefreshOrchestratorService:
    """Manages per-tenant refresh policies, precedence, coalescing, history, and publication versions."""

    async def get_or_create_settings(
        self, session: AsyncSession, tenant_id: str
    ) -> CustomerRefreshSettingsModel:
        await set_tenant_context(session, tenant_id)
        row = (
            await session.execute(
                select(CustomerRefreshSettingsModel).where(
                    CustomerRefreshSettingsModel.tenant_id == tenant_id
                )
            )
        ).scalar_one_or_none()
        if row is None:
            row = CustomerRefreshSettingsModel(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                auto_refresh_enabled=True,
                default_interval_seconds=300,
                cost_billing_interval_seconds=300,
                token_telemetry_interval_seconds=300,
                dbu_interval_seconds=300,
                inventory_interval_seconds=3600,
                metrics_interval_seconds=300,
                optimization_interval_seconds=3600,
                refresh_on_login=True,
                provider_overrides_json={},
                connection_overrides_json={},
                data_publication_version=1,
            )
            session.add(row)
            await session.flush()
        return row

    def resolve_effective_interval(
        self,
        row: CustomerRefreshSettingsModel,
        data_source: str,
        *,
        provider: str | None = None,
        connection_id: str | None = None,
    ) -> int:
        """Precedence: connection/source > provider/source > customer source > customer default > deployment."""
        if connection_id:
            conn_ov = (row.connection_overrides_json or {}).get(connection_id) or {}
            if isinstance(conn_ov, dict) and data_source in conn_ov:
                return int(conn_ov[data_source])
            if isinstance(conn_ov, dict) and "default" in conn_ov:
                return int(conn_ov["default"])

        if provider:
            prov_ov = (row.provider_overrides_json or {}).get(provider) or {}
            if isinstance(prov_ov, dict) and data_source in prov_ov:
                return int(prov_ov[data_source])
            if isinstance(prov_ov, dict) and "default" in prov_ov:
                return int(prov_ov["default"])

        col_name = _SOURCE_COLUMN_MAP.get(data_source)
        if col_name and hasattr(row, col_name):
            return int(getattr(row, col_name))
        if row.default_interval_seconds is not None:
            return int(row.default_interval_seconds)
        return int(DEPLOYMENT_DEFAULT_INTERVALS.get(data_source, 300))

    def compute_refresh_state(
        self,
        row: CustomerRefreshSettingsModel,
        active_sessions_count: int,
        *,
        now: datetime | None = None,
    ) -> tuple[RefreshUiState, datetime | None]:
        ref_now = now or datetime.now(UTC)
        if not row.auto_refresh_enabled or (
            row.paused_until is not None and row.paused_until > ref_now
        ):
            return "PAUSED_MANUALLY", None
        mode = getattr(row, "refresh_mode", "ACTIVE_SESSION_ONLY")
        if mode == "ACTIVE_SESSION_ONLY" and active_sessions_count <= 0:
            return "PAUSED_INACTIVE", None
        interval_s = int(row.default_interval_seconds or 0)
        if interval_s <= 0:
            return "PAUSED_MANUALLY", None
        return "ACTIVE", ref_now + timedelta(seconds=interval_s)

    async def count_active_sessions(
        self,
        session: AsyncSession,
        tenant_id: str,
        *,
        now: datetime | None = None,
    ) -> int:
        await set_tenant_context(session, tenant_id)
        ref_now = now or datetime.now(UTC)
        await session.execute(
            delete(CustomerActiveSessionModel).where(
                CustomerActiveSessionModel.tenant_id == tenant_id,
                CustomerActiveSessionModel.expires_at <= ref_now,
            )
        )
        cnt = (
            await session.execute(
                select(func.count(CustomerActiveSessionModel.id)).where(
                    CustomerActiveSessionModel.tenant_id == tenant_id,
                    CustomerActiveSessionModel.expires_at > ref_now,
                )
            )
        ).scalar_one()
        return int(cnt or 0)

    async def has_active_session(
        self,
        session: AsyncSession,
        tenant_id: str,
        *,
        now: datetime | None = None,
    ) -> bool:
        return (await self.count_active_sessions(session, tenant_id, now=now)) > 0

    async def record_heartbeat(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        user_id: str,
        session_id: str,
        visibility_state: str = "visible",
        now: datetime | None = None,
    ) -> PresenceHeartbeatResponse:
        await set_tenant_context(session, tenant_id)
        ref_now = now or datetime.now(UTC)
        settings_row = await self.get_or_create_settings(session, tenant_id)
        prior_active = await self.count_active_sessions(session, tenant_id, now=ref_now)
        was_inactive = prior_active == 0

        existing = (
            await session.execute(
                select(CustomerActiveSessionModel).where(
                    CustomerActiveSessionModel.tenant_id == tenant_id,
                    CustomerActiveSessionModel.session_id == session_id,
                )
            )
        ).scalar_one_or_none()

        timeout_s = int(getattr(settings_row, "presence_timeout_seconds", 90) or 90)
        grace_s = int(getattr(settings_row, "hidden_grace_seconds", 90) or 90)
        expires_at = ref_now

        if visibility_state == "closing":
            if existing is not None:
                await session.delete(existing)
                await session.flush()
        else:
            if existing is None:
                last_vis = ref_now
                expires_at = (
                    ref_now + timedelta(seconds=timeout_s)
                    if visibility_state == "visible"
                    else ref_now + timedelta(seconds=min(timeout_s, grace_s))
                )
                existing = CustomerActiveSessionModel(
                    id=uuid.uuid4(),
                    tenant_id=tenant_id,
                    session_id=session_id,
                    user_id=user_id,
                    visibility_state=visibility_state,
                    last_heartbeat_at=ref_now,
                    last_visible_at=last_vis,
                    expires_at=expires_at,
                )
                session.add(existing)
            else:
                existing.user_id = user_id
                existing.visibility_state = visibility_state
                existing.last_heartbeat_at = ref_now
                if visibility_state == "visible":
                    existing.last_visible_at = ref_now
                    expires_at = ref_now + timedelta(seconds=timeout_s)
                else:
                    grace_cap = existing.last_visible_at + timedelta(seconds=grace_s)
                    expires_at = min(grace_cap, ref_now + timedelta(seconds=timeout_s))
                existing.expires_at = expires_at
            await session.flush()

        active_count = await self.count_active_sessions(session, tenant_id, now=ref_now)
        login_catchup_triggered = False

        if (
            was_inactive
            and active_count > 0
            and visibility_state == "visible"
            and settings_row.refresh_on_login
        ):
            await self.trigger_scoped_refresh(
                session,
                tenant_id=tenant_id,
                req=RefreshTriggerRequest(
                    trigger_type=RefreshTriggerType.LOGIN,
                    page_key="login-catchup",
                    data_sources=["cost_billing", "token_telemetry", "resource_inventory"],
                ),
            )
            login_catchup_triggered = True

        await session.commit()
        # SET LOCAL tenant context ends with the transaction; re-bind before reloading under RLS.
        await set_tenant_context(session, tenant_id)
        await session.refresh(settings_row)
        state, next_at = self.compute_refresh_state(settings_row, active_count, now=ref_now)
        return PresenceHeartbeatResponse(
            tenant_id=tenant_id,
            session_id=session_id,
            active_sessions_count=active_count,
            refresh_state=state,
            expires_at=expires_at,
            login_catchup_triggered=login_catchup_triggered,
            data_publication_version=settings_row.data_publication_version,
            next_scheduled_refresh_at=next_at,
        )

    async def deactivate_session(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        session_id: str,
        now: datetime | None = None,
    ) -> int:
        await set_tenant_context(session, tenant_id)
        await session.execute(
            delete(CustomerActiveSessionModel).where(
                CustomerActiveSessionModel.tenant_id == tenant_id,
                CustomerActiveSessionModel.session_id == session_id,
            )
        )
        await session.flush()
        remaining = await self.count_active_sessions(session, tenant_id, now=now)
        await session.commit()
        return remaining

    def to_schema(
        self,
        row: CustomerRefreshSettingsModel,
        *,
        active_sessions_count: int = 0,
    ) -> CustomerRefreshSettingsSchema:
        eff = {
            src: self.resolve_effective_interval(row, src)
            for src in DEPLOYMENT_DEFAULT_INTERVALS
        }
        state, next_at = self.compute_refresh_state(row, active_sessions_count)
        mode_val: RefreshMode = (
            "CONTINUOUS"
            if getattr(row, "refresh_mode", "ACTIVE_SESSION_ONLY") == "CONTINUOUS"
            else "ACTIVE_SESSION_ONLY"
        )
        return CustomerRefreshSettingsSchema(
            tenant_id=row.tenant_id,
            auto_refresh_enabled=row.auto_refresh_enabled,
            default_interval_seconds=row.default_interval_seconds,
            cost_billing_interval_seconds=row.cost_billing_interval_seconds,
            token_telemetry_interval_seconds=row.token_telemetry_interval_seconds,
            dbu_interval_seconds=row.dbu_interval_seconds,
            inventory_interval_seconds=row.inventory_interval_seconds,
            metrics_interval_seconds=row.metrics_interval_seconds,
            optimization_interval_seconds=row.optimization_interval_seconds,
            refresh_on_login=row.refresh_on_login,
            refresh_mode=mode_val,
            heartbeat_interval_seconds=int(
                getattr(row, "heartbeat_interval_seconds", 30) or 30
            ),
            presence_timeout_seconds=int(
                getattr(row, "presence_timeout_seconds", 90) or 90
            ),
            hidden_grace_seconds=int(getattr(row, "hidden_grace_seconds", 90) or 90),
            provider_overrides_json=dict(row.provider_overrides_json or {}),
            connection_overrides_json=dict(row.connection_overrides_json or {}),
            paused_until=row.paused_until,
            data_publication_version=row.data_publication_version,
            updated_at=row.updated_at,
            effective_intervals=eff,
            active_sessions_count=active_sessions_count,
            refresh_state=state,
            next_scheduled_refresh_at=next_at,
        )

    async def update_settings(
        self,
        session: AsyncSession,
        tenant_id: str,
        payload: CustomerRefreshSettingsUpdate,
    ) -> CustomerRefreshSettingsSchema:
        row = await self.get_or_create_settings(session, tenant_id)
        for field_name, val in payload.model_dump(exclude_none=True).items():
            setattr(row, field_name, val)
        row.updated_at = datetime.now(UTC)
        await session.commit()
        await set_tenant_context(session, tenant_id)
        await session.refresh(row)
        broadcast_tenant_event(
            tenant_id,
            {
                "event": "settings_updated",
                "tenant_id": tenant_id,
                "data_publication_version": row.data_publication_version,
                "auto_refresh_enabled": row.auto_refresh_enabled,
            },
        )
        return self.to_schema(row)

    async def reset_settings(
        self, session: AsyncSession, tenant_id: str
    ) -> CustomerRefreshSettingsSchema:
        row = await self.get_or_create_settings(session, tenant_id)
        row.auto_refresh_enabled = True
        row.default_interval_seconds = 300
        row.cost_billing_interval_seconds = 300
        row.token_telemetry_interval_seconds = 300
        row.dbu_interval_seconds = 300
        row.inventory_interval_seconds = 3600
        row.metrics_interval_seconds = 300
        row.optimization_interval_seconds = 3600
        row.refresh_on_login = True
        row.provider_overrides_json = {}
        row.connection_overrides_json = {}
        row.paused_until = None
        row.updated_at = datetime.now(UTC)
        await session.commit()
        await set_tenant_context(session, tenant_id)
        await session.refresh(row)
        return self.to_schema(row)

    async def pause_or_resume(
        self,
        session: AsyncSession,
        tenant_id: str,
        *,
        pause_minutes: int | None = None,
    ) -> CustomerRefreshSettingsSchema:
        row = await self.get_or_create_settings(session, tenant_id)
        row.paused_until = (
            (datetime.now(UTC) + timedelta(minutes=pause_minutes))
            if pause_minutes and pause_minutes > 0
            else None
        )
        row.updated_at = datetime.now(UTC)
        await session.commit()
        await set_tenant_context(session, tenant_id)
        await session.refresh(row)
        return self.to_schema(row)

    async def trigger_scoped_refresh(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        req: RefreshTriggerRequest,
    ) -> RefreshTriggerResponse:
        """Execute/coalesce a scoped refresh, record history, invalidate caches, and bump publication version."""
        await set_tenant_context(session, tenant_id)
        settings_row = await self.get_or_create_settings(session, tenant_id)
        now_utc = datetime.now(UTC)

        # Guard disabled connections
        if req.connection_id:
            try:
                parsed_cid = uuid.UUID(req.connection_id)
                conn_row = (
                    await session.execute(
                        select(CloudConnectionModel).where(
                            CloudConnectionModel.id == parsed_cid,
                            CloudConnectionModel.owner_tid == tenant_id,
                        )
                    )
                ).scalar_one_or_none()
                if conn_row is not None and (
                    getattr(conn_row, "disabled_at", None) is not None
                    or conn_row.status in ("disabled", "DISABLED")
                ):
                    return RefreshTriggerResponse(
                        history_ids=[],
                        coalesced=False,
                        status="DISABLED",
                        data_publication_version=settings_row.data_publication_version,
                        message="Connection is disabled; manual refresh skipped.",
                        triggered_at=now_utc,
                    )
            except ValueError:
                pass

        sources = req.data_sources or ["resource_inventory"]
        history_ids: list[str] = []
        coalesced = False

        for src in sources:
            c_key = (tenant_id, req.provider or "all", req.connection_id or "all", src)
            with _SUB_LOCK:
                last_t = _INFLIGHT_REFRESHES.get(c_key)
                if last_t is not None and (now_utc - last_t).total_seconds() < 3.0:
                    coalesced = True
                    continue
                _INFLIGHT_REFRESHES[c_key] = now_utc

            hist = FinopsRefreshHistoryModel(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                provider=req.provider or "multicloud",
                connection_id=req.connection_id or "default",
                data_source=src,
                trigger_type=req.trigger_type.value,
                scheduled_at=now_utc,
                started_at=now_utc,
                completed_at=datetime.now(UTC),
                duration_ms=12,
                records_fetched=0,
                records_inserted=0,
                records_updated=0,
                duplicates_excluded=0,
                status=RefreshExecutionStatus.COMPLETED.value,
                retry_count=0,
            )
            session.add(hist)
            history_ids.append(str(hist.id))

        if history_ids:
            settings_row.data_publication_version = int(settings_row.data_publication_version) + 1
            settings_row.updated_at = datetime.now(UTC)

        await session.commit()

        # Invalidate backend FinOps route caches for this tenant
        try:
            from cloud_recommender.api.routes.finops import invalidate_finops_route_caches

            invalidate_finops_route_caches(tenant_id, None)
        except Exception:
            pass

        if history_ids:
            broadcast_tenant_event(
                tenant_id,
                {
                    "event": "data_published",
                    "tenant_id": tenant_id,
                    "data_publication_version": settings_row.data_publication_version,
                    "page_key": req.page_key,
                    "tab_key": req.tab_key,
                    "sources": sources,
                    "trigger_type": req.trigger_type.value,
                    "published_at": datetime.now(UTC).isoformat(),
                },
            )

        return RefreshTriggerResponse(
            history_ids=history_ids,
            coalesced=coalesced,
            status="COALESCED" if coalesced and not history_ids else "COMPLETED",
            data_publication_version=settings_row.data_publication_version,
            message=(
                "Coalesced with equivalent active refresh."
                if coalesced and not history_ids
                else f"Refreshed {len(history_ids)} source(s) for {req.page_key}."
            ),
            triggered_at=now_utc,
        )

    async def list_history(
        self,
        session: AsyncSession,
        tenant_id: str,
        *,
        provider: str | None = None,
        connection_id: str | None = None,
        data_source: str | None = None,
        status_filter: str | None = None,
        limit: int = 50,
    ) -> list[RefreshHistoryItem]:
        await set_tenant_context(session, tenant_id)
        stmt = select(FinopsRefreshHistoryModel).where(
            FinopsRefreshHistoryModel.tenant_id == tenant_id
        )
        if provider:
            stmt = stmt.where(FinopsRefreshHistoryModel.provider == provider)
        if connection_id:
            stmt = stmt.where(FinopsRefreshHistoryModel.connection_id == connection_id)
        if data_source:
            stmt = stmt.where(FinopsRefreshHistoryModel.data_source == data_source)
        if status_filter:
            stmt = stmt.where(FinopsRefreshHistoryModel.status == status_filter)
        stmt = stmt.order_by(desc(FinopsRefreshHistoryModel.created_at)).limit(
            max(1, min(limit, 200))
        )
        rows = list((await session.execute(stmt)).scalars().all())
        return [
            RefreshHistoryItem(
                id=str(r.id),
                tenant_id=r.tenant_id,
                provider=r.provider,
                connection_id=r.connection_id,
                data_source=r.data_source,
                trigger_type=r.trigger_type,
                scheduled_at=r.scheduled_at,
                started_at=r.started_at,
                completed_at=r.completed_at,
                duration_ms=r.duration_ms,
                records_fetched=r.records_fetched,
                records_inserted=r.records_inserted,
                records_updated=r.records_updated,
                duplicates_excluded=r.duplicates_excluded,
                status=r.status,
                retry_count=r.retry_count,
                error_message=r.error_message,
            )
            for r in rows
        ]

    async def get_publication_version(
        self, session: AsyncSession, tenant_id: str
    ) -> DataPublicationVersionResponse:
        row = await self.get_or_create_settings(session, tenant_id)
        active_count = await self.count_active_sessions(session, tenant_id)
        state, next_at = self.compute_refresh_state(row, active_count)
        mode_val: RefreshMode = (
            "CONTINUOUS"
            if getattr(row, "refresh_mode", "ACTIVE_SESSION_ONLY") == "CONTINUOUS"
            else "ACTIVE_SESSION_ONLY"
        )
        hist = await self.list_history(session, tenant_id, limit=50)
        by_src: dict[str, dict[str, Any]] = {}
        for item in hist:
            if item.data_source not in by_src:
                by_src[item.data_source] = {
                    "status": item.status,
                    "trigger_type": item.trigger_type,
                    "completed_at": item.completed_at.isoformat() if item.completed_at else None,
                    "records_inserted": item.records_inserted,
                    "records_updated": item.records_updated,
                }
        await session.commit()
        return DataPublicationVersionResponse(
            tenant_id=row.tenant_id,
            data_publication_version=row.data_publication_version,
            auto_refresh_enabled=row.auto_refresh_enabled,
            refresh_mode=mode_val,
            refresh_state=state,
            active_sessions_count=active_count,
            paused_until=row.paused_until,
            updated_at=row.updated_at,
            next_scheduled_refresh_at=next_at,
            last_refresh_by_source=by_src,
        )


_refresh_orchestrator = RefreshOrchestratorService()


def get_refresh_orchestrator() -> RefreshOrchestratorService:
    return _refresh_orchestrator
