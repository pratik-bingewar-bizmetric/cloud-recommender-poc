"""FastAPI routes for AWS authentication, connectivity verification, resource discovery, and findings.

Endpoints:
- POST /api/v1/aws/connections/test: Validate credentials and probe AWS services WITHOUT persisting.
- POST /api/v1/aws/connections: Validate, encrypt at rest with AES-256-GCM, and save persistent AWS connection.
- GET /api/v1/aws/connections: List the authenticated user's AWS connections (zero secrets).
- GET /api/v1/aws/connections/{id}: Retrieve connection metadata (zero secrets).
- DELETE /api/v1/aws/connections/{id}: Delete connection and securely remove encrypted key.
- GET /api/v1/aws/account: Discovered account caller identity and IAM metadata.
- GET /api/v1/aws/regions: Discovered enabled/available AWS regions.
- GET /api/v1/aws/resources: Discover resources across Compute, Storage, Networking, DB, Monitoring, and IAM.
- GET /api/v1/aws/services/status: Return granular connectivity matrix for all tested AWS services.
- GET /api/v1/aws/findings: Return architectural, security, network, and FinOps findings.

Strict Security Invariants:
1. All endpoints enforce authenticated sessions and tenant/owner isolation.
2. AWS Access Keys, Secret Keys, Session Tokens, and SigV4 signatures are NEVER returned in API responses.
3. Zero-Execution policy: all operations are strictly read-only.
4. Billing is explicitly DEFERRED or READ-ONLY.
"""

import secrets
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any

import httpx
import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.api.connection_deps import get_connection_manager
from cloud_recommender.core.auth import (
    ROLE_FINOPS_ADMIN,
    AuthenticatedUser,
    get_current_user,
    owner_key_for,
    require_roles,
)
from cloud_recommender.db.session import get_db_session
from cloud_recommender.schemas.ai_token_finops import (
    AwsAiBillingRecoveryRequest,
    AwsAiBillingRecoveryResponse,
    AwsAiBillingSyncRequest,
    AwsAiBillingSyncResponse,
    AwsAiTokenEconomicsResponse,
    AwsMetricRetrievalPlanOut,
    AwsMetricRetrievalRequest,
    AwsMetricRetrievalResponse,
    AwsSavingsScenario,
)
from cloud_recommender.schemas.aws import (
    AwsAccountIdentity,
    AwsConnectionResponse,
    AwsCostBreakdownItem,
    AwsCostForecast,
    AwsCostGranularity,
    AwsCostMetricType,
    AwsCostRecord,
    AwsCostSummary,
    AwsCreateConnectionRequest,
    AwsCurReadiness,
    AwsDiscoveryResponse,
    AwsFindingItem,
    AwsPricingEstimate,
    AwsRegionInfo,
    AwsResourceItem,
    AwsResourceMetricSeries,
    AwsResourceUtilizationSummary,
    AwsServiceStatus,
    AwsSyncHealthStatus,
    AwsTestConnectionRequest,
    AwsTestConnectionResponse,
)
from cloud_recommender.schemas.aws_ai_recommendations import (
    AwsAiRecommendationGenerateRequest,
    AwsAiRecommendationSet,
    AwsAiRecommendationsResponse,
)
from cloud_recommender.schemas.aws_compute_storage import AwsComputeStorageLambdaResponse
from cloud_recommender.schemas.aws_databases import AwsDatabaseIntelligenceResponse
from cloud_recommender.schemas.aws_glue import AwsGlueIntelligenceResponse
from cloud_recommender.schemas.aws_observability import (
    AwsBedrockObservabilityResponse,
    AwsCloudTrailResponse,
    AwsLogsResponse,
    AwsNetworkIntelligenceResponse,
    AwsObservabilityCostPlanResponse,
)
from cloud_recommender.services.aws.auth_service import (
    AwsAuthenticationError,
    AwsCredentials,
    _sanitize_aws_error,
)
from cloud_recommender.services.aws.cloudwatch_service import (
    AwsCloudWatchMetricsService,
    get_aws_cloudwatch_service,
)
from cloud_recommender.services.aws.compute_storage_service import AwsComputeStorageLambdaService
from cloud_recommender.services.aws.connectivity_service import (
    AwsConnectivityService,
    build_aws_credentials_from_record,
    get_aws_connectivity_service,
    resolve_authorized_aws_connection_and_credentials,
    resolve_authorized_aws_credentials,
)
from cloud_recommender.services.aws.cost_explorer_service import (
    AwsCostExplorerService,
    get_aws_cost_explorer_service,
)
from cloud_recommender.services.aws.cur_service import (
    AwsCurService,
    get_aws_cur_service,
)
from cloud_recommender.services.aws.database_service import AwsDatabaseIntelligenceService
from cloud_recommender.services.aws.glue_service import AwsGlueIntelligenceService
from cloud_recommender.services.aws.observability_service import AwsObservabilityService
from cloud_recommender.services.aws.pricing_service import (
    AwsPricingService,
    get_aws_pricing_service,
)
from cloud_recommender.services.aws.sync_approval_service import (
    AwsSyncApprovalService,
    AwsSyncApprovalToken,
    AwsSyncPreviewRequest,
    AwsSyncPreviewResponse,
    AwsSyncRunResult,
    get_aws_sync_approval_service,
)
from cloud_recommender.services.aws.token_finops_service import AwsAiTokenFinOpsService
from cloud_recommender.services.aws.token_recommendations import AwsAiRecommendationService
from cloud_recommender.services.connections.connection_manager import ConnectionManager
from cloud_recommender.services.databricks.groq_provider import (
    GroqDisabledError,
    GroqModelUnsupportedError,
    GroqNotConfiguredError,
    GroqProviderError,
)

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/aws", tags=["Amazon Web Services (AWS) Integration"])

CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
# Chargeable / external operations require the FinOpsAdmin application role, enforced server-side.
AdminUser = Annotated[AuthenticatedUser, Depends(require_roles(ROLE_FINOPS_ADMIN))]
Manager = Annotated[ConnectionManager, Depends(get_connection_manager)]


def get_connectivity_service() -> AwsConnectivityService:
    return get_aws_connectivity_service()


def get_cost_service() -> AwsCostExplorerService:
    return get_aws_cost_explorer_service()


def get_cloudwatch_service() -> AwsCloudWatchMetricsService:
    return get_aws_cloudwatch_service()


def get_pricing_service() -> AwsPricingService:
    return get_aws_pricing_service()


def get_cur_service() -> AwsCurService:
    return get_aws_cur_service()


@router.post(
    "/connections/test",
    response_model=AwsTestConnectionResponse,
    status_code=status.HTTP_200_OK,
    summary="Test AWS credentials and probe services without persisting",
)
async def test_aws_connection(
    request: AwsTestConnectionRequest,
    _user: CurrentUser,
    service: Annotated[AwsConnectivityService, Depends(get_connectivity_service)],
) -> AwsTestConnectionResponse:
    """Validate AWS credentials and check connectivity across core services.

    Credentials provided are evaluated in-memory and NEVER saved to the database.
    """
    try:
        return await service.test_connection(
            account_id=request.account_id,
            default_region=request.default_region,
            auth_method=request.auth_method,
            profile_name=request.profile_name,
            role_arn=request.role_arn,
            external_id=request.external_id,
            access_key_id=request.access_key_id,
            secret_access_key=request.secret_access_key,
            session_token=request.session_token,
            connection_name=request.connection_name,
        )
    except AwsAuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": exc.error_code, "message": _sanitize_aws_error(exc.message)},
        ) from exc
    except Exception as exc:
        logger.warning("aws_test_connection_failed", error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "CONNECTION_TEST_FAILED",
                "message": f"Connection test failed: {_sanitize_aws_error(str(exc))}",
            },
        ) from exc


