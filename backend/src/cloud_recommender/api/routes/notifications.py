"""Authenticated API routes for Phase N1 cross-platform Web Push notifications."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from cloud_recommender.core.auth import AuthenticatedUser, get_current_user, owner_key_for
from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.db.session import get_session_factory
from cloud_recommender.schemas.notifications import (
    NotificationHistoryResponse,
    NotificationPreferencesSchema,
    PushConfigResponse,
    PushSubscribeRequest,
    PushSubscriptionItem,
    PushSubscriptionListResponse,
    PushTestRequest,
    PushTestResponse,
    UpdateNotificationPreferencesRequest,
)
from cloud_recommender.services.notifications.web_push_service import (
    PushEndpointValidationError,
    WebPushNotificationService,
)

router = APIRouter(prefix="/notifications", tags=["Cross-Platform Web Push Notifications"])

CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]

# In-memory per-user sliding window rate limiter for subscribe and test endpoints
_RATE_BUCKETS: dict[str, deque[float]] = defaultdict(deque)


def _check_rate_limit(key: str, max_requests: int = 20, window_seconds: float = 60.0) -> None:
    now = time.monotonic()
    q = _RATE_BUCKETS[key]
    while q and now - q[0] > window_seconds:
        q.popleft()
    if len(q) >= max_requests:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many notification requests; please wait before retrying.",
        )
    q.append(now)


def get_push_service(settings: Settings = Depends(get_settings)) -> WebPushNotificationService:
    return WebPushNotificationService(settings=settings)


@router.get("/push/config", response_model=PushConfigResponse)
async def get_push_config(
    _user: CurrentUser,
    service: Annotated[WebPushNotificationService, Depends(get_push_service)],
) -> PushConfigResponse:
    """Return non-sensitive Web Push configuration (public VAPID key only)."""
    return service.get_public_config()


@router.post(
    "/push/subscribe",
    response_model=PushSubscriptionItem,
    status_code=status.HTTP_201_CREATED,
)
async def subscribe_push_device(
    request: PushSubscribeRequest,
    user: CurrentUser,
    service: Annotated[WebPushNotificationService, Depends(get_push_service)],
) -> PushSubscriptionItem:
    """Register or refresh a Web Push device subscription for the authenticated user."""
    owner = owner_key_for(user)
    _check_rate_limit(f"sub:{owner}", max_requests=20, window_seconds=60.0)
    session_factory = get_session_factory()
    async with session_factory() as session:
        try:
            item = await service.subscribe_device(
                session,
                tenant_id=user.tenant_id,
                user_id=user.account_id,
                owner_key=owner,
                request=request,
            )
            await session.commit()
            return item
        except PushEndpointValidationError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get("/push/subscriptions", response_model=PushSubscriptionListResponse)
async def list_push_subscriptions(
    user: CurrentUser,
    service: Annotated[WebPushNotificationService, Depends(get_push_service)],
) -> PushSubscriptionListResponse:
    """List registered Web Push devices for the authenticated user (redacted)."""
    owner = owner_key_for(user)
    session_factory = get_session_factory()
    async with session_factory() as session:
        items = await service.list_subscriptions(session, owner_key=owner)
        return PushSubscriptionListResponse(subscriptions=items)


@router.delete(
    "/push/subscriptions/{subscription_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_push_subscription(
    subscription_id: str,
    user: CurrentUser,
    service: Annotated[WebPushNotificationService, Depends(get_push_service)],
) -> None:
    """Revoke and delete a registered device subscription owned by the authenticated user."""
    owner = owner_key_for(user)
    session_factory = get_session_factory()
    async with session_factory() as session:
        deleted = await service.delete_subscription(
            session, owner_key=owner, subscription_id=subscription_id
        )
        await session.commit()
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Device subscription not found.",
            )


@router.post("/push/test", response_model=PushTestResponse)
async def send_or_schedule_push_test(
    request: PushTestRequest,
    user: CurrentUser,
    service: Annotated[WebPushNotificationService, Depends(get_push_service)],
) -> PushTestResponse:
    """Dispatch an immediate or 10-second delayed synthetic Web Push test notification."""
    owner = owner_key_for(user)
    _check_rate_limit(f"test:{owner}", max_requests=12, window_seconds=60.0)
    session_factory = get_session_factory()
    async with session_factory() as session:
        res = await service.schedule_synthetic_test(
            session,
            tenant_id=user.tenant_id,
            user_id=user.account_id,
            owner_key=owner,
            request=request,
        )
        await session.commit()
        return res


@router.post("/push/test/{event_id}/cancel")
async def cancel_scheduled_push_test(
    event_id: str,
    user: CurrentUser,
    service: Annotated[WebPushNotificationService, Depends(get_push_service)],
) -> dict[str, bool]:
    """Cancel a pending scheduled synthetic test notification before dispatch."""
    owner = owner_key_for(user)
    session_factory = get_session_factory()
    async with session_factory() as session:
        cancelled = await service.cancel_event(session, owner_key=owner, event_id=event_id)
        await session.commit()
        if not cancelled:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Pending notification event not found or already dispatched.",
            )
        return {"cancelled": True}


@router.get("/history", response_model=NotificationHistoryResponse)
async def get_notification_history(
    user: CurrentUser,
    service: Annotated[WebPushNotificationService, Depends(get_push_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> NotificationHistoryResponse:
    """List persisted notification events for the authenticated user."""
    owner = owner_key_for(user)
    session_factory = get_session_factory()
    async with session_factory() as session:
        return await service.list_history(session, owner_key=owner, limit=limit)


@router.get("/preferences", response_model=NotificationPreferencesSchema)
async def get_notification_preferences(
    user: CurrentUser,
    service: Annotated[WebPushNotificationService, Depends(get_push_service)],
) -> NotificationPreferencesSchema:
    """Get desktop & mobile notification preferences for the authenticated user."""
    owner = owner_key_for(user)
    session_factory = get_session_factory()
    async with session_factory() as session:
        prefs = await service.get_preferences(
            session,
            tenant_id=user.tenant_id,
            user_id=user.account_id,
            owner_key=owner,
        )
        await session.commit()
        return prefs


@router.patch("/preferences", response_model=NotificationPreferencesSchema)
async def update_notification_preferences(
    request: UpdateNotificationPreferencesRequest,
    user: CurrentUser,
    service: Annotated[WebPushNotificationService, Depends(get_push_service)],
) -> NotificationPreferencesSchema:
    """Update desktop & mobile notification preferences for the authenticated user."""
    owner = owner_key_for(user)
    session_factory = get_session_factory()
    async with session_factory() as session:
        prefs = await service.update_preferences(
            session,
            tenant_id=user.tenant_id,
            user_id=user.account_id,
            owner_key=owner,
            patch=request,
        )
        await session.commit()
        return prefs


@router.patch("/{notification_id}/read")
async def mark_notification_read(
    notification_id: str,
    user: CurrentUser,
    service: Annotated[WebPushNotificationService, Depends(get_push_service)],
) -> dict[str, bool]:
    """Mark a single notification event as read."""
    owner = owner_key_for(user)
    session_factory = get_session_factory()
    async with session_factory() as session:
        ok = await service.mark_read(session, owner_key=owner, notification_id=notification_id)
        await session.commit()
        if not ok:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Notification not found.",
            )
        return {"read": True}


@router.post("/read-all")
async def mark_all_notifications_read(
    user: CurrentUser,
    service: Annotated[WebPushNotificationService, Depends(get_push_service)],
) -> dict[str, int]:
    """Mark all notification events as read for the authenticated user."""
    owner = owner_key_for(user)
    session_factory = get_session_factory()
    async with session_factory() as session:
        updated = await service.mark_all_read(session, owner_key=owner)
        await session.commit()
        return {"updated": updated}

