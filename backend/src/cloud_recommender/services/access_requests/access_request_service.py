"""Enterprise Access Request Lifecycle, Approval, Revalidation & Audit Service (Phase D9)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.core.auth import AuthenticatedUser, ROLE_FINOPS_ADMIN
from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.db.models import (
    AccessRequestApprovalRecordModel,
    AccessRequestEmailOutboxModel,
    AccessRequestEventModel,
    AccessRequestItemModel,
    AccessRequestModel,
    WorkloadPermissionFindingModel,
)
from cloud_recommender.schemas.access_requests import (
    AccessRequestApprovalRecordView,
    AccessRequestCreateRequest,
    AccessRequestDetail,
    AccessRequestEmailOutboxView,
    AccessRequestItemView,
    AccessRequestListResponse,
    AccessRequestRevalidateResponse,
    AccessRequestStatus,
    AccessRequestSummary,
    AccessRequestTimelineEvent,
    EmailDeliveryStatus,
)
from cloud_recommender.schemas.workload_optimization import PermissionAvailabilityStatus
from cloud_recommender.services.access_requests.email_service import EmailNotificationService
from cloud_recommender.services.notifications.web_push_service import WebPushNotificationService
from cloud_recommender.services.workload_optimization.adapters import (
    ACTIVE_REQUEST_STATUSES,
    UnifiedWorkloadOptimizationService,
)
from cloud_recommender.services.workload_optimization.owner_resolution_service import (
    _is_valid_email,
)

logger = structlog.get_logger(__name__)


class AccessRequestService:
    """Manages durable access requests, state transitions, notifications, and revalidation."""

    def __init__(
        self,
        settings: Settings | None = None,
        email_service: EmailNotificationService | None = None,
        workload_service: UnifiedWorkloadOptimizationService | None = None,
        push_service: WebPushNotificationService | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.email_service = email_service or EmailNotificationService(settings=self.settings)
        self.workload_service = workload_service or UnifiedWorkloadOptimizationService()
        self.push_service = push_service or WebPushNotificationService(settings=self.settings)

    def _user_identity(self, user: AuthenticatedUser) -> tuple[str, str, str]:
        """Extract immutable (user_id, display_name, email) from authenticated user."""
        user_id = user.sub or "local-dev-user"
        name = user.name or user.preferred_username or user_id
        email = user.preferred_username if _is_valid_email(user.preferred_username) else f"{user_id}@finops.local"
        return user_id, name, email

    def _can_review_request(self, user: AuthenticatedUser, req: AccessRequestModel) -> bool:
        """Verify reviewer is assigned approver, FinOpsAdmin, or owner in DEV_AUTH_ENABLED local mode."""
        if ROLE_FINOPS_ADMIN in user.roles:
            return True
        user_email = (user.preferred_username or "").strip().lower()
        if req.approver_email and user_email and req.approver_email.strip().lower() == user_email:
            return True
        if self.settings.dev_auth_enabled and user.sub == "local-dev-user" and req.owner_key.endswith(user.sub):
            return True
        return False

    async def _notify_in_app_and_push(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        tenant_id: str,
        user_id: str,
        event_type: str,
        title: str,
        body: str,
        request_id: uuid.UUID,
        severity: str = "info",
    ) -> None:
        """Reuse Phase N1 Web Push outbox without exposing sensitive workload secrets."""
        try:
            async with db.begin_nested():
                await self.push_service.enqueue_event(
                    db,
                    owner_key=owner_key,
                    tenant_id=tenant_id,
                    user_id=user_id,
                    category="optimization_opportunity",
                    severity=severity,
                    title=title,
                    body=body,
                    internal_destination=f"/?view=access-requests&requestId={request_id}",
                    dedup_key=f"access-request-{request_id}-{event_type}",
                    is_synthetic=False,
                )
        except Exception as exc:
            logger.warning("access_request_push_enqueue_skipped", error=str(exc))

    def _add_event(
        self,
        db: AsyncSession,
        *,
        request_id: uuid.UUID,
        event_type: str,
        actor_name: str,
        actor_email: str | None,
        outcome: str,
        details: str,
    ) -> None:
        db.add(
            AccessRequestEventModel(
                id=uuid.uuid4(),
                request_id=request_id,
                event_type=event_type,
                actor_name=actor_name,
                actor_email=actor_email,
                outcome=outcome,
                details=details,
            )
        )

    async def _to_detail(self, db: AsyncSession, req: AccessRequestModel) -> AccessRequestDetail:
        items = (
            await db.execute(
                select(AccessRequestItemModel).where(AccessRequestItemModel.request_id == req.id)
            )
        ).scalars().all()
        events = (
            await db.execute(
                select(AccessRequestEventModel)
                .where(AccessRequestEventModel.request_id == req.id)
                .order_by(AccessRequestEventModel.created_at.asc())
            )
        ).scalars().all()
        approvals = (
            await db.execute(
                select(AccessRequestApprovalRecordModel)
                .where(AccessRequestApprovalRecordModel.request_id == req.id)
                .order_by(AccessRequestApprovalRecordModel.decided_at.asc())
            )
        ).scalars().all()
        outboxes = (
            await db.execute(
                select(AccessRequestEmailOutboxModel)
                .where(AccessRequestEmailOutboxModel.request_id == req.id)
                .order_by(AccessRequestEmailOutboxModel.queued_at.asc())
            )
        ).scalars().all()

        perms_summary = ", ".join(i.requested_permission for i in items)
        return AccessRequestDetail(
            id=str(req.id),
            request_code=req.request_code,
            tenant_id=req.tenant_id,
            connection_id=req.connection_id,
            provider=req.provider,
            account_or_subscription_id=req.account_or_subscription_id,
            workspace_id=req.workspace_id,
            workspace_name=req.workspace_name,
            workload_id=req.workload_id,
            workload_name=req.workload_name,
            workload_type=req.workload_type,
            requester_name=req.requester_name,
            requester_email=req.requester_email,
            identity_requiring_access=req.identity_requiring_access,
            approver_name=req.approver_name,
            approver_email=req.approver_email,
            resource_scope=req.resource_scope,
            business_justification=req.business_justification,
            requested_duration_days=req.requested_duration_days,
            requested_permissions_summary=perms_summary,
            status=AccessRequestStatus(req.status),
            email_delivery_status=EmailDeliveryStatus(req.email_delivery_status),
            verification_status=req.verification_status,
            approval_comments=req.approval_comments,
            reminder_count=req.reminder_count,
            last_reminder_at=req.last_reminder_at,
            created_at=req.created_at,
            updated_at=req.updated_at,
            approved_at=req.approved_at,
            verified_at=req.verified_at,
            expires_at=req.expires_at,
            items=[
                AccessRequestItemView(
                    id=str(i.id),
                    capability=i.capability,
                    requested_permission=i.requested_permission,
                    provider_permission_id=i.provider_permission_id,
                    resource_scope=i.resource_scope,
                    is_mandatory=i.is_mandatory,
                    verification_status=i.verification_status,
                    grant_instructions=list(i.grant_instructions_json or []),
                )
                for i in items
            ],
            timeline=[
                AccessRequestTimelineEvent(
                    id=str(e.id),
                    event_type=e.event_type,
                    actor_name=e.actor_name,
                    actor_email=e.actor_email,
                    outcome=e.outcome,
                    details=e.details,
                    created_at=e.created_at,
                )
                for e in events
            ],
            approval_records=[
                AccessRequestApprovalRecordView(
                    id=str(a.id),
                    decision=a.decision,
                    reviewer_name=a.reviewer_name,
                    reviewer_email=a.reviewer_email,
                    comments=a.comments,
                    decided_at=a.decided_at,
                )
                for a in approvals
            ],
            email_outbox=[
                AccessRequestEmailOutboxView(
                    id=str(o.id),
                    recipient_email=o.recipient_email,
                    subject=o.subject,
                    delivery_status=EmailDeliveryStatus(o.delivery_status),
                    provider=o.provider,
                    retry_count=o.retry_count,
                    last_error=o.last_error,
                    provider_message_id=o.provider_message_id,
                    queued_at=o.queued_at,
                    sent_at=o.sent_at,
                )
                for o in outboxes
            ],
        )

    async def create_access_request(
        self,
        db: AsyncSession,
        *,
        user: AuthenticatedUser,
        owner_key: str,
        tenant_id: str,
        payload: AccessRequestCreateRequest,
    ) -> AccessRequestDetail:
        req_uid, req_name, req_email = self._user_identity(user)

        # Idempotency replay protection
        if payload.idempotency_key:
            existing = (
                await db.execute(
                    select(AccessRequestModel).where(
                        AccessRequestModel.idempotency_key == payload.idempotency_key,
                        AccessRequestModel.owner_key == owner_key,
                    )
                )
            ).scalars().first()
            if existing is not None:
                return await self._to_detail(db, existing)

        # Prevent duplicate active requests for the same requester, workload, capability, and target identity
        requested_caps = {i.capability for i in payload.items}
        dup_stmt = (
            select(AccessRequestModel, AccessRequestItemModel)
            .join(AccessRequestItemModel, AccessRequestItemModel.request_id == AccessRequestModel.id)
            .where(
                AccessRequestModel.owner_key == owner_key,
                AccessRequestModel.connection_id == payload.connection_id,
                AccessRequestModel.workload_id == payload.workload_id,
                AccessRequestModel.identity_requiring_access == payload.identity_requiring_access,
                AccessRequestModel.requester_user_id == req_uid,
                AccessRequestModel.status.in_(ACTIVE_REQUEST_STATUSES),
                AccessRequestItemModel.capability.in_(requested_caps),
            )
        )
        dup = (await db.execute(dup_stmt)).first()
        if dup is not None:
            existing_req, dup_item = dup
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"An active access request ({existing_req.request_code}) already exists "
                    f"for capability '{dup_item.capability}' on this workload."
                ),
            )

        # Resolve / validate approver email (never arbitrary email relay)
        approver_email = payload.approver_email.strip() if payload.approver_email else None
        approver_name = payload.approver_name.strip() if payload.approver_name else None
        if payload.route_to_admin or not approver_email:
            approver_email = self.settings.access_request_fallback_approver_email
            approver_name = (
                self.settings.access_request_fallback_approver_name or "Platform Access Administrator"
            )
        if not _is_valid_email(approver_email):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Verified approver email is required (or configure ACCESS_REQUEST_FALLBACK_APPROVER_EMAIL).",
            )

        now = datetime.now(UTC)
        req_id = uuid.uuid4()
        req_code = f"AR-{now.strftime('%Y%m%d')}-{req_id.hex[:6].upper()}"
        resource_scope = "; ".join(dict.fromkeys(i.resource_scope for i in payload.items))[:500]

        initial_status = (
            AccessRequestStatus.AWAITING_APPROVAL.value
            if payload.confirm_send_email
            else AccessRequestStatus.DRAFT.value
        )
        expires_at = (
            now + timedelta(days=payload.requested_duration_days)
            if payload.requested_duration_days
            else None
        )

        req_row = AccessRequestModel(
            id=req_id,
            request_code=req_code,
            tenant_id=tenant_id,
            owner_key=owner_key,
            connection_id=payload.connection_id,
            provider=payload.provider,
            account_or_subscription_id=payload.account_or_subscription_id,
            workspace_id=payload.workspace_id,
            workspace_name=payload.workspace_name,
            workload_id=payload.workload_id,
            workload_name=payload.workload_name,
            workload_type=payload.workload_type,
            requester_user_id=req_uid,
            requester_name=req_name,
            requester_email=req_email,
            identity_requiring_access=payload.identity_requiring_access,
            approver_name=approver_name,
            approver_email=approver_email,
            resource_scope=resource_scope,
            business_justification=payload.business_justification.strip(),
            requested_duration_days=payload.requested_duration_days,
            status=initial_status,
            email_delivery_status=EmailDeliveryStatus.NOT_SENT.value,
            verification_status="PENDING",
            idempotency_key=payload.idempotency_key,
            expires_at=expires_at,
        )
        db.add(req_row)
        await db.flush()

        for item in payload.items:
            db.add(
                AccessRequestItemModel(
                    id=uuid.uuid4(),
                    request_id=req_id,
                    capability=item.capability,
                    requested_permission=item.requested_permission,
                    provider_permission_id=item.provider_permission_id,
                    resource_scope=item.resource_scope,
                    is_mandatory=item.is_mandatory,
                    verification_status="PENDING",
                    grant_instructions_json=list(item.grant_instructions),
                )
            )

        self._add_event(
            db,
            request_id=req_id,
            event_type="REQUEST_CREATED",
            actor_name=req_name,
            actor_email=req_email,
            outcome="success",
            details=f"Created access request {req_code} for {len(payload.items)} capability(s).",
        )
        self._add_event(
            db,
            request_id=req_id,
            event_type="OWNER_RESOLVED",
            actor_name="OwnerResolutionService",
            actor_email=approver_email,
            outcome="resolved",
            details=f"Assigned approver: {approver_name or approver_email} ({approver_email}).",
        )

        if payload.confirm_send_email:
            perm_labels = [f"{i.requested_permission} ({i.resource_scope})" for i in payload.items]
            outbox = await self.email_service.queue_and_dispatch(
                db,
                req=req_row,
                recipient_email=approver_email,  # type: ignore[arg-type]
                permission_labels=perm_labels,
                idempotency_key=f"{req_id}:initial",
                is_reminder=False,
            )
            req_row.email_delivery_status = outbox.delivery_status
            req_row.email_submitted_at = outbox.sent_at or now
            self._add_event(
                db,
                request_id=req_id,
                event_type="EMAIL_DISPATCHED",
                actor_name="EmailNotificationService",
                actor_email=approver_email,
                outcome=outbox.delivery_status,
                details=f"Outbox status: {outbox.delivery_status} via {outbox.provider}.",
            )
            await self._notify_in_app_and_push(
                db,
                owner_key=owner_key,
                tenant_id=tenant_id,
                user_id=req_uid,
                event_type="raised",
                title=f"Access Request Raised ({req_code})",
                body=f"Read-only access request submitted for {payload.workload_name}.",
                request_id=req_id,
                severity="info"
                if outbox.delivery_status != EmailDeliveryStatus.FAILED.value
                else "warning",
            )

        await db.commit()
        await db.refresh(req_row)
        return await self._to_detail(db, req_row)

    async def list_access_requests(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        status_filter: str | None = None,
        provider_filter: str | None = None,
        search: str | None = None,
    ) -> AccessRequestListResponse:
        stmt = (
            select(AccessRequestModel)
            .where(AccessRequestModel.owner_key == owner_key)
            .order_by(AccessRequestModel.created_at.desc())
        )
        rows = (await db.execute(stmt)).scalars().all()
        counts: dict[str, int] = {}
        summaries: list[AccessRequestSummary] = []

        for r in rows:
            counts[r.status] = counts.get(r.status, 0) + 1
            if status_filter and r.status != status_filter:
                continue
            if provider_filter and r.provider.lower() != provider_filter.lower():
                continue
            if search:
                q = search.lower()
                if (
                    q not in r.request_code.lower()
                    and q not in r.workload_name.lower()
                    and q not in (r.approver_email or "").lower()
                ):
                    continue
            items = (
                await db.execute(
                    select(AccessRequestItemModel).where(AccessRequestItemModel.request_id == r.id)
                )
            ).scalars().all()
            summaries.append(
                AccessRequestSummary(
                    id=str(r.id),
                    request_code=r.request_code,
                    tenant_id=r.tenant_id,
                    connection_id=r.connection_id,
                    provider=r.provider,
                    workspace_id=r.workspace_id,
                    workspace_name=r.workspace_name,
                    workload_id=r.workload_id,
                    workload_name=r.workload_name,
                    workload_type=r.workload_type,
                    requester_name=r.requester_name,
                    requester_email=r.requester_email,
                    identity_requiring_access=r.identity_requiring_access,
                    approver_name=r.approver_name,
                    approver_email=r.approver_email,
                    requested_permissions_summary=", ".join(i.requested_permission for i in items),
                    status=AccessRequestStatus(r.status),
                    email_delivery_status=EmailDeliveryStatus(r.email_delivery_status),
                    verification_status=r.verification_status,
                    reminder_count=r.reminder_count,
                    last_reminder_at=r.last_reminder_at,
                    created_at=r.created_at,
                    updated_at=r.updated_at,
                    approved_at=r.approved_at,
                    verified_at=r.verified_at,
                    expires_at=r.expires_at,
                )
            )
        return AccessRequestListResponse(requests=summaries, total=len(summaries), counts_by_status=counts)

    async def get_access_request(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        request_id: uuid.UUID,
    ) -> AccessRequestDetail:
        req = (
            await db.execute(
                select(AccessRequestModel).where(
                    AccessRequestModel.id == request_id,
                    AccessRequestModel.owner_key == owner_key,
                )
            )
        ).scalars().first()
        if req is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Access request not found.")
        return await self._to_detail(db, req)

    async def record_decision(
        self,
        db: AsyncSession,
        *,
        user: AuthenticatedUser,
        owner_key: str,
        request_id: uuid.UUID,
        decision: str,  # "approved" | "rejected" | "info_requested"
        comments: str | None = None,
    ) -> AccessRequestDetail:
        req = (
            await db.execute(
                select(AccessRequestModel).where(
                    AccessRequestModel.id == request_id,
                    AccessRequestModel.owner_key == owner_key,
                )
            )
        ).scalars().first()
        if req is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Access request not found.")

        if not self._can_review_request(user, req):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the assigned approver or FinOpsAdmin may review this access request.",
            )

        if req.status in (
            AccessRequestStatus.CANCELLED.value,
            AccessRequestStatus.REJECTED.value,
            AccessRequestStatus.ACCESS_GRANTED_VERIFIED.value,
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot record decision when request is in '{req.status}' state.",
            )

        uid, uname, uemail = self._user_identity(user)
        now = datetime.now(UTC)

        db.add(
            AccessRequestApprovalRecordModel(
                id=uuid.uuid4(),
                request_id=req.id,
                decision=decision,
                reviewer_user_id=uid,
                reviewer_name=uname,
                reviewer_email=uemail,
                comments=comments,
            )
        )

        if decision == "approved":
            req.status = AccessRequestStatus.APPROVED_PENDING_GRANT.value
            req.approved_at = now
            req.approval_comments = comments
            self._add_event(
                db,
                request_id=req.id,
                event_type="OWNER_APPROVED",
                actor_name=uname,
                actor_email=uemail,
                outcome="approved",
                details=comments or "Owner approved request — awaiting permission grant & verification.",
            )
            await self._notify_in_app_and_push(
                db,
                owner_key=owner_key,
                tenant_id=req.tenant_id,
                user_id=req.requester_user_id,
                event_type="approved",
                title=f"Access Request Approved ({req.request_code})",
                body="Owner approval received — awaiting permission verification.",
                request_id=req.id,
                severity="info",
            )
        elif decision == "rejected":
            req.status = AccessRequestStatus.REJECTED.value
            req.approval_comments = comments
            self._add_event(
                db,
                request_id=req.id,
                event_type="OWNER_REJECTED",
                actor_name=uname,
                actor_email=uemail,
                outcome="rejected",
                details=comments or "Request rejected by reviewer.",
            )
            await self._notify_in_app_and_push(
                db,
                owner_key=owner_key,
                tenant_id=req.tenant_id,
                user_id=req.requester_user_id,
                event_type="rejected",
                title=f"Access Request Rejected ({req.request_code})",
                body="Access request was declined by reviewer.",
                request_id=req.id,
                severity="warning",
            )
        else:
            req.status = AccessRequestStatus.AWAITING_APPROVAL.value
            req.approval_comments = comments
            self._add_event(
                db,
                request_id=req.id,
                event_type="MORE_INFO_REQUESTED",
                actor_name=uname,
                actor_email=uemail,
                outcome="info_requested",
                details=comments or "Reviewer requested additional justification.",
            )

        await db.commit()
        await db.refresh(req)
        return await self._to_detail(db, req)

    async def send_reminder(
        self,
        db: AsyncSession,
        *,
        user: AuthenticatedUser,
        owner_key: str,
        request_id: uuid.UUID,
    ) -> AccessRequestDetail:
        req = (
            await db.execute(
                select(AccessRequestModel).where(
                    AccessRequestModel.id == request_id,
                    AccessRequestModel.owner_key == owner_key,
                )
            )
        ).scalars().first()
        if req is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Access request not found.")
        if req.status not in (
            AccessRequestStatus.REQUEST_RAISED.value,
            AccessRequestStatus.AWAITING_APPROVAL.value,
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Reminders are only permitted for pending requests (current: {req.status}).",
            )
        now = datetime.now(UTC)
        cooldown = timedelta(hours=self.settings.access_request_reminder_cooldown_hours)
        if req.last_reminder_at and (now - req.last_reminder_at) < cooldown:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Reminder cooldown active ({self.settings.access_request_reminder_cooldown_hours}h between reminders).",
            )
        if not req.approver_email:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Cannot send reminder without an assigned approver email.",
            )

        items = (
            await db.execute(
                select(AccessRequestItemModel).where(AccessRequestItemModel.request_id == req.id)
            )
        ).scalars().all()
        perm_labels = [f"{i.requested_permission} ({i.resource_scope})" for i in items]
        outbox = await self.email_service.queue_and_dispatch(
            db,
            req=req,
            recipient_email=req.approver_email,
            permission_labels=perm_labels,
            idempotency_key=f"{req.id}:reminder:{req.reminder_count + 1}",
            is_reminder=True,
        )
        req.reminder_count += 1
        req.last_reminder_at = now
        req.email_delivery_status = outbox.delivery_status
        _, uname, uemail = self._user_identity(user)
        self._add_event(
            db,
            request_id=req.id,
            event_type="REMINDER_SENT",
            actor_name=uname,
            actor_email=uemail,
            outcome=outbox.delivery_status,
            details=f"Follow-up reminder #{req.reminder_count} queued to {req.approver_email}.",
        )
        await db.commit()
        await db.refresh(req)
        return await self._to_detail(db, req)

    async def cancel_request(
        self,
        db: AsyncSession,
        *,
        user: AuthenticatedUser,
        owner_key: str,
        request_id: uuid.UUID,
        reason: str | None = None,
    ) -> AccessRequestDetail:
        req = (
            await db.execute(
                select(AccessRequestModel).where(
                    AccessRequestModel.id == request_id,
                    AccessRequestModel.owner_key == owner_key,
                )
            )
        ).scalars().first()
        if req is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Access request not found.")
        if req.status in (
            AccessRequestStatus.ACCESS_GRANTED_VERIFIED.value,
            AccessRequestStatus.CANCELLED.value,
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot cancel request in '{req.status}' state.",
            )
        _, uname, uemail = self._user_identity(user)
        req.status = AccessRequestStatus.CANCELLED.value
        self._add_event(
            db,
            request_id=req.id,
            event_type="REQUEST_CANCELLED",
            actor_name=uname,
            actor_email=uemail,
            outcome="cancelled",
            details=reason or "Cancelled by requester.",
        )
        await db.commit()
        await db.refresh(req)
        return await self._to_detail(db, req)

    async def revalidate_access(
        self,
        db: AsyncSession,
        *,
        user: AuthenticatedUser,
        owner_key: str,
        request_id: uuid.UUID,
    ) -> AccessRequestRevalidateResponse:
        """Re-check actual read-only permissions (never grants IAM or treats approval as grant)."""
        req = (
            await db.execute(
                select(AccessRequestModel).where(
                    AccessRequestModel.id == request_id,
                    AccessRequestModel.owner_key == owner_key,
                )
            )
        ).scalars().first()
        if req is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Access request not found.")

        items = (
            await db.execute(
                select(AccessRequestItemModel).where(AccessRequestItemModel.request_id == req.id)
            )
        ).scalars().all()

        perms_resp = await self.workload_service.get_workload_permissions(
            db,
            owner_key=owner_key,
            tenant_id=req.tenant_id,
            workload_id_or_key=req.workload_id,
        )
        granted_caps: set[str] = set()
        if perms_resp:
            granted_caps = {
                f.capability
                for f in perms_resp.available_capabilities
                if f.availability_status == PermissionAvailabilityStatus.ACCESS_GRANTED
            }

        verified_cnt = 0
        pending_cnt = 0
        for item in items:
            if item.capability in granted_caps:
                item.verification_status = "VERIFIED"
                verified_cnt += 1
            else:
                item.verification_status = "PENDING"
                pending_cnt += 1

        now = datetime.now(UTC)
        _, uname, uemail = self._user_identity(user)

        if verified_cnt == len(items) and len(items) > 0:
            req.status = AccessRequestStatus.ACCESS_GRANTED_VERIFIED.value
            req.verification_status = "VERIFIED"
            req.verified_at = now
            msg = "Access granted and verified for all requested capabilities."
            self._add_event(
                db,
                request_id=req.id,
                event_type="ACCESS_VERIFIED",
                actor_name=uname,
                actor_email=uemail,
                outcome="verified",
                details=msg,
            )
            await self._notify_in_app_and_push(
                db,
                owner_key=owner_key,
                tenant_id=req.tenant_id,
                user_id=req.requester_user_id,
                event_type="verified",
                title=f"Access Verified ({req.request_code})",
                body=f"Read-only permissions verified for {req.workload_name}.",
                request_id=req.id,
                severity="info",
            )
        elif verified_cnt > 0:
            req.status = AccessRequestStatus.ACCESS_PARTIALLY_GRANTED.value
            req.verification_status = "PARTIALLY_VERIFIED"
            req.verified_at = now
            msg = f"Access partially granted: {verified_cnt} verified, {pending_cnt} still pending."
            self._add_event(
                db,
                request_id=req.id,
                event_type="ACCESS_PARTIALLY_VERIFIED",
                actor_name=uname,
                actor_email=uemail,
                outcome="partial",
                details=msg,
            )
        else:
            if req.status == AccessRequestStatus.APPROVED_PENDING_GRANT.value:
                req.status = AccessRequestStatus.ACCESS_VERIFICATION_PENDING.value
            req.verification_status = "PENDING"
            msg = "Permissions remain unavailable for the inspection identity; pending cloud IAM grant."
            self._add_event(
                db,
                request_id=req.id,
                event_type="ACCESS_RECHECK_PENDING",
                actor_name=uname,
                actor_email=uemail,
                outcome="pending",
                details=msg,
            )

        await db.commit()
        detail = await self.get_access_request(db, owner_key=owner_key, request_id=req.id)
        return AccessRequestRevalidateResponse(
            request=detail,
            verified_count=verified_cnt,
            pending_count=pending_cnt,
            message=msg,
            optimization_refreshed=verified_cnt > 0,
        )