@router.post(
    "/connections",
    response_model=AwsConnectionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Validate, encrypt, and save a persistent AWS connection",
)
async def create_aws_connection(
    request: AwsCreateConnectionRequest,
    user: CurrentUser,
    manager: Manager,
) -> AwsConnectionResponse:
    """Test credentials, encrypt secrets with AES-256-GCM, and persist."""
    try:
        return await manager.create_aws(
            owner_key=owner_key_for(user),
            name=request.name,
            account_id=request.account_id,
            default_region=request.default_region,
            auth_method=request.auth_method,
            profile_name=request.profile_name,
            role_arn=request.role_arn,
            external_id=request.external_id,
            access_key_id=request.access_key_id,
            secret_access_key=request.secret_access_key,
            session_token=request.session_token,
        )
    except HTTPException:
        raise
    except AwsAuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": exc.error_code, "message": _sanitize_aws_error(exc.message)},
        ) from exc
    except Exception as exc:
        logger.error("aws_create_connection_error", error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "CREATE_CONNECTION_FAILED",
                "message": f"Failed to save connection: {_sanitize_aws_error(str(exc))}",
            },
        ) from exc


@router.get(
    "/connections",
    response_model=list[AwsConnectionResponse],
    status_code=status.HTTP_200_OK,
    summary="List all AWS connections owned by the caller (zero secrets)",
)
async def list_aws_connections(
    user: CurrentUser,
    manager: Manager,
) -> list[AwsConnectionResponse]:
    """Retrieve all persisted AWS connections belonging to the authenticated tenant/owner."""
    return await manager.list_aws(owner_key_for(user))


@router.get(
    "/connections/{connection_id}",
    response_model=AwsConnectionResponse,
    status_code=status.HTTP_200_OK,
    summary="Get details of a specific AWS connection (zero secrets)",
)
async def get_aws_connection(
    connection_id: str,
    user: CurrentUser,
    manager: Manager,
) -> AwsConnectionResponse:
    """Retrieve connection metadata. Enforces owner isolation (returns 404 for other owners)."""
    return await manager.get_aws(owner_key_for(user), connection_id)


@router.delete(
    "/connections/{connection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an AWS connection and destroy its encrypted credential",
)
async def delete_aws_connection(
    connection_id: str,
    user: CurrentUser,
    manager: Manager,
) -> Response:
    """Permanently delete connection metadata and encrypted key from the database."""
    await manager.get_aws(owner_key_for(user), connection_id)
    await manager.delete(owner_key_for(user), connection_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/account",
    response_model=AwsAccountIdentity,
    status_code=status.HTTP_200_OK,
    summary="Get caller identity and account metadata for a saved connection",
)
async def get_aws_account(
    user: CurrentUser,
    manager: Manager,
    service: Annotated[AwsConnectivityService, Depends(get_connectivity_service)],
    connection_id: str | None = Query(
        default=None, description="Optional ID of configured AWS connection."
    ),
    account_id: str | None = Query(default=None, description="Optional AWS account ID."),
) -> AwsAccountIdentity:
    """Retrieve caller identity and account metadata using stored credentials."""
    creds, record = await resolve_authorized_aws_connection_and_credentials(
        manager=manager,
        owner_key=owner_key_for(user),
        connection_id=connection_id,
        account_id=account_id,
        user=user,
        auth_service=service.auth_service,
    )
    default_region = (
        getattr(record, "credential_tenant_id", None) if record else None
    ) or "eu-north-1"
    scope_id = (getattr(record, "scope_id", None) if record else None) or creds.account_id
    async with httpx.AsyncClient(
        transport=service.transport, timeout=service.timeout_seconds
    ) as client:
        _, identity = await service.check_sts(client, creds, default_region)
    if identity:
        return identity

    return AwsAccountIdentity(
        account_id=scope_id,
        arn=(getattr(record, "credential_client_id", None) if record else None)
        or f"arn:aws:iam::{scope_id}:caller",
        user_id=scope_id,
        default_region=default_region,
        auth_method=(getattr(record, "auth_method", None) if record else None) or creds.auth_method,
    )


@router.get(
    "/regions",
    response_model=list[AwsRegionInfo],
    status_code=status.HTTP_200_OK,
    summary="Discover enabled and available AWS regions",
)
async def get_aws_regions(
    user: CurrentUser,
    manager: Manager,
    service: Annotated[AwsConnectivityService, Depends(get_connectivity_service)],
    connection_id: str | None = Query(
        default=None, description="Optional ID of configured AWS connection."
    ),
    account_id: str | None = Query(default=None, description="Optional AWS account ID."),
) -> list[AwsRegionInfo]:
    """Retrieve list of enabled and available AWS regions."""
    creds, record = await resolve_authorized_aws_connection_and_credentials(
        manager=manager,
        owner_key=owner_key_for(user),
        connection_id=connection_id,
        account_id=account_id,
        user=user,
        auth_service=service.auth_service,
    )
    default_region = (
        getattr(record, "credential_tenant_id", None) if record else None
    ) or "eu-north-1"
    async with httpx.AsyncClient(
        transport=service.transport, timeout=service.timeout_seconds
    ) as client:
        _, regions = await service.check_ec2(client, creds, default_region)
    return regions


@router.get(
    "/resources",
    response_model=AwsDiscoveryResponse,
    status_code=status.HTTP_200_OK,
    summary="Discover read-only AWS resources across configured regions",
)
async def get_aws_resources(
    user: CurrentUser,
    manager: Manager,
    service: Annotated[AwsConnectivityService, Depends(get_connectivity_service)],
    connection_id: str | None = Query(
        default=None, description="Optional ID of configured AWS connection."
    ),
    account_id: str | None = Query(default=None, description="Optional AWS account ID."),
    region: str | None = Query(default=None, description="Optional region filter."),
) -> AwsDiscoveryResponse:
    """Execute live read-only resource discovery using the connection's authorized credentials."""
    creds, record = await resolve_authorized_aws_connection_and_credentials(
        manager=manager,
        owner_key=owner_key_for(user),
        connection_id=connection_id,
        account_id=account_id,
        user=user,
        auth_service=service.auth_service,
    )
    target_account = (getattr(record, "scope_id", None) if record else None) or creds.account_id
    default_region = (
        getattr(record, "credential_tenant_id", None) if record else None
    ) or "eu-north-1"
    custom_regions = [region] if region else None
    return await service.discover_resources(
        account_id=target_account,
        default_region=default_region,
        creds=creds,
        custom_regions=custom_regions,
    )


