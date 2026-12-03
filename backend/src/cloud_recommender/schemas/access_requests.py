"""Enterprise Access Request Management schemas (Phase D9)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class AccessRequestStatus(StrEnum):
    DRAFT = "DRAFT"
    REQUEST_RAISED = "REQUEST_RAISED"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    APPROVED_PENDING_GRANT = "APPROVED_PENDING_GRANT"
    REJECTED = "REJECTED"
    ACCESS_VERIFICATION_PENDING = "ACCESS_VERIFICATION_PENDING"
    ACCESS_GRANTED_VERIFIED = "ACCESS_GRANTED_VERIFIED"
    ACCESS_PARTIALLY_GRANTED = "ACCESS_PARTIALLY_GRANTED"
    ACCESS_EXPIRED = "ACCESS_EXPIRED"
    CANCELLED = "CANCELLED"


class EmailDeliveryStatus(StrEnum):
    NOT_SENT = "NOT_SENT"
    MOCK_SIMULATED = "MOCK_SIMULATED"
    QUEUED = "QUEUED"
    SENDING = "SENDING"
    ACCEPTED_BY_MAIL_SERVICE = "ACCEPTED_BY_MAIL_SERVICE"
    DELIVERY_CONFIRMED = "DELIVERY_CONFIRMED"
    FAILED = "FAILED"
    BOUNCED = "BOUNCED"


class AccessRequestItemInput(BaseModel):
    capability: str
    requested_permission: str
    provider_permission_id: str | None = None
    resource_scope: str
    is_mandatory: bool = False
    grant_instructions: list[str] = Field(default_factory=list)


class AccessRequestCreateRequest(BaseModel):
    connection_id: str
    provider: str
    account_or_subscription_id: str = ""
    workspace_id: str | None = None
    workspace_name: str | None = None
    workload_id: str
    workload_name: str
    workload_type: str = "workload"
    identity_requiring_access: str
    approver_name: str | None = None
    approver_email: str | None = None
    route_to_admin: bool = False
    business_justification: str = Field(..., min_length=10, max_length=2000)
    requested_duration_days: int | None = Field(default=30, ge=1, le=365)
    items: list[AccessRequestItemInput] = Field(..., min_length=1)
    confirm_send_email: bool = False
    idempotency_key: str | None = None


class AccessRequestItemView(BaseModel):
    id: str
    capability: str
    requested_permission: str
    provider_permission_id: str | None = None
    resource_scope: str
    is_mandatory: bool
    verification_status: str
    grant_instructions: list[str] = Field(default_factory=list)


class AccessRequestTimelineEvent(BaseModel):
    id: str
    event_type: str
    actor_name: str
    actor_email: str | None = None
    outcome: str
    details: str
    created_at: datetime


class AccessRequestApprovalRecordView(BaseModel):
    id: str
    decision: str
    reviewer_name: str
    reviewer_email: str
    comments: str | None = None
    decided_at: datetime


class AccessRequestEmailOutboxView(BaseModel):
    id: str
    sender_email: str | None = None
    recipient_email: str
    subject: str
    delivery_status: EmailDeliveryStatus
    provider: str
    retry_count: int
    last_error: str | None = None
    provider_message_id: str | None = None
    queued_at: datetime
    sent_at: datetime | None = None


class AccessRequestSummary(BaseModel):
    id: str
    request_code: str
    tenant_id: str
    connection_id: str
    provider: str
    workspace_id: str | None = None
    workspace_name: str | None = None
    workload_id: str
    workload_name: str
    workload_type: str
    requester_name: str
    requester_email: str
    sender_email: str | None = None
    sender_name: str | None = None
    identity_requiring_access: str
    approver_name: str | None = None
    approver_email: str | None = None
    requested_permissions_summary: str
    status: AccessRequestStatus
    email_delivery_status: EmailDeliveryStatus
    verification_status: str
    reminder_count: int = 0
    last_reminder_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    approved_at: datetime | None = None
    verified_at: datetime | None = None
    expires_at: datetime | None = None


class AccessRequestDetail(AccessRequestSummary):
    account_or_subscription_id: str
    resource_scope: str
    business_justification: str
    requested_duration_days: int | None = None
    read_only_classification: str = "Strictly Read-Only Optimization Analysis"
    approval_comments: str | None = None
    items: list[AccessRequestItemView] = Field(default_factory=list)
    timeline: list[AccessRequestTimelineEvent] = Field(default_factory=list)
    approval_records: list[AccessRequestApprovalRecordView] = Field(default_factory=list)
    email_outbox: list[AccessRequestEmailOutboxView] = Field(default_factory=list)


class AccessRequestListResponse(BaseModel):
    requests: list[AccessRequestSummary]
    total: int
    counts_by_status: dict[str, int] = Field(default_factory=dict)


class AccessRequestApprovalAction(BaseModel):
    comments: str | None = Field(default=None, max_length=1500)


class AccessRequestCancelAction(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


class AccessRequestRevalidateResponse(BaseModel):
    request: AccessRequestDetail
    verified_count: int
    pending_count: int
    message: str
    optimization_refreshed: bool = False


class OneClickAccessRequestInput(BaseModel):
    """One-click request access payload for a single resource/capability (Phase D9.3)."""

    connection_id: str = Field(..., min_length=1, max_length=128)
    provider: str = Field(..., min_length=2, max_length=64)
    workload_id: str = Field(..., min_length=1, max_length=256)
    capability: str = Field(..., min_length=1, max_length=64)
    business_justification: str | None = Field(default=None, max_length=2000)
    use_microsoft_delegated: bool = Field(
        default=False,
        description="When true, require connected Microsoft 365 delegated Mail.Send token.",
    )
    idempotency_key: str | None = Field(default=None, max_length=160)


class OneClickBatchAccessRequestInput(BaseModel):
    """One-click batch request access payload for all missing permissions on a resource."""

    connection_id: str = Field(..., min_length=1, max_length=128)
    provider: str = Field(..., min_length=2, max_length=64)
    workload_id: str = Field(..., min_length=1, max_length=256)
    capabilities: list[str] = Field(default_factory=list)
    business_justification: str | None = Field(default=None, max_length=2000)
    use_microsoft_delegated: bool = Field(default=False)


class OneClickBatchResponse(BaseModel):
    """Result of grouped one-click access request submission."""

    requests: list[AccessRequestDetail] = Field(default_factory=list)
    grouped_count: int = 0
    message: str

