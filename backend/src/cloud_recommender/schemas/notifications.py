"""Pydantic schemas for Phase N1 cross-platform Web Push notifications."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

NotificationSeverity = Literal["info", "warning", "high", "critical"]
NotificationCategory = Literal[
    "budget_warning",
    "budget_exceeded",
    "cost_anomaly",
    "resource_health",
    "databricks_job_failure",
    "optimization_opportunity",
    "ai_optimization_completed",
    "auth_expiry",
    "sync_failure",
    "synthetic_test",
]


class PushConfigResponse(BaseModel):
    """Non-sensitive Web Push configuration exposed to authenticated clients."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool
    configured: bool
    public_key: str | None = None
    ttl_seconds: int
    max_devices_per_user: int
    supported_categories: list[str]


class PushSubscriptionKeys(BaseModel):
    """Web Push encryption keys from browser PushSubscription.toJSON()."""

    model_config = ConfigDict(extra="forbid")

    p256dh: str = Field(min_length=16, max_length=512)
    auth: str = Field(min_length=8, max_length=256)


class PushSubscribeRequest(BaseModel):
    """Register or refresh a Web Push device subscription."""

    model_config = ConfigDict(extra="forbid")

    endpoint: str = Field(min_length=12, max_length=2048)
    keys: PushSubscriptionKeys
    device_label: str = Field(default="Browser Device", min_length=1, max_length=128)
    browser_name: str | None = Field(default=None, max_length=64)
    os_name: str | None = Field(default=None, max_length=64)


class PushSubscriptionItem(BaseModel):
    """Redacted device subscription summary (never exposes endpoint URL or keys)."""

    model_config = ConfigDict(extra="forbid")

    id: str
    device_label: str
    browser_name: str | None = None
    os_name: str | None = None
    enabled: bool
    failure_count: int
    last_push_status_code: int | None = None
    last_push_at: datetime | None = None
    created_at: datetime


class PushSubscriptionListResponse(BaseModel):
    """Registered Web Push devices for the authenticated user."""

    model_config = ConfigDict(extra="forbid")

    subscriptions: list[PushSubscriptionItem]


class PushTestRequest(BaseModel):
    """Immediate or delayed (10s) synthetic Web Push test request."""

    model_config = ConfigDict(extra="forbid")

    delay_seconds: int = Field(default=0, ge=0, le=300)
    synthetic_spending_initial: float = Field(default=40.0, ge=0.0)
    synthetic_budget: float = Field(default=50.0, gt=0.0)
    synthetic_spending_after: float = Field(default=75.0, ge=0.0)


class PushTestResponse(BaseModel):
    """Response after scheduling or dispatching a synthetic Web Push test."""

    model_config = ConfigDict(extra="forbid")

    event_id: str
    status: Literal["scheduled", "dispatched", "no_active_devices", "push_disabled"]
    scheduled_for: datetime
    is_synthetic: bool = True
    accepted_devices: int = 0
    failed_devices: int = 0
    message: str


class NotificationEventItem(BaseModel):
    """Persisted notification event record."""

    model_config = ConfigDict(extra="forbid")

    id: str
    cloud_provider: str
    connection_id: str | None = None
    workspace_or_resource_ref: str | None = None
    category: str
    severity: str
    title: str
    body: str
    internal_destination: str
    is_synthetic: bool
    is_read: bool
    outbox_status: str
    deliver_after: datetime
    dispatched_at: datetime | None = None
    event_timestamp: datetime


class NotificationHistoryResponse(BaseModel):
    """Paginated notification history for the authenticated user."""

    model_config = ConfigDict(extra="forbid")

    unread_count: int
    items: list[NotificationEventItem]


class NotificationPreferencesSchema(BaseModel):
    """User desktop & mobile notification preferences."""

    model_config = ConfigDict(extra="forbid")

    desktop_enabled: bool = True
    mobile_enabled: bool = True
    enabled_categories: list[str] = Field(
        default_factory=lambda: [
            "budget_warning",
            "budget_exceeded",
            "cost_anomaly",
            "resource_health",
            "databricks_job_failure",
            "optimization_opportunity",
            "ai_optimization_completed",
            "auth_expiry",
            "sync_failure",
        ]
    )
    minimum_severity: NotificationSeverity = "info"
    quiet_hours_start: str | None = None
    quiet_hours_end: str | None = None
    timezone: str = "UTC"


class UpdateNotificationPreferencesRequest(BaseModel):
    """Partial update for notification preferences."""

    model_config = ConfigDict(extra="forbid")

    desktop_enabled: bool | None = None
    mobile_enabled: bool | None = None
    enabled_categories: list[str] | None = None
    minimum_severity: NotificationSeverity | None = None
    quiet_hours_start: str | None = None
    quiet_hours_end: str | None = None
    timezone: str | None = None