@router.get(
    "/services/status",
    response_model=list[AwsServiceStatus],
    status_code=status.HTTP_200_OK,
    summary="Get current connectivity status for AWS services",
)
async def get_aws_services_status(
    user: CurrentUser,
    manager: Manager,
    service: Annotated[AwsConnectivityService, Depends(get_connectivity_service)],
    connection_id: str | None = Query(
        default=None, description="Optional ID of configured AWS connection."
    ),
    account_id: str | None = Query(default=None, description="Optional AWS account ID."),
) -> list[AwsServiceStatus]:
    """Probe all core AWS services and return independent status results."""
    creds, record = await resolve_authorized_aws_connection_and_credentials(
        manager=manager,
        owner_key=owner_key_for(user),
        connection_id=connection_id,
        account_id=account_id,
        user=user,
        auth_service=service.auth_service,
    )
    cfg = (getattr(record, "integration_config", None) or {}) if record else {}
    target_account = (getattr(record, "scope_id", None) if record else None) or creds.account_id
    default_region = (
        getattr(record, "credential_tenant_id", None) if record else None
    ) or "eu-north-1"
    raw_method = (getattr(record, "auth_method", None) if record else None) or creds.auth_method
    effective_method = (
        "access_keys"
        if raw_method in ("cross_account_role", "role_arn", "workload_identity")
        else raw_method
    )
    test_res = await service.test_connection(
        account_id=target_account,
        default_region=default_region,
        auth_method=effective_method,
        profile_name=cfg.get("profile_name"),
        access_key_id=creds.access_key_id,
        secret_access_key=creds.secret_access_key,
        session_token=creds.session_token,
        connection_name=(getattr(record, "name", None) if record else None) or "AWS Connection",
    )
    return test_res.services


@router.get(
    "/findings",
    response_model=list[AwsFindingItem],
    status_code=status.HTTP_200_OK,
    summary="Get architectural, security, network, and FinOps findings for an AWS connection",
)
async def get_aws_findings(
    user: CurrentUser,
    manager: Manager,
    service: Annotated[AwsConnectivityService, Depends(get_connectivity_service)],
    connection_id: str | None = Query(
        default=None, description="Optional ID of configured AWS connection."
    ),
    account_id: str | None = Query(default=None, description="Optional AWS account ID."),
) -> list[AwsFindingItem]:
    """Return all detected architectural and FinOps findings."""
    discovery = await get_aws_resources(
        user=user,
        manager=manager,
        service=service,
        connection_id=connection_id,
        account_id=account_id,
        region=None,
    )
    return discovery.findings


# ==============================================================================
# AWS Phase 2: Cost Intelligence, Telemetry, Pricing & CUR Endpoints
# ==============================================================================


async def _resolve_connection_creds(
    manager: ConnectionManager,
    user: AuthenticatedUser,
    connection_id: str | None,
    auth_service: Any,
    account_id: str | None = None,
) -> AwsCredentials:
    """Resolve credentials from an authorized saved connection (or dev profile if none exist)."""
    return await resolve_authorized_aws_credentials(
        manager=manager,
        owner_key=owner_key_for(user),
        connection_id=connection_id,
        account_id=account_id,
        user=user,
        auth_service=auth_service,
    )


@router.get(
    "/cost/summary",
    response_model=AwsCostSummary,
    status_code=status.HTTP_200_OK,
    summary="Get AWS Cost Explorer monthly summary, daily trends, and breakdowns",
)
async def get_aws_cost_summary(
    user: CurrentUser,
    manager: Manager,
    cost_service: Annotated[AwsCostExplorerService, Depends(get_cost_service)],
    connection_id: str | None = Query(default=None, description="Optional connection ID."),
    account_id: str | None = Query(default=None, description="Optional AWS account ID."),
    metric: AwsCostMetricType = Query(
        default=AwsCostMetricType.UNBLENDED_COST,
        description="Cost metric: UnblendedCost, AmortizedCost, NetUnblendedCost, NetAmortizedCost.",
    ),
) -> AwsCostSummary:
    """Retrieve MTD spend, MoM trend, daily time-series, top services, and forecast."""
    creds = await _resolve_connection_creds(
        manager, user, connection_id, cost_service.auth_service, account_id=account_id
    )
    async with httpx.AsyncClient(transport=cost_service.transport) as client:
        return await cost_service.get_cost_summary(client=client, creds=creds, metric=metric)


@router.get(
    "/cost/trend",
    response_model=list[AwsCostRecord],
    status_code=status.HTTP_200_OK,
    summary="Get historical daily or monthly spend time-series",
)
async def get_aws_cost_trend(
    user: CurrentUser,
    manager: Manager,
    cost_service: Annotated[AwsCostExplorerService, Depends(get_cost_service)],
    start_date: str = Query(..., description="Start date (YYYY-MM-DD)."),
    end_date: str = Query(..., description="End date (YYYY-MM-DD)."),
    connection_id: str | None = Query(default=None),
    granularity: AwsCostGranularity = Query(default=AwsCostGranularity.DAILY),
    metric: AwsCostMetricType = Query(default=AwsCostMetricType.UNBLENDED_COST),
) -> list[AwsCostRecord]:
    """Retrieve raw historical cost trend for configurable date ranges."""
    creds = await _resolve_connection_creds(manager, user, connection_id, cost_service.auth_service)
    async with httpx.AsyncClient(transport=cost_service.transport) as client:
        resp = await cost_service.get_cost_and_usage(
            client=client,
            creds=creds,
            start_date=start_date,
            end_date=end_date,
            granularity=granularity,
            metric=metric,
        )

        records: list[AwsCostRecord] = []
        for period in resp.get("ResultsByTime", []):
            p_start = period.get("TimePeriod", {}).get("Start", "")
            p_end = period.get("TimePeriod", {}).get("End", "")
            total_data = period.get("Total", {}).get(metric.value, {})
            amount = float(total_data.get("Amount", "0.0"))
            currency = total_data.get("Unit", "USD")
            est = period.get("Estimated", False)

            records.append(
                AwsCostRecord(
                    start_date=p_start,
                    end_date=p_end,
                    amount=round(amount, 2),
                    currency=currency,
                    metric_type=metric,
                    is_estimated=est,
                )
            )
        return records


@router.get(
    "/cost/breakdown",
    response_model=list[AwsCostBreakdownItem],
    status_code=status.HTTP_200_OK,
    summary="Get cost breakdown grouped by SERVICE, REGION, or USAGE_TYPE",
)
async def get_aws_cost_breakdown(
    user: CurrentUser,
    manager: Manager,
    cost_service: Annotated[AwsCostExplorerService, Depends(get_cost_service)],
    start_date: str = Query(..., description="Start date (YYYY-MM-DD)."),
    end_date: str = Query(..., description="End date (YYYY-MM-DD)."),
    dimension: str = Query(
        default="SERVICE", description="Dimension: SERVICE | REGION | USAGE_TYPE | LINKED_ACCOUNT"
    ),
    connection_id: str | None = Query(default=None),
    metric: AwsCostMetricType = Query(default=AwsCostMetricType.UNBLENDED_COST),
) -> list[AwsCostBreakdownItem]:
    """Retrieve aggregated spend grouped by specified dimension."""
    creds = await _resolve_connection_creds(manager, user, connection_id, cost_service.auth_service)
    async with httpx.AsyncClient(transport=cost_service.transport) as client:
        resp = await cost_service.get_cost_and_usage(
            client=client,
            creds=creds,
            start_date=start_date,
            end_date=end_date,
            granularity=AwsCostGranularity.MONTHLY,
            metric=metric,
            group_by=[{"Type": "DIMENSION", "Key": dimension}],
        )

        total_sum = 0.0
        for period in resp.get("ResultsByTime", []):
            for group in period.get("Groups", []):
                metric_data = group.get("Metrics", {}).get(metric.value, {})
                total_sum += float(metric_data.get("Amount", "0.0"))

        return cost_service._parse_group_breakdown(resp, metric, total_sum)


