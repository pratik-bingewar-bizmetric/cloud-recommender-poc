"""API routes for customer-configurable refresh settings, triggers, history, and SSE events (Phase 05.8-G)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.api.connection_deps import get_connection_repository
from cloud_recommender.core.auth import (
    PROVIDER_REFRESH_ROLES,
    AuthenticatedUser,
    get_current_user,
    has_any_role,
)
from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.db.session import get_db_session
from cloud_recommender.schemas.refresh import (
    CustomerRefreshSettingsSchema,
    CustomerRefreshSettingsUpdate,
    DataPublicationVersionResponse,
    PresenceHeartbeatRequest,
    PresenceHeartbeatResponse,
    PresenceLogoutRequest,
    RefreshHistoryItem,
    RefreshTriggerRequest,
    RefreshTriggerResponse,
)
from cloud_recommender.services.refresh_orchestrator import (
    get_refresh_orchestrator,
    subscribe_tenant_events,
    unsubscribe_tenant_events,
)

router = APIRouter(prefix="/refresh", tags=["Data Refresh & Synchronization"])

CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
DbSession = Annotated[AsyncSession, Depends(get_db_session)]


def _require_tid(user: AuthenticatedUser) -> str:
    if not user.tid:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing tenant context")
    return user.tid


@router.get("/settings", response_model=CustomerRefreshSettingsSchema)
async def get_refresh_settings(user: CurrentUser, db: DbSession) -> CustomerRefreshSettingsSchema:
    svc = get_refresh_orchestrator()
    tid = _require_tid(user)
    row = await svc.get_or_create_settings(db, tid)
    active_count = await svc.count_active_sessions(db, tid)
    await db.commit()
    return svc.to_schema(row, active_sessions_count=active_count)


@router.put("/settings", response_model=CustomerRefreshSettingsSchema)
async def update_refresh_settings(
    body: CustomerRefreshSettingsUpdate,
    user: CurrentUser,
    db: DbSession,
) -> CustomerRefreshSettingsSchema:
    return await get_refresh_orchestrator().update_settings(db, _require_tid(user), body)


@router.post("/settings/reset", response_model=CustomerRefreshSettingsSchema)
async def reset_refresh_settings(user: CurrentUser, db: DbSession) -> CustomerRefreshSettingsSchema:
    return await get_refresh_orchestrator().reset_settings(db, _require_tid(user))


@router.post("/pause", response_model=CustomerRefreshSettingsSchema)
async def pause_refresh_schedule(
    user: CurrentUser,
    db: DbSession,
    minutes: int = Query(60, ge=5, le=1440),
) -> CustomerRefreshSettingsSchema:
    return await get_refresh_orchestrator().pause_or_resume(
        db, _require_tid(user), pause_minutes=minutes
    )


@router.post("/resume", response_model=CustomerRefreshSettingsSchema)
async def resume_refresh_schedule(
    user: CurrentUser, db: DbSession
) -> CustomerRefreshSettingsSchema:
    return await get_refresh_orchestrator().pause_or_resume(
        db, _require_tid(user), pause_minutes=None
    )


# Data source -> provider ingestion stream. Sources mapped to DATABRICKS_USAGE need paid SQL and
# are never enqueued from here (sql_approved is always False): they are reported as
# approval_required. Sources without a provider stream are reloaded from persisted data only.
_PROVIDER_STREAM_BY_SOURCE: dict[str, str] = {
    "token_telemetry": "ai_metrics",
    "model_endpoints": "ai_metrics",
    "jobs_status": "job_runs",
    "resource_inventory": "inventory",
    "compute_inventory": "inventory",
    "workspace_discovery": "inventory",
    "pricing_catalog": "pricing",
    "dbu_usage": "databricks_usage",
    "estimated_costs": "databricks_usage",
    "historical_reconciliation": "databricks_usage",
}


@router.post("/trigger", response_model=RefreshTriggerResponse, status_code=status.HTTP_200_OK)
async def trigger_scoped_refresh(
    body: RefreshTriggerRequest,
    user: CurrentUser,
    db: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
    repo: Annotated[Any, Depends(get_connection_repository)],
) -> RefreshTriggerResponse:
    """Manual refresh (Phase 05.8-H.2 contract).

    - ``persisted_data`` (default, any authenticated member): reload authorized persisted/derived
      data and bump the publication version. Never enqueues provider work.
    - ``provider_ingestion`` (FinOpsAnalyst or FinOpsAdmin, else 403
      ``INSUFFICIENT_ROLE_FOR_PROVIDER_REFRESH``): additionally enqueues the eligible scoped jobs
      for one authorized connection with ``sql_approved=False``.
    """
    from cloud_recommender.services.connections.authorization import (
        ConnectionPermission,
        resolve_authorized_connection,
    )

    tid = _require_tid(user)
    provider_kind = body.refresh_kind == "provider_ingestion"
    if provider_kind and not has_any_role(user, PROVIDER_REFRESH_ROLES):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error_code": "INSUFFICIENT_ROLE_FOR_PROVIDER_REFRESH",
                "message": (
                    "Refreshing provider data requires the FinOpsAnalyst or FinOpsAdmin role. "
                    "You can reload the latest stored data instead."
                ),
            },
        )
    if provider_kind and not body.connection_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error_code": "CONNECTION_SCOPE_REQUIRED",
                "message": "provider_ingestion needs the connection_id of the refreshed scope.",
            },
        )
    ctx = None
    if body.connection_id:
        ctx = await resolve_authorized_connection(
            user,
            body.connection_id,
            ConnectionPermission.OPERATE if provider_kind else ConnectionPermission.READ,
            settings=settings,
            repo=repo,
        )

    result = await get_refresh_orchestrator().trigger_scoped_refresh(db, tenant_id=tid, req=body)
    result = result.model_copy(update={"refresh_kind": body.refresh_kind})
    if not provider_kind or ctx is None or result.status == "DISABLED":
        return result

    from cloud_recommender.services.databricks.ingestion_queue_service import (
        IngestionQueueService,
        StreamType,
    )

    queue = IngestionQueueService()
    enqueued: list[str] = []
    approval_required: list[str] = []
    not_provider: list[str] = []
    seen_streams: set[str] = set()
    for src in body.data_sources or ["resource_inventory"]:
        stream_name = _PROVIDER_STREAM_BY_SOURCE.get(src)
        if stream_name is None:
            not_provider.append(src)
            continue
        if stream_name in seen_streams:
            continue
        seen_streams.add(stream_name)
        try:
            job = await queue.enqueue_or_coalesce(
                db,
                tenant_id=tid,
                connection_id=ctx.connection_id,
                workspace_id=ctx.workspace_id or ctx.connection_id,
                stream=StreamType(stream_name),
                sql_approved=False,  # paid SQL is never approved from a refresh button
            )
        except PermissionError:
            approval_required.append(src)
            continue
        enqueued.append(str(job.id))
    await db.commit()
    return result.model_copy(
        update={
            "enqueued_job_ids": enqueued,
            "approval_required_sources": approval_required,
            "not_provider_sources": not_provider,
        }
    )


@router.get("/history", response_model=list[RefreshHistoryItem])
async def get_refresh_history(
    user: CurrentUser,
    db: DbSession,
    provider: str | None = Query(None),
    connection_id: str | None = Query(None),
    data_source: str | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
) -> list[RefreshHistoryItem]:
    return await get_refresh_orchestrator().list_history(
        db,
        _require_tid(user),
        provider=provider,
        connection_id=connection_id,
        data_source=data_source,
        status_filter=status_filter,
        limit=limit,
    )


@router.get("/version", response_model=DataPublicationVersionResponse)
async def get_data_publication_version(
    user: CurrentUser, db: DbSession
) -> DataPublicationVersionResponse:
    return await get_refresh_orchestrator().get_publication_version(db, _require_tid(user))


def _presence_key(user: AuthenticatedUser, tid: str, client_session_id: str) -> tuple[str, str]:
    """Return (user_id, server-bound lease key). The client tab id is namespaced by the
    authenticated user and token session so tabs cannot collide with or end another user's lease."""
    import hashlib

    uid = str(getattr(user, "oid", None) or getattr(user, "sub", None) or tid)
    claims = getattr(user, "raw_claims", None) or {}
    # Entra tokens carry sid/uti; app-session (cookie / finops_sess_) users carry session_id.
    token_sid = str(
        claims.get("sid") or claims.get("uti") or getattr(user, "session_id", None) or ""
    )
    digest = hashlib.sha256(f"{tid}|{uid}|{token_sid}|{client_session_id}".encode()).hexdigest()
    return uid, digest[:64]


