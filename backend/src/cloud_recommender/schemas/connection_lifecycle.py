"""Shared contracts for multicloud connection lifecycle and capability registry (Phase 05.8-D)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, SecretStr


class ProviderCategory(StrEnum):
    """Canonical four-category provider model."""

    NATIVE_AZURE = "NATIVE_AZURE"
    NATIVE_AWS = "NATIVE_AWS"
    AZURE_DATABRICKS = "AZURE_DATABRICKS"
    AWS_DATABRICKS = "AWS_DATABRICKS"


def map_provider_category(provider: str, cloud: str | None = None) -> ProviderCategory:
    """Map legacy persistence provider values to the canonical 4-category enum."""
    p = (provider or "").strip().lower()
    c = (cloud or "").strip().lower()
    if p == "azure":
        return ProviderCategory.NATIVE_AZURE
    if p == "aws":
        return ProviderCategory.NATIVE_AWS
    if p == "databricks":
        return ProviderCategory.AWS_DATABRICKS if c == "aws" else ProviderCategory.AZURE_DATABRICKS
    raise ValueError(f"Unsupported FinOps provider category: {provider!r} (cloud={cloud!r})")


class ConnectionStatus(StrEnum):
    """Persistent 12-state connection health & authentication status."""

    NOT_CONFIGURED = "NOT_CONFIGURED"
    VALIDATING = "VALIDATING"
    CONNECTED = "CONNECTED"
    PARTIAL_ACCESS = "PARTIAL_ACCESS"
    REAUTH_REQUIRED = "REAUTH_REQUIRED"
    CREDENTIAL_EXPIRING = "CREDENTIAL_EXPIRING"
    CREDENTIAL_EXPIRED = "CREDENTIAL_EXPIRED"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    RATE_LIMITED = "RATE_LIMITED"
    NETWORK_ERROR = "NETWORK_ERROR"
    DISABLED = "DISABLED"
    ERROR = "ERROR"


class CapabilityState(StrEnum):
    """8-state independent capability discovery classification."""

    AVAILABLE = "AVAILABLE"
    NO_DATA = "NO_DATA"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    NOT_CONFIGURED = "NOT_CONFIGURED"
    UNSUPPORTED = "UNSUPPORTED"
    TEMPORARILY_UNAVAILABLE = "TEMPORARILY_UNAVAILABLE"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    NOT_TESTED = "NOT_TESTED"


STANDARD_CAPABILITIES: tuple[str, ...] = (
    "authentication",
    "account_discovery",
    "resource_inventory",
    "cost_and_billing",
    "pricing",
    "utilization_metrics",
    "ai_model_discovery",
    "token_telemetry",
    "historical_usage",
    "query_history",
    "job_execution",
    "optimization_evidence",
    "anomaly_detection_inputs",
    "invoice_reconciliation",
)


class ConnectionCapabilityItem(BaseModel):
    """Single capability check result without exposing secrets."""

    capability_key: str
    status: CapabilityState
    detail_message: str | None = None
    checked_at: datetime | None = None


class ExternalIdResponse(BaseModel):
    """Platform-generated unique External ID for AWS Cross-Account AssumeRole onboarding."""

    external_id: str
    platform_principal_arn: str | None = None
    tenant_id: str | None = (
        None  # None for identities without an Entra tenant claim (dev/local app auth)
    )
    generated_at: datetime


class RotateCredentialsRequest(BaseModel):
    """Atomic credential rotation request (secrets never echoed back)."""

    auth_method: str | None = None
    azure_tenant_id: str | None = None
    azure_client_id: str | None = None
    azure_client_secret: SecretStr | None = None
    azure_certificate_pem: SecretStr | None = None
    aws_access_key_id: str | None = None
    aws_secret_access_key: SecretStr | None = None
    aws_session_token: SecretStr | None = None
    aws_role_arn: str | None = None
    aws_external_id: str | None = None
    databricks_pat: SecretStr | None = None
    oauth_client_id: str | None = None
    oauth_client_secret: SecretStr | None = None
    credential_expires_at: datetime | None = None


class ConnectionLifecycleActionResponse(BaseModel):
    """Sanitized response for rotate / disable / enable / archive / revalidate actions."""

    connection_id: str
    status: ConnectionStatus
    authentication_status: ConnectionStatus
    credential_version: int = 1
    credential_expires_at: datetime | None = None
    disabled_at: datetime | None = None
    archived_at: datetime | None = None
    capabilities: list[ConnectionCapabilityItem] = Field(default_factory=list)
    message: str = ""
    details: dict[str, Any] = Field(default_factory=dict)