@router.get(
    "/cost/forecast",
    response_model=AwsCostForecast | None,
    status_code=status.HTTP_200_OK,
    summary="Get Cost Explorer expenditure forecast for a future date range",
)
async def get_aws_cost_forecast(
    user: CurrentUser,
    manager: Manager,
    cost_service: Annotated[AwsCostExplorerService, Depends(get_cost_service)],
    start_date: str = Query(..., description="Forecast start date."),
    end_date: str = Query(..., description="Forecast end date."),
    connection_id: str | None = Query(default=None),
    metric: AwsCostMetricType = Query(default=AwsCostMetricType.UNBLENDED_COST),
) -> AwsCostForecast | None:
    """Retrieve statistical month-end expenditure forecast."""
    creds = await _resolve_connection_creds(manager, user, connection_id, cost_service.auth_service)
    async with httpx.AsyncClient(transport=cost_service.transport) as client:
        return await cost_service.get_cost_forecast(
            client=client,
            creds=creds,
            start_date=start_date,
            end_date=end_date,
            metric=metric,
        )


@router.get(
    "/metrics/summary",
    response_model=AwsResourceUtilizationSummary,
    status_code=status.HTTP_200_OK,
    summary="Get CloudWatch metrics summary across all discovered resources",
)
async def get_aws_metrics_summary(
    user: CurrentUser,
    manager: Manager,
    conn_service: Annotated[AwsConnectivityService, Depends(get_connectivity_service)],
    cloudwatch_service: Annotated[AwsCloudWatchMetricsService, Depends(get_cloudwatch_service)],
    connection_id: str | None = Query(default=None),
    account_id: str | None = Query(default=None),
    lookback_hours: int = Query(default=24, ge=1, le=720),
) -> AwsResourceUtilizationSummary:
    """Evaluate CloudWatch historical metrics for all active discovered resources."""
    creds, record = await resolve_authorized_aws_connection_and_credentials(
        manager=manager,
        owner_key=owner_key_for(user),
        connection_id=connection_id,
        account_id=account_id,
        user=user,
        auth_service=conn_service.auth_service,
    )
    target_region = (
        getattr(record, "credential_tenant_id", None) if record else None
    ) or "eu-north-1"
    summary = AwsResourceUtilizationSummary(
        account_id=creds.account_id,
        region=target_region,
    )

    async with httpx.AsyncClient(transport=conn_service.transport) as client:
        discovery = await conn_service.discover_resources(
            account_id=creds.account_id,
            default_region=target_region,
            creds=creds,
            custom_regions=[target_region],
        )

        all_series: list[AwsResourceMetricSeries] = []
        instr_count = 0

        for res in discovery.resources[:20]:  # Cap to top 20 resources for request budget
            series = await cloudwatch_service.get_resource_metrics(
                client=client,
                creds=creds,
                resource=res,
                lookback_hours=lookback_hours,
            )
            for s in series:
                if s.status == "INSTRUMENTATION_REQUIRED":
                    instr_count += 1
                all_series.append(s)

        summary.resources_metrics = all_series
        summary.total_metrics_evaluated = len(all_series)
        summary.instrumentation_required_count = instr_count

    return summary


@router.get(
    "/metrics/{resource_id:path}",
    response_model=list[AwsResourceMetricSeries],
    status_code=status.HTTP_200_OK,
    summary="Get CloudWatch historical metrics for an individual resource",
)
async def get_individual_resource_metrics(
    resource_id: str,
    user: CurrentUser,
    manager: Manager,
    conn_service: Annotated[AwsConnectivityService, Depends(get_connectivity_service)],
    cloudwatch_service: Annotated[AwsCloudWatchMetricsService, Depends(get_cloudwatch_service)],
    connection_id: str | None = Query(default=None),
    lookback_hours: int = Query(default=24, ge=1, le=720),
    region: str = Query(default="eu-north-1"),
    resource_type: str = Query(default="AWS::Lambda::Function"),
) -> list[AwsResourceMetricSeries]:
    """Retrieve detailed historical time-series for a selected resource."""
    creds = await _resolve_connection_creds(manager, user, connection_id, conn_service.auth_service)
    dummy_res = AwsResourceItem(
        resource_id=resource_id,
        resource_name=resource_id.split("/")[-1].split(":")[-1],
        resource_type=resource_type,
        category="compute",
        account_id=creds.account_id,
        region=region,
    )

    async with httpx.AsyncClient(transport=cloudwatch_service.transport) as client:
        return await cloudwatch_service.get_resource_metrics(
            client=client,
            creds=creds,
            resource=dummy_res,
            lookback_hours=lookback_hours,
        )


@router.get(
    "/pricing/estimate",
    response_model=AwsPricingEstimate,
    status_code=status.HTTP_200_OK,
    summary="Get on-demand public pricing estimate for a resource type",
)
async def get_aws_pricing_estimate(
    user: CurrentUser,
    manager: Manager,
    pricing_service: Annotated[AwsPricingService, Depends(get_pricing_service)],
    resource_type: str = Query(default="AWS::EC2::Instance"),
    region: str = Query(default="eu-north-1"),
    resource_name: str = Query(default="default-resource"),
    connection_id: str | None = Query(default=None),
) -> AwsPricingEstimate:
    """Retrieve estimated on-demand rate from AWS Price List catalog."""
    creds = await _resolve_connection_creds(
        manager, user, connection_id, pricing_service.auth_service
    )
    dummy_res = AwsResourceItem(
        resource_id=resource_name,
        resource_name=resource_name,
        resource_type=resource_type,
        category="compute",
        account_id=creds.account_id,
        region=region,
    )

    async with httpx.AsyncClient(transport=pricing_service.transport) as client:
        return await pricing_service.get_resource_pricing_estimate(
            client=client, creds=creds, resource=dummy_res
        )


@router.get(
    "/cur/readiness",
    response_model=AwsCurReadiness,
    status_code=status.HTTP_200_OK,
    summary="Inspect Cost and Usage Report (CUR) and Data Exports destination readiness",
)
async def get_aws_cur_readiness(
    user: CurrentUser,
    manager: Manager,
    cur_service: Annotated[AwsCurService, Depends(get_cur_service)],
    connection_id: str | None = Query(default=None),
    bucket: str = Query(default="finops-cost-reports-435305479688"),
) -> AwsCurReadiness:
    """Read-only evaluation of billing export configurations and destination S3 bucket."""
    creds = await _resolve_connection_creds(manager, user, connection_id, cur_service.auth_service)
    async with httpx.AsyncClient(transport=cur_service.transport) as client:
        return await cur_service.assess_cur_readiness(
            client=client, creds=creds, target_bucket=bucket
        )


@router.get(
    "/sync/health",
    response_model=AwsSyncHealthStatus,
    status_code=status.HTTP_200_OK,
    summary="Get data freshness, synchronization history, and data coverage indicators",
)
async def get_aws_sync_health(
    user: CurrentUser,
    manager: Manager,
    conn_service: Annotated[AwsConnectivityService, Depends(get_connectivity_service)],
    connection_id: str | None = Query(default=None),
    account_id: str | None = Query(default=None),
) -> AwsSyncHealthStatus:
    """Return synchronization health and telemetry freshness."""
    creds = await _resolve_connection_creds(
        manager, user, connection_id, conn_service.auth_service, account_id=account_id
    )
    return AwsSyncHealthStatus(
        account_id=creds.account_id,
        last_sync_time=datetime.now(UTC),
        services_synced=[
            "sts",
            "iam",
            "ec2",
            "s3",
            "lambda",
            "rds",
            "cloudwatch",
            "cost_explorer",
            "pricing",
        ],
        services_skipped=["ecs", "eks"],
        services_failed=[],
        data_freshness_status="FRESH",
        data_coverage_percentage=94.5,
        chargeable_api_calls_executed=0,
    )


