"""Enterprise Access Request Management API routes (Phase D9)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.core.auth import (
    AuthenticatedUser,
    get_current_user,
    owner_key_for,
    rls_tenant_for,
)
from cloud_recommender.db.session import get_db_session
from cloud_recommender.schemas.access_requests import (
    AccessRequestApprovalAction,
    AccessRequestCancelAction,
    AccessRequestCreateRequest,
    AccessRequestDetail,
    AccessRequestListResponse,
    AccessRequestRevalidateResponse,
    AccessRequestTimelineEvent,
    OneClickAccessRequestInput,
    OneClickBatchAccessRequestInput,
    OneClickBatchResponse,
)
from cloud_recommender.services.access_requests.access_request_service import (
    AccessRequestService,
)

CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]

router = APIRouter(prefix="/access-requests", tags=["Access Requests"])


def get_access_request_service() -> AccessRequestService:
    return AccessRequestService()


def _tenant_of(user: AuthenticatedUser) -> str:
    """RLS tenant of the caller (access_requests is tenant-RLS protected, 0033); no default."""
    tenant = rls_tenant_for(user)
    if not tenant:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "TENANT_CONTEXT_REQUIRED", "message": "Missing tenant context."},
        )
    return tenant


def _parse_uuid(raw_id: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid access request ID format.",
        ) from exc


@router.post("", response_model=AccessRequestDetail, status_code=status.HTTP_201_CREATED)
async def create_access_request(
    payload: AccessRequestCreateRequest,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[AccessRequestService, Depends(get_access_request_service)],
) -> AccessRequestDetail:
    """Create (and optionally email) a read-only workload access request."""
    return await service.create_access_request(
        db,
        user=user,
        owner_key=owner_key_for(user),
        tenant_id=_tenant_of(user),
        payload=payload,
    )


@router.post("/one-click", response_model=AccessRequestDetail, status_code=status.HTTP_201_CREATED)
async def one_click_access_request(
    payload: OneClickAccessRequestInput,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[AccessRequestService, Depends(get_access_request_service)],
) -> AccessRequestDetail:
    """One-click request access: server-side scope, permission, owner & email dispatch."""
    return await service.one_click_access_request(
        db,
        user=user,
        owner_key=owner_key_for(user),
        tenant_id=_tenant_of(user),
        payload=payload,
    )


@router.post(
    "/one-click-batch", response_model=OneClickBatchResponse, status_code=status.HTTP_201_CREATED
)
async def one_click_batch_access_request(
    payload: OneClickBatchAccessRequestInput,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[AccessRequestService, Depends(get_access_request_service)],
) -> OneClickBatchResponse:
    """Submit consolidated one-click access requests grouped by verified approver."""
    return await service.one_click_batch_access_request(
        db,
        user=user,
        owner_key=owner_key_for(user),
        tenant_id=_tenant_of(user),
        payload=payload,
    )


@router.post("/{request_id}/retry-email", response_model=AccessRequestDetail)
async def retry_email_access_request(
    request_id: str,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[AccessRequestService, Depends(get_access_request_service)],
    use_microsoft_delegated: bool = Query(default=False),
) -> AccessRequestDetail:
    """Retry email delivery for an existing request without creating a duplicate request."""
    return await service.retry_email(
        db,
        user=user,
        owner_key=owner_key_for(user),
        request_id=_parse_uuid(request_id),
        use_microsoft_delegated=use_microsoft_delegated,
    )


@router.get("", response_model=AccessRequestListResponse)
async def list_access_requests(
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[AccessRequestService, Depends(get_access_request_service)],
    status_filter: str | None = Query(default=None, alias="status"),
    provider: str | None = Query(default=None),
    search: str | None = Query(default=None),
) -> AccessRequestListResponse:
    """List access requests scoped to the authenticated tenant/owner."""
    return await service.list_access_requests(
        db,
        owner_key=owner_key_for(user),
        status_filter=status_filter,
        provider_filter=provider,
        search=search,
    )


@router.get("/{request_id}", response_model=AccessRequestDetail)
async def get_access_request(
    request_id: str,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[AccessRequestService, Depends(get_access_request_service)],
) -> AccessRequestDetail:
    """Get complete access request details, items, approval records, and email outbox."""
    return await service.get_access_request(
        db,
        owner_key=owner_key_for(user),
        request_id=_parse_uuid(request_id),
    )


@router.get("/{request_id}/timeline", response_model=list[AccessRequestTimelineEvent])
async def get_access_request_timeline(
    request_id: str,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[AccessRequestService, Depends(get_access_request_service)],
) -> list[AccessRequestTimelineEvent]:
    """Get chronological audit timeline for an access request."""
    detail = await service.get_access_request(
        db,
        owner_key=owner_key_for(user),
        request_id=_parse_uuid(request_id),
    )
    return detail.timeline


@router.post("/{request_id}/approve", response_model=AccessRequestDetail)
async def approve_access_request(
    request_id: str,
    payload: AccessRequestApprovalAction,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[AccessRequestService, Depends(get_access_request_service)],
) -> AccessRequestDetail:
    """Record owner/approver approval (does NOT mutate cloud IAM)."""
    return await service.record_decision(
        db,
        user=user,
        owner_key=owner_key_for(user),
        request_id=_parse_uuid(request_id),
        decision="approved",
        comments=payload.comments,
    )


@router.post("/{request_id}/reject", response_model=AccessRequestDetail)
async def reject_access_request(
    request_id: str,
    payload: AccessRequestApprovalAction,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[AccessRequestService, Depends(get_access_request_service)],
) -> AccessRequestDetail:
    """Record owner/approver rejection."""
    return await service.record_decision(
        db,
        user=user,
        owner_key=owner_key_for(user),
        request_id=_parse_uuid(request_id),
        decision="rejected",
        comments=payload.comments,
    )


@router.post("/{request_id}/request-information", response_model=AccessRequestDetail)
async def request_more_information(
    request_id: str,
    payload: AccessRequestApprovalAction,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[AccessRequestService, Depends(get_access_request_service)],
) -> AccessRequestDetail:
    """Request clarification from the access requester."""
    return await service.record_decision(
        db,
        user=user,
        owner_key=owner_key_for(user),
        request_id=_parse_uuid(request_id),
        decision="info_requested",
        comments=payload.comments,
    )


@router.post("/{request_id}/remind", response_model=AccessRequestDetail)
async def remind_access_request(
    request_id: str,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[AccessRequestService, Depends(get_access_request_service)],
) -> AccessRequestDetail:
    """Send a bounded follow-up reminder email for a pending access request."""
    return await service.send_reminder(
        db,
        user=user,
        owner_key=owner_key_for(user),
        request_id=_parse_uuid(request_id),
    )


@router.post("/{request_id}/cancel", response_model=AccessRequestDetail)
async def cancel_access_request(
    request_id: str,
    payload: AccessRequestCancelAction,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[AccessRequestService, Depends(get_access_request_service)],
) -> AccessRequestDetail:
    """Cancel a pending access request and append an audit event."""
    return await service.cancel_request(
        db,
        user=user,
        owner_key=owner_key_for(user),
        request_id=_parse_uuid(request_id),
        reason=payload.reason,
    )


@router.post("/{request_id}/revalidate", response_model=AccessRequestRevalidateResponse)
async def revalidate_access_request(
    request_id: str,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[AccessRequestService, Depends(get_access_request_service)],
) -> AccessRequestRevalidateResponse:
    """Re-verify actual read-only permissions for an approved/pending access request."""
    return await service.revalidate_access(
        db,
        user=user,
        owner_key=owner_key_for(user),
        request_id=_parse_uuid(request_id),
    )
