"""API routes for centralized infrastructure monitoring, historical telemetry, and log intelligence."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field

from cloud_recommender.api.connection_deps import get_connection_manager
from cloud_recommender.core.auth import AuthenticatedUser, get_current_user, owner_key_for
from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.schemas.common import CloudProvider
from cloud_recommender.schemas.monitoring import (
    LogSearchResponse,
    LogSeverity,
    MonitoringOverviewResponse,
    MonitoringQueryRequest,
    ResourceDetailMonitoringResponse,
    TimeWindowPreset,
)
from cloud_recommender.schemas.token_economics import TokenEconomicsSummary
from cloud_recommender.services.connections.connection_manager import ConnectionManager
from cloud_recommender.services.inventory.aws_inventory import AwsInventoryService
from cloud_recommender.services.inventory.azure_inventory import AzureInventoryService
from cloud_recommender.services.inventory.gcp_inventory import GcpInventoryService
from cloud_recommender.services.monitoring.capability_probe import probe_azure_monitoring
from cloud_recommender.services.monitoring.monitoring_service import CentralizedMonitoringService

router = APIRouter(prefix="/monitoring", tags=["Centralized Monitoring & Telemetry"])

CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
Manager = Annotated[ConnectionManager, Depends(get_connection_manager)]


def get_monitoring_service(
    settings: Settings = Depends(get_settings),
) -> CentralizedMonitoringService:
    azure_service = AzureInventoryService(settings=settings)
    gcp_service = GcpInventoryService(settings=settings)
    aws_service = AwsInventoryService(settings=settings)
    return CentralizedMonitoringService(
        settings=settings,
        azure_service=azure_service,
        gcp_service=gcp_service,
        aws_service=aws_service,
    )


class LogSearchRequest(BaseModel):
    """Payload for bounded and filtered log search."""

    provider: CloudProvider = Field(
        default=CloudProvider.AZURE, description="Target cloud provider."
    )
    scope_id: str = Field(..., description="Target subscription ID or GCP project ID.")
    connection_id: str | None = Field(
        default=None, description="Optional authorized cloud connection ID."
    )
    query: str | None = Field(default=None, description="Search query string.")
    severity: LogSeverity | None = Field(default=None, description="Filter by log severity.")
    resource_id: str | None = Field(default=None, description="Filter by resource ID.")
    time_window: TimeWindowPreset = Field(
        default="7d", description="Selectable historical time window."
    )
    page: int = Field(default=1, ge=1, description="Page number.")
    page_size: int = Field(default=50, ge=1, le=200, description="Results per page.")


@router.post(
    "/overview",
    response_model=MonitoringOverviewResponse,
    status_code=status.HTTP_200_OK,
    summary="Query centralized monitoring KPIs, timeseries metrics, alerts, and recurring errors",
)
async def get_monitoring_overview(
    request: MonitoringQueryRequest,
    user: CurrentUser,
    manager: Manager,
    service: CentralizedMonitoringService = Depends(get_monitoring_service),
) -> MonitoringOverviewResponse:
    """Return high-level infrastructure monitoring overview with KPI strip and timeseries."""
    return await service.get_monitoring_overview(
        request,
        owner_key=owner_key_for(user),
        user=user,
        manager=manager,
    )


@router.post(
    "/resource",
    response_model=ResourceDetailMonitoringResponse,
    status_code=status.HTTP_200_OK,
    summary="Inspect individual service telemetry across 7 diagnostic tabs",
)
async def get_resource_monitoring_detail(
    request: MonitoringQueryRequest,
    user: CurrentUser,
    manager: Manager,
    service: CentralizedMonitoringService = Depends(get_monitoring_service),
) -> ResourceDetailMonitoringResponse:
    """Return comprehensive 7-tab operational and FinOps deep dive for an individual cloud service."""
    return await service.get_resource_monitoring_detail(
        request,
        owner_key=owner_key_for(user),
        user=user,
        manager=manager,
    )


@router.post(
    "/logs",
    response_model=LogSearchResponse,
    status_code=status.HTTP_200_OK,
    summary="Search historical log entries and audit events across the selected cloud scope",
)
async def search_monitoring_logs(
    request: LogSearchRequest,
    user: CurrentUser,
    manager: Manager,
    service: CentralizedMonitoringService = Depends(get_monitoring_service),
) -> LogSearchResponse:
    """Search and filter historical logs with credentials and secrets automatically sanitized."""
    return await service.search_logs(
        provider=request.provider,
        scope_id=request.scope_id,
        query=request.query,
        severity=request.severity,
        resource_id=request.resource_id,
        time_window=request.time_window,
        page=request.page,
        page_size=request.page_size,
        connection_id=request.connection_id,
        owner_key=owner_key_for(user),
        user=user,
        manager=manager,
    )


@router.get(
    "/sources",
    status_code=status.HTTP_200_OK,
    summary="Query active telemetry data sources and connection status",
)
async def get_monitoring_sources(
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Report monitoring capabilities that were actually probed with read-only calls.

    Nothing is inferred from environment variables. Each capability carries the result of a real
    read-only request (AVAILABLE, NO_DATA, ACCESS_DENIED, UNAVAILABLE, ERROR, NOT_PROBED) with the
    exact HTTP status. Retention is not reported by these APIs, so it is never stated.
    """
    azure = await probe_azure_monitoring(settings)
    gcp_configured = bool(settings.gcp_access_token or settings.google_application_credentials)
    return {
        "azure_monitor": azure,
        "gcp_monitoring": {
            "status": "not_probed" if gcp_configured else "not_authenticated",
            "is_live": False,
            "capabilities": [],
            "retention_days": None,
            "probes": [],
            "message": (
                "GCP credentials are configured but GCP monitoring was not probed by this endpoint."
                if gcp_configured
                else "No GCP credentials are configured; nothing was probed."
            ),
        },
        "policy": "Read-Only / Zero-Execution Enforced",
    }


@router.post(
    "/token-economics",
    response_model=TokenEconomicsSummary,
    status_code=status.HTTP_200_OK,
    summary="Query AI model token consumption, rate meters, and cost telemetry",
)
async def get_token_economics(
    request: MonitoringQueryRequest,
    service: CentralizedMonitoringService = Depends(get_monitoring_service),
) -> TokenEconomicsSummary:
    """Calculate token consumption, model breakdown, and estimated AI costs with official rate meters."""
    return await service.get_token_economics(request)