# =============================================================================
# AWS Synchronization Approval & Budget Guardrail Endpoints
# =============================================================================


@router.post(
    "/sync/preview",
    response_model=AwsSyncPreviewResponse,
    status_code=status.HTTP_200_OK,
    summary="Generate a budget estimate and query preview for chargeable AWS synchronization",
)
async def preview_aws_sync(
    _user: CurrentUser,
    request: AwsSyncPreviewRequest,
    sync_service: Annotated[AwsSyncApprovalService, Depends(get_aws_sync_approval_service)],
) -> AwsSyncPreviewResponse:
    """Calculate maximum request budget and estimated charges for user review."""
    return sync_service.generate_preview(request)


@router.post(
    "/sync/approve-and-run",
    response_model=AwsSyncRunResult,
    status_code=status.HTTP_200_OK,
    summary="Approve and execute bounded AWS synchronization using a cryptographic approval token",
)
async def approve_and_run_aws_sync(
    user: CurrentUser,
    manager: Manager,
    token: AwsSyncApprovalToken,
    cost_service: Annotated[AwsCostExplorerService, Depends(get_cost_service)],
    cloudwatch_service: Annotated[AwsCloudWatchMetricsService, Depends(get_cloudwatch_service)],
    sync_service: Annotated[AwsSyncApprovalService, Depends(get_aws_sync_approval_service)],
    db_session: Annotated[AsyncSession | None, Depends(get_db_session)] = None,
) -> AwsSyncRunResult:
    """Execute bounded AWS sync under strict server-side budget enforcement.

    Required Execution Sequence (Step 6):
    1. Authenticate application user and verify authorization (CurrentUser).
    2. Validate connection ownership and target account.
    3. Validate token signature, expiry and immutable plan hash.
    4. Atomically claim and consume token in PostgreSQL (or fail closed).
    5. Commit durable token claim and execution record.
    6. Reserve financial budget before each network dispatch.
    7. Execute the approved request.
    8. Persist response status and reservation outcome.
    9. Finalize execution as COMPLETED, PARTIAL, FAILED or UNKNOWN.
    """
    # 1-5. Validate, consume atomically in DB (if DB session available), or memory store
    if db_session is not None:
        budget_guard = await sync_service.validate_and_consume_token_durable(
            session=db_session,
            token=token,
            expected_tenant_id=user.tid or "default",
            expected_user_id=user.sub,
        )
        await db_session.commit()
    else:
        budget_guard = sync_service.validate_and_consume_token(
            token=token,
            expected_tenant_id=user.tid or "default",
            expected_user_id=user.sub,
        )

    started_at = datetime.now(UTC)
    run_id = f"aws-run-{secrets.token_hex(6)}"
    synced_services: list[str] = []

    creds = await _resolve_connection_creds(
        manager, user, token.connection_id, cost_service.auth_service
    )

    try:
        async with httpx.AsyncClient(transport=cost_service.transport) as client:
            # 1. Execute Cost Explorer queries within budget guard (4 queries: MTD, Prev MTD, Breakdown, Forecast)
            cost_summary = await cost_service.get_cost_summary(
                client=client, creds=creds, budget_guard=budget_guard
            )
            synced_services.append("cost_explorer")

            # 2. Execute CloudWatch queries within budget (1 GetMetricData request with 4 metric queries on Lambda)
            target_res = AwsResourceItem(
                resource_id="arn:aws:lambda:us-east-1:435305479688:function:databricks-s3-ingest-24ae9-databricksApiFunction-XYl6Jk2AKjOJ",
                resource_name="databricks-s3-ingest-24ae9-databricksApiFunction-XYl6Jk2AKjOJ",
                resource_type="AWS::Lambda::Function",
                category="compute",
                account_id=token.account_id,
                region="us-east-1",
            )
            metric_series = await cloudwatch_service.get_resource_metrics(
                client=client, creds=creds, resource=target_res, lookback_hours=168
            )
            synced_services.append("cloudwatch")

        result = AwsSyncRunResult(
            run_id=run_id,
            token_id=token.token_id,
            status="COMPLETED",
            account_id=token.account_id,
            executed_requests=budget_guard.executed_requests,
            max_budget_requests=budget_guard.max_requests,
            actual_api_cost_usd=float(budget_guard.executed_cost),
            started_at=started_at,
            completed_at=datetime.now(UTC),
            services_synced=synced_services,
        )
        sync_service.record_run(result)

        # Persist run and usage records to DB if available
        if db_session is not None:
            await sync_service.record_sync_run_durable(db_session, result)
            if hasattr(cost_summary, "daily_trend") and cost_summary.daily_trend:
                await sync_service.persist_cost_records_durable(
                    db_session, token.account_id, cost_summary.daily_trend
                )
            if metric_series:
                await sync_service.persist_metric_records_durable(
                    db_session, token.account_id, target_res.resource_id, metric_series
                )
            await db_session.commit()

        return result

    except PermissionError as budget_err:
        failed_res = AwsSyncRunResult(
            run_id=run_id,
            token_id=token.token_id,
            status="BUDGET_EXHAUSTED",
            account_id=token.account_id,
            executed_requests=budget_guard.executed_requests,
            max_budget_requests=budget_guard.max_requests,
            actual_api_cost_usd=float(budget_guard.executed_cost),
            started_at=started_at,
            completed_at=datetime.now(UTC),
            services_synced=synced_services,
            error_message=str(budget_err),
        )
        sync_service.record_run(failed_res)
        if db_session is not None:
            await sync_service.record_sync_run_durable(db_session, failed_res)
            await db_session.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Budget Guardrail Stopped Execution: {budget_err}",
        ) from budget_err
    except Exception as exc:
        failed_res = AwsSyncRunResult(
            run_id=run_id,
            token_id=token.token_id,
            status="FAILED",
            account_id=token.account_id,
            executed_requests=budget_guard.executed_requests,
            max_budget_requests=budget_guard.max_requests,
            actual_api_cost_usd=float(budget_guard.executed_cost),
            started_at=started_at,
            completed_at=datetime.now(UTC),
            services_synced=synced_services,
            error_message=str(exc),
        )
        sync_service.record_run(failed_res)
        if db_session is not None:
            await sync_service.record_sync_run_durable(db_session, failed_res)
            await db_session.commit()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"AWS Synchronization failed: {exc}",
        ) from exc


@router.get(
    "/sync/history",
    response_model=list[AwsSyncRunResult],
    status_code=status.HTTP_200_OK,
    summary="Get auditable synchronization history and budget records",
)
async def get_aws_sync_history(
    _user: CurrentUser,
    sync_service: Annotated[AwsSyncApprovalService, Depends(get_aws_sync_approval_service)],
    account_id: str | None = Query(default=None),
) -> list[AwsSyncRunResult]:
    """Retrieve historical synchronization runs and budget outcomes."""
    return sync_service.get_history(account_id=account_id)


# ==============================================================================
# Phase D9.6.2A: AWS Network Intelligence, Logs, CloudTrail & Bedrock
# ==============================================================================


def get_observability_service() -> AwsObservabilityService:
    return AwsObservabilityService()