@router.post("/presence/heartbeat", response_model=PresenceHeartbeatResponse)
async def presence_heartbeat(
    body: PresenceHeartbeatRequest,
    user: CurrentUser,
    db: DbSession,
) -> PresenceHeartbeatResponse:
    tid = _require_tid(user)
    uid, lease_key = _presence_key(user, tid, body.session_id)
    resp = await get_refresh_orchestrator().record_heartbeat(
        db,
        tenant_id=tid,
        user_id=uid,
        session_id=lease_key,
        visibility_state=body.visibility_state,
    )
    return resp.model_copy(update={"session_id": body.session_id})


@router.post("/presence/logout")
async def presence_logout(
    body: PresenceLogoutRequest,
    user: CurrentUser,
    db: DbSession,
) -> dict[str, int | str]:
    tid = _require_tid(user)
    _uid, lease_key = _presence_key(user, tid, body.session_id)
    remaining = await get_refresh_orchestrator().deactivate_session(
        db,
        tenant_id=tid,
        session_id=lease_key,
    )
    return {"tenant_id": tid, "active_sessions_count": remaining}


@router.get("/events")
async def stream_refresh_events(user: CurrentUser) -> StreamingResponse:
    """Tenant-scoped Server-Sent Events stream notifying open tabs of new data publication."""
    tenant_id = _require_tid(user)
    q = subscribe_tenant_events(tenant_id)

    async def _gen() -> AsyncGenerator[str, None]:
        try:
            yield f"data: {json.dumps({'event': 'connected', 'tenant_id': tenant_id})}\n\n"
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=20.0)
                    yield f"data: {json.dumps(ev)}\n\n"
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            unsubscribe_tenant_events(tenant_id, q)

    # no-transform: the Next.js rewrite proxy (and other gzip middleware) otherwise compresses
    # and buffers the stream, so frames never reach the browser until the buffer fills.
    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
