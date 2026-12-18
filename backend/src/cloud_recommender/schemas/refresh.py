"""Pydantic schemas for customer-configurable automatic & manual refresh (Phase 05.8-G)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field

# Supported intervals in seconds (0 = manual only)
SUPPORTED_INTERVAL_SECONDS: tuple[int, ...] = (
    0,      # Manual only
    300,    # 5 minutes
    600,    # 10 minutes
    900,    # 15 minutes
    1800,   # 30 minutes
    3600,   # 1 hour
    7200,   # 2 hours
    14400,  # 4 hours
    21600,  # 6 hours
    43200,  # 12 hours
    86400,  # 24 hours
)

DEPLOYMENT_DEFAULT_INTERVALS: dict[str, int] = {
    "token_telemetry": 300,
    "estimated_costs": 300,
    "dbu_usage": 300,
    "performance_metrics": 300,
    "jobs_status": 300,
    "query_history": 900,
    "resource_inventory": 3600,
    "compute_inventory": 3600,
    "workspace_discovery": 3600,
    "model_endpoints": 3600,
    "optimization_evaluation": 3600,
    "pricing_catalog": 86400,
    "historical_reconciliation": 86400,
}


class RefreshTriggerType(StrEnum):
    SCHEDULED = "SCHEDULED"
    MANUAL_PAGE = "MANUAL_PAGE"
    MANUAL_TAB = "MANUAL_TAB"
    LOGIN = "LOGIN"
    INITIAL_BACKFILL = "INITIAL_BACKFILL"
    RETRY = "RETRY"
    RECONCILIATION = "RECONCILIATION"


class RefreshExecutionStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    NO_NEW_DATA = "NO_NEW_DATA"
    FAILED = "FAILED"
    BLOCKED_PERMISSION = "BLOCKED_PERMISSION"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"


RefreshMode = Literal["ACTIVE_SESSION_ONLY", "CONTINUOUS"]
RefreshUiState = Literal[
    "ACTIVE",
    "REFRESHING",
    "PAUSED_INACTIVE",
    "PAUSED_MANUALLY",
    "CATCHING_UP",
    "FAILED",
    "PERMISSION_BLOCKED",
]


class CustomerRefreshSettingsSchema(BaseModel):
    tenant_id: str
    auto_refresh_enabled: bool = True
    default_interval_seconds: int = 300
    cost_billing_interval_seconds: int = 300
    token_telemetry_interval_seconds: int = 300
    dbu_interval_seconds: int = 300
    inventory_interval_seconds: int = 3600
    metrics_interval_seconds: int = 300
    optimization_interval_seconds: int = 3600
    refresh_on_login: bool = True
    refresh_mode: RefreshMode = "ACTIVE_SESSION_ONLY"
    heartbeat_interval_seconds: int = 30
    presence_timeout_seconds: int = 90
    hidden_grace_seconds: int = 90
    provider_overrides_json: dict[str, Any] = Field(default_factory=dict)
    connection_overrides_json: dict[str, Any] = Field(default_factory=dict)
    paused_until: datetime | None = None
    data_publication_version: int = 1
    updated_at: datetime | None = None
    effective_intervals: dict[str, int] = Field(default_factory=dict)
    active_sessions_count: int = 0
    refresh_state: RefreshUiState = "PAUSED_INACTIVE"
    next_scheduled_refresh_at: datetime | None = None


class CustomerRefreshSettingsUpdate(BaseModel):
    auto_refresh_enabled: bool | None = None
    default_interval_seconds: int | None = Field(default=None, ge=0, le=604800)
    cost_billing_interval_seconds: int | None = Field(default=None, ge=0, le=604800)
    token_telemetry_interval_seconds: int | None = Field(default=None, ge=0, le=604800)
    dbu_interval_seconds: int | None = Field(default=None, ge=0, le=604800)
    inventory_interval_seconds: int | None = Field(default=None, ge=0, le=604800)
    metrics_interval_seconds: int | None = Field(default=None, ge=0, le=604800)
    optimization_interval_seconds: int | None = Field(default=None, ge=0, le=604800)
    refresh_on_login: bool | None = None
    refresh_mode: RefreshMode | None = None
    heartbeat_interval_seconds: int | None = Field(default=None, ge=10, le=300)
    presence_timeout_seconds: int | None = Field(default=None, ge=30, le=600)
    hidden_grace_seconds: int | None = Field(default=None, ge=0, le=600)
    provider_overrides_json: dict[str, Any] | None = None
    connection_overrides_json: dict[str, Any] | None = None


RefreshKind = Literal["persisted_data", "provider_ingestion"]


class RefreshTriggerRequest(BaseModel):
    trigger_type: RefreshTriggerType = RefreshTriggerType.MANUAL_PAGE
    page_key: str = "overview"
    tab_key: str | None = None
    provider: str | None = None
    connection_id: str | None = None
    data_sources: list[str] = Field(default_factory=lambda: ["resource_inventory"])
    # Phase 05.8-H.2 (D3): persisted_data (any member) reloads authorized persisted/derived data
    # and bumps the publication version without any provider work; provider_ingestion
    # (FinOpsAnalyst/FinOpsAdmin) additionally enqueues eligible scoped jobs, never approving
    # paid SQL (that stays behind the separate approval gate).
    refresh_kind: RefreshKind = "persisted_data"


class RefreshTriggerResponse(BaseModel):
    history_ids: list[str] = Field(default_factory=list)
    coalesced: bool = False
    status: str
    data_publication_version: int
    message: str
    triggered_at: datetime
    refresh_kind: RefreshKind = "persisted_data"
    enqueued_job_ids: list[str] = Field(default_factory=list)
    approval_required_sources: list[str] = Field(default_factory=list)
    not_provider_sources: list[str] = Field(default_factory=list)


class RefreshHistoryItem(BaseModel):
    id: str
    tenant_id: str
    provider: str
    connection_id: str
    data_source: str
    trigger_type: str
    scheduled_at: datetime | None = None
    started_at: datetime
    completed_at: datetime | None = None
    duration_ms: int | None = None
    records_fetched: int = 0
    records_inserted: int = 0
    records_updated: int = 0
    duplicates_excluded: int = 0
    status: str
    retry_count: int = 0
    error_message: str | None = None


class DataPublicationVersionResponse(BaseModel):
    tenant_id: str
    data_publication_version: int
    auto_refresh_enabled: bool
    refresh_mode: RefreshMode = "ACTIVE_SESSION_ONLY"
    refresh_state: RefreshUiState = "PAUSED_INACTIVE"
    active_sessions_count: int = 0
    paused_until: datetime | None = None
    updated_at: datetime | None = None
    next_scheduled_refresh_at: datetime | None = None
    last_refresh_by_source: dict[str, dict[str, Any]] = Field(default_factory=dict)


class PresenceHeartbeatRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    visibility_state: Literal["visible", "hidden", "closing"] = "visible"


class PresenceHeartbeatResponse(BaseModel):
    tenant_id: str
    session_id: str
    active_sessions_count: int
    refresh_state: RefreshUiState
    expires_at: datetime
    login_catchup_triggered: bool = False
    data_publication_version: int
    next_scheduled_refresh_at: datetime | None = None


class PresenceLogoutRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