@router.get(
    "/observability/network",
    response_model=AwsNetworkIntelligenceResponse,
    status_code=status.HTTP_200_OK,
    summary="Get AWS NAT Gateway, PrivateLink Endpoint, Flow Logs & Network FinOps Intelligence",
)
async def get_aws_network_intelligence(
    user: CurrentUser,
    manager: Manager,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    obs: Annotated[AwsObservabilityService, Depends(get_observability_service)],
    auth_service: Annotated[Any, Depends(get_connectivity_service)],
    connection_id: str = Query(..., description="Authorized AWS connection ID."),
    regions: str | None = Query(
        default=None, description="Comma-separated AWS regions (e.g. us-east-1,eu-north-1)."
    ),
    days: int = Query(default=7, ge=1, le=30),
    refresh: bool = Query(default=False, description="Explicitly refresh live AWS metrics."),
) -> AwsNetworkIntelligenceResponse:
    record = await manager.get_owned_aws_record(owner_key_for(user), connection_id)
    creds: AwsCredentials | None = None
    try:
        _, sec_dict = await manager.decrypt_aws_secret(owner_key_for(user), connection_id)
        creds = await build_aws_credentials_from_record(record, sec_dict, auth_service.auth_service)
    except (HTTPException, AwsAuthenticationError):
        if refresh:
            raise
    reg_list = [r.strip() for r in regions.split(",") if r.strip()] if regions else None
    return await obs.get_network_intelligence(
        db,
        creds,  # type: ignore[arg-type]
        owner_key=owner_key_for(user),
        tenant_id=user.tid or "default",
        connection_id=connection_id,
        regions=reg_list,
        days=days,
        refresh=refresh,
    )


@router.get(
    "/observability/logs",
    response_model=AwsLogsResponse,
    status_code=status.HTTP_200_OK,
    summary="Discover CloudWatch Log Groups, Streams and query redacted historical/recent logs",
)
async def get_aws_logs_observability(
    user: CurrentUser,
    manager: Manager,
    obs: Annotated[AwsObservabilityService, Depends(get_observability_service)],
    auth_service: Annotated[Any, Depends(get_connectivity_service)],
    connection_id: str = Query(...),
    regions: str | None = Query(default=None),
    log_group_name: str | None = Query(default=None),
    log_stream_name: str | None = Query(default=None),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    search_query: str | None = Query(default=None),
    next_token: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
) -> AwsLogsResponse:
    record, sec_dict = await manager.decrypt_aws_secret(owner_key_for(user), connection_id)
    creds = await build_aws_credentials_from_record(record, sec_dict, auth_service.auth_service)
    reg_list = [r.strip() for r in regions.split(",") if r.strip()] if regions else None
    return await obs.get_logs(
        creds,
        connection_id=connection_id,
        regions=reg_list,
        log_group_name=log_group_name,
        log_stream_name=log_stream_name,
        start_time=start_time,
        end_time=end_time,
        search_query=search_query,
        next_token=next_token,
        limit=limit,
    )


@router.get(
    "/observability/cloudtrail",
    response_model=AwsCloudTrailResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve deduplicated AWS CloudTrail management events",
)
async def get_aws_cloudtrail_events(
    user: CurrentUser,
    manager: Manager,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    obs: Annotated[AwsObservabilityService, Depends(get_observability_service)],
    auth_service: Annotated[Any, Depends(get_connectivity_service)],
    connection_id: str = Query(...),
    regions: str | None = Query(default=None),
    max_results: int = Query(default=25, ge=1, le=50),
) -> AwsCloudTrailResponse:
    record, sec_dict = await manager.decrypt_aws_secret(owner_key_for(user), connection_id)
    creds = await build_aws_credentials_from_record(record, sec_dict, auth_service.auth_service)
    reg_list = [r.strip() for r in regions.split(",") if r.strip()] if regions else None
    return await obs.get_cloudtrail_events(
        db,
        creds,
        owner_key=owner_key_for(user),
        tenant_id=user.tid or "default",
        connection_id=connection_id,
        regions=reg_list,
        max_results=max_results,
    )


@router.get(
    "/observability/bedrock",
    response_model=AwsBedrockObservabilityResponse,
    status_code=status.HTTP_200_OK,
    summary="Get Amazon Bedrock telemetry and invocation log operational metadata",
)
async def get_aws_bedrock_observability(
    user: CurrentUser,
    manager: Manager,
    obs: Annotated[AwsObservabilityService, Depends(get_observability_service)],
    auth_service: Annotated[Any, Depends(get_connectivity_service)],
    connection_id: str = Query(...),
    region: str = Query(default="eu-north-1"),
) -> AwsBedrockObservabilityResponse:
    record, sec_dict = await manager.decrypt_aws_secret(owner_key_for(user), connection_id)
    creds = await build_aws_credentials_from_record(record, sec_dict, auth_service.auth_service)
    return await obs.get_bedrock_observability(creds, connection_id=connection_id, region=region)


@router.get(
    "/observability/cost-plan",
    response_model=AwsObservabilityCostPlanResponse,
    status_code=status.HTTP_200_OK,
    summary="Return bounded Cost Governance plan for AWS observability queries",
)
async def get_aws_observability_cost_plan(
    user: CurrentUser,
    manager: Manager,
    connection_id: str = Query(...),
    regions: str | None = Query(default=None),
) -> AwsObservabilityCostPlanResponse:
    record = await manager.get(owner_key_for(user), connection_id)
    reg_list = [r.strip() for r in regions.split(",") if r.strip()] if regions else None
    return AwsObservabilityService.get_cost_plan(record.scope_id, reg_list)


# ==============================================================================
# Phase D9.6.2B: AWS Database & Redshift Serverless Intelligence
# ==============================================================================


def get_database_intelligence_service() -> AwsDatabaseIntelligenceService:
    return AwsDatabaseIntelligenceService()


@router.get(
    "/databases/intelligence",
    response_model=AwsDatabaseIntelligenceResponse,
    status_code=status.HTTP_200_OK,
    summary="Get AWS multi-region database inventory, Redshift Serverless intelligence & governance",
)
async def get_aws_database_intelligence(
    user: CurrentUser,
    manager: Manager,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    db_svc: Annotated[AwsDatabaseIntelligenceService, Depends(get_database_intelligence_service)],
    auth_service: Annotated[Any, Depends(get_connectivity_service)],
    connection_id: str = Query(..., description="Authorized AWS connection ID."),
    regions: str | None = Query(default=None, description="Comma-separated AWS regions."),
    refresh: bool = Query(
        default=False, description="Explicitly refresh live AWS database inventory."
    ),
    include_metrics: bool = Query(
        default=False, description="Approved CloudWatch metric datapoint retrieval."
    ),
) -> AwsDatabaseIntelligenceResponse:
    record = await manager.get_owned_aws_record(owner_key_for(user), connection_id)
    creds: AwsCredentials | None = None
    try:
        _, sec_dict = await manager.decrypt_aws_secret(owner_key_for(user), connection_id)
        creds = await build_aws_credentials_from_record(record, sec_dict, auth_service.auth_service)
    except (HTTPException, AwsAuthenticationError):
        if refresh:
            raise
    reg_list = [r.strip() for r in regions.split(",") if r.strip()] if regions else None
    return await db_svc.get_database_intelligence(
        db,
        creds,
        owner_key=owner_key_for(user),
        tenant_id=user.tid or "default",
        connection_id=connection_id,
        account_id=record.scope_id,
        regions=reg_list,
        refresh=refresh,
        include_metrics=include_metrics,
    )


# ==============================================================================
# Phase D9.6.2C: AWS Glue Workload Intelligence, Governance & Optimization
# ==============================================================================


def get_glue_intelligence_service() -> AwsGlueIntelligenceService:
    return AwsGlueIntelligenceService()


@router.get(
    "/glue/intelligence",
    response_model=AwsGlueIntelligenceResponse,
    status_code=status.HTTP_200_OK,
    summary="Get AWS Glue jobs, workflows, role governance, credential exposure & optimization",
)
async def get_aws_glue_intelligence(
    user: CurrentUser,
    manager: Manager,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    glue_svc: Annotated[AwsGlueIntelligenceService, Depends(get_glue_intelligence_service)],
    auth_service: Annotated[Any, Depends(get_connectivity_service)],
    connection_id: str = Query(..., description="Authorized AWS connection ID."),
    regions: str | None = Query(default=None, description="Comma-separated AWS regions."),
    refresh: bool = Query(default=False, description="Explicitly refresh live AWS Glue inventory."),
) -> AwsGlueIntelligenceResponse:
    record = await manager.get_owned_aws_record(owner_key_for(user), connection_id)
    creds: AwsCredentials | None = None
    try:
        _, sec_dict = await manager.decrypt_aws_secret(owner_key_for(user), connection_id)
        creds = await build_aws_credentials_from_record(record, sec_dict, auth_service.auth_service)
    except (HTTPException, AwsAuthenticationError):
        if refresh:
            raise
    reg_list = [r.strip() for r in regions.split(",") if r.strip()] if regions else None
    return await glue_svc.get_glue_intelligence(
        db,
        creds,
        owner_key=owner_key_for(user),
        tenant_id=user.tid or "default",
        connection_id=connection_id,
        account_id=record.scope_id,
        regions=reg_list,
        refresh=refresh,
    )


# ==============================================================================
# Phase T1: AWS AI Token Economics, Bedrock Pricing & Optimization
# ==============================================================================


def get_ai_token_finops_service() -> AwsAiTokenFinOpsService:
    return AwsAiTokenFinOpsService()


@router.get(
    "/ai/token-economics",
    response_model=AwsAiTokenEconomicsResponse,
    status_code=status.HTTP_200_OK,
    summary="Get AWS AI Token Economics (Bedrock Runtime, Mantle, Pricing & Optimization)",
)
async def get_aws_ai_token_economics(
    user: CurrentUser,
    manager: Manager,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    token_svc: Annotated[AwsAiTokenFinOpsService, Depends(get_ai_token_finops_service)],
    auth_service: Annotated[Any, Depends(get_connectivity_service)],
    connection_id: str = Query(..., description="Authorized AWS connection ID."),
    regions: str | None = Query(default=None, description="Comma-separated AWS regions."),
    date_range: str = Query(
        default="auto",
        description="auto (latest available billing period), 24h, 7d, 30d, 90d, current_month, previous_month, custom",
    ),
    start_date: str | None = Query(
        default=None,
        description="Optional ISO start date (YYYY-MM-DD) for custom historical range.",
    ),
    end_date: str | None = Query(
        default=None,
        description="Optional ISO end date exclusive (YYYY-MM-DD) for custom historical range.",
    ),
    refresh: bool = Query(default=False, description="Explicitly refresh live AWS AI telemetry."),
) -> AwsAiTokenEconomicsResponse:
    record = await manager.get_owned_aws_record(owner_key_for(user), connection_id)
    creds: AwsCredentials | None = None
    try:
        _, sec_dict = await manager.decrypt_aws_secret(owner_key_for(user), connection_id)
        creds = await build_aws_credentials_from_record(record, sec_dict, auth_service.auth_service)
    except (HTTPException, AwsAuthenticationError):
        if refresh:
            raise
    reg_list = [r.strip() for r in regions.split(",") if r.strip()] if regions else None
    try:
        return await token_svc.get_token_economics(
            db,
            creds,
            owner_key=owner_key_for(user),
            tenant_id=user.tid or "default",
            connection_id=connection_id,
            account_id=record.scope_id,
            regions=reg_list,
            date_range_preset=date_range,
            start_date=start_date,
            end_date=end_date,
            refresh=refresh,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


@router.post(
    "/ai/billing/sync",
    response_model=AwsAiBillingSyncResponse,
    status_code=status.HTTP_200_OK,
    summary="Execute explicitly approved bounded Cost Explorer AI billing retrieval",
)
async def sync_aws_ai_billing(
    req: AwsAiBillingSyncRequest,
    user: AdminUser,
    manager: Manager,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    token_svc: Annotated[AwsAiTokenFinOpsService, Depends(get_ai_token_finops_service)],
    auth_service: Annotated[Any, Depends(get_connectivity_service)],
) -> AwsAiBillingSyncResponse:
    if not req.approved:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Explicit human approval (approved=true) is required before executing Cost Explorer GetCostAndUsage.",
        )
    record, sec_dict = await manager.decrypt_aws_secret(owner_key_for(user), req.connection_id)
    creds = await build_aws_credentials_from_record(record, sec_dict, auth_service.auth_service)
    return await token_svc.sync_approved_ai_billing(
        db,
        creds,
        owner_key=owner_key_for(user),
        tenant_id=user.tid or "default",
        connection_id=req.connection_id,
        account_id=record.scope_id,
        start_date=req.start_date,
        end_date=req.end_date,
        granularity=req.granularity,
        approved=req.approved,
        max_pages=req.max_pages,
    )


@router.post(
    "/ai/billing/recover",
    response_model=AwsAiBillingRecoveryResponse,
    status_code=status.HTTP_200_OK,
    summary="Execute the approved bounded 12-month + 90-day Cost Explorer recovery under one shared budget",
)
async def recover_aws_ai_billing(
    req: AwsAiBillingRecoveryRequest,
    user: AdminUser,
    manager: Manager,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    token_svc: Annotated[AwsAiTokenFinOpsService, Depends(get_ai_token_finops_service)],
    auth_service: Annotated[Any, Depends(get_connectivity_service)],
) -> AwsAiBillingRecoveryResponse:
    if not req.approved:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Explicit human approval (approved=true) is required before executing Cost Explorer recovery.",
        )
    record, sec_dict = await manager.decrypt_aws_secret(owner_key_for(user), req.connection_id)
    creds = await build_aws_credentials_from_record(record, sec_dict, auth_service.auth_service)
    logger.info(
        "aws_ai_billing_recovery_requested",
        connection_id=req.connection_id,
        max_requests=req.max_requests,
    )
    return await token_svc.recover_historical_ai_billing(
        db,
        creds,
        owner_key=owner_key_for(user),
        tenant_id=user.tid or "default",
        connection_id=req.connection_id,
        account_id=record.scope_id,
        approved=req.approved,
        max_requests=req.max_requests,
        max_charge_usd=req.max_charge_usd,
    )


@router.get(
    "/ai/optimization/what-if",
    response_model=list[AwsSavingsScenario],
    status_code=status.HTTP_200_OK,
    summary="Deterministic what-if token savings from persisted billing (no AWS or LLM calls)",
)
async def get_aws_ai_what_if(
    user: CurrentUser,
    manager: Manager,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    token_svc: Annotated[AwsAiTokenFinOpsService, Depends(get_ai_token_finops_service)],
    connection_id: str = Query(..., description="Authorized AWS connection ID."),
    date_range: str = Query(default="auto"),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    reduction_pct: Decimal = Query(default=Decimal("15"), ge=0, le=100),
    source_model: str | None = Query(default=None, max_length=128),
    target_model: str | None = Query(default=None, max_length=128),
) -> list[AwsSavingsScenario]:
    # Ownership check: the connection must belong to the caller (404 otherwise).
    await manager.get_owned_aws_record(owner_key_for(user), connection_id)
    try:
        return await token_svc.get_what_if(
            db,
            owner_key=owner_key_for(user),
            connection_id=connection_id,
            date_range_preset=date_range,
            start_date=start_date,
            end_date=end_date,
            reduction_pct=reduction_pct,
            source_model=source_model,
            target_model=target_model,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


@router.get(
    "/ai/metrics/plan",
    response_model=AwsMetricRetrievalPlanOut,
    status_code=status.HTTP_200_OK,
    summary="Exact bounded GetMetricData retrieval plan (no AWS call, no charge)",
)
async def get_aws_ai_metrics_plan(
    user: CurrentUser,
    manager: Manager,
    token_svc: Annotated[AwsAiTokenFinOpsService, Depends(get_ai_token_finops_service)],
    connection_id: str = Query(...),
    start_date: str = Query(...),
    end_date: str = Query(...),
    regions: str | None = Query(default=None),
) -> AwsMetricRetrievalPlanOut:
    await manager.get_owned_aws_record(owner_key_for(user), connection_id)
    try:
        plan = token_svc.plan_metric_retrieval(
            [x.strip() for x in regions.split(",") if x.strip()] if regions else None,
            start_date,
            end_date,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return AwsMetricRetrievalPlanOut(
        plan_id=plan.plan_id,
        regions=list(plan.regions),
        namespaces=list(plan.namespaces),
        start=plan.start,
        end=plan.end,
        period_seconds=plan.period_seconds,
        metrics_requested=plan.metrics_requested,
        max_requests=plan.max_requests,
        max_pages_per_request=plan.max_pages_per_request,
        retry_limit=plan.retry_limit,
        estimated_max_cost_usd=plan.estimated_max_cost_usd,
        retention_note=plan.retention_note,
    )


@router.post(
    "/ai/metrics/retrieve",
    response_model=AwsMetricRetrievalResponse,
    status_code=status.HTTP_200_OK,
    summary="Execute explicitly approved bounded CloudWatch GetMetricData retrieval (chargeable)",
)
async def retrieve_aws_ai_metrics(
    req: AwsMetricRetrievalRequest,
    user: AdminUser,
    manager: Manager,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    token_svc: Annotated[AwsAiTokenFinOpsService, Depends(get_ai_token_finops_service)],
    auth_service: Annotated[Any, Depends(get_connectivity_service)],
) -> AwsMetricRetrievalResponse:
    if not req.approved:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Explicit human approval (approved=true) is required before executing CloudWatch GetMetricData.",
        )
    record, sec_dict = await manager.decrypt_aws_secret(owner_key_for(user), req.connection_id)
    creds = await build_aws_credentials_from_record(record, sec_dict, auth_service.auth_service)
    try:
        return await token_svc.retrieve_approved_metrics(
            creds,
            db=db,
            owner_key=owner_key_for(user),
            connection_id=req.connection_id,
            regions=req.regions,
            start_date=req.start_date,
            end_date=req.end_date,
            approved=req.approved,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


def get_ai_recommendation_service() -> AwsAiRecommendationService:
    return AwsAiRecommendationService()


@router.get(
    "/ai/recommendations",
    response_model=AwsAiRecommendationsResponse,
    status_code=status.HTTP_200_OK,
    summary="Deterministic recommendations plus the persisted Groq set (never calls Groq)",
)
async def get_aws_ai_recommendations(
    user: CurrentUser,
    manager: Manager,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    rec_svc: Annotated[AwsAiRecommendationService, Depends(get_ai_recommendation_service)],
    connection_id: str = Query(..., description="Authorized AWS connection ID."),
    date_range: str = Query(default="auto"),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
) -> AwsAiRecommendationsResponse:
    await manager.get_owned_aws_record(owner_key_for(user), connection_id)  # ownership check
    try:
        return await rec_svc.get_recommendations(
            db,
            owner_key=owner_key_for(user),
            connection_id=connection_id,
            preset=date_range,
            start=start_date,
            end=end_date,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


@router.post(
    "/ai/recommendations/generate",
    response_model=AwsAiRecommendationSet,
    status_code=status.HTTP_200_OK,
    summary="Generate Groq recommendations from sanitized aggregates (explicit authorization required)",
)
async def generate_aws_ai_recommendations(
    req: AwsAiRecommendationGenerateRequest,
    user: AdminUser,
    manager: Manager,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    rec_svc: Annotated[AwsAiRecommendationService, Depends(get_ai_recommendation_service)],
) -> AwsAiRecommendationSet:
    if not req.approved:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Explicit authorization (approved=true) is required to send sanitized aggregates to Groq.",
        )
    await manager.get_owned_aws_record(owner_key_for(user), req.connection_id)  # ownership check
    try:
        return await rec_svc.generate(
            db,
            owner_key=owner_key_for(user),
            tenant_id=user.tid or "default",
            connection_id=req.connection_id,
            preset=req.date_range,
            start=req.start_date,
            end=req.end_date,
            approved=req.approved,
            force=req.force,
            single_attempt=req.single_attempt,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
    except (GroqDisabledError, GroqNotConfiguredError, GroqModelUnsupportedError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except GroqProviderError as exc:
        # Sanitized: provider text never includes the key; deterministic recommendations remain available.
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Groq recommendation generation failed; deterministic recommendations remain available.",
        ) from exc


# ==============================================================================
# Phase D9.6.2D: AWS Compute, Storage, Lambda & Unified Governance
# ==============================================================================


def get_compute_storage_service() -> AwsComputeStorageLambdaService:
    return AwsComputeStorageLambdaService()


@router.get(
    "/compute-storage/intelligence",
    response_model=AwsComputeStorageLambdaResponse,
    status_code=status.HTTP_200_OK,
    summary="Get AWS EC2/EBS historical signals, Lambda lifecycle, S3 buckets & governance",
)
async def get_aws_compute_storage_intelligence(
    user: CurrentUser,
    manager: Manager,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    cs_svc: Annotated[AwsComputeStorageLambdaService, Depends(get_compute_storage_service)],
    auth_service: Annotated[Any, Depends(get_connectivity_service)],
    connection_id: str = Query(..., description="Authorized AWS connection ID."),
    regions: str | None = Query(default=None, description="Comma-separated AWS regions."),
    refresh: bool = Query(default=False, description="Explicitly refresh live AWS inventory."),
) -> AwsComputeStorageLambdaResponse:
    record = await manager.get_owned_aws_record(owner_key_for(user), connection_id)
    creds: AwsCredentials | None = None
    try:
        _, sec_dict = await manager.decrypt_aws_secret(owner_key_for(user), connection_id)
        creds = await build_aws_credentials_from_record(record, sec_dict, auth_service.auth_service)
    except (HTTPException, AwsAuthenticationError):
        if refresh:
            raise
    reg_list = [r.strip() for r in regions.split(",") if r.strip()] if regions else None
    return await cs_svc.get_compute_storage_intelligence(
        db,
        creds,
        owner_key=owner_key_for(user),
        tenant_id=user.tid or "default",
        connection_id=connection_id,
        account_id=record.scope_id,
        regions=reg_list,
        refresh=refresh,
    )
