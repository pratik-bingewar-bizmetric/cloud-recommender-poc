"""Live Azure connection API (user-supplied service principal, stateless demo scope).

Flow: the signed-in user posts a service principal (tenant, client, secret); the backend obtains
an Azure token directly from Microsoft Entra ID, discards the secret, and returns an opaque
connection id. Every later call uses that connection's token, never the server's identity or an
Azure CLI session. Connections are visible only to the user that created them (404 otherwise).
"""

import re
from datetime import UTC, datetime
from typing import Annotated

import httpx
import structlog
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.api.connection_deps import (
    get_azure_http_transport,
    get_connection_manager,
    get_session_store,
)
from cloud_recommender.core.auth import AuthenticatedUser, get_current_user, owner_key_for
from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.db.session import get_db_session
from cloud_recommender.schemas.azure_live import (
    AzureConnectionInfo,
    ConnectAzureRequest,
    ConnectResponse,
    DataDomain,
    MetricValuesResponse,
    OverviewResponse,
    ResourceListResponse,
    ValidateResponse,
)
from cloud_recommender.services.azure_live.credentials import (
    AzureCredentialError,
    acquire_service_principal_token,
)
from cloud_recommender.services.azure_live.data_service import COST_PERIODS, AzureLiveDataService
from cloud_recommender.services.azure_live.lifecycle import classify_subscription_state
from cloud_recommender.services.azure_live.session_store import (
    AzureSession,
    AzureSessionStore,
    SlidingWindowLimiter,
    connect_attempt_limiter,
)
from cloud_recommender.services.azure_live.validation import (
    is_guid,
    require_guid,
    require_resource_id,
)
from cloud_recommender.services.connections.connection_manager import ConnectionManager

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/azure/connections", tags=["Azure Live Connection"])

_RESOURCE_GROUP = re.compile(r"^[A-Za-z0-9._()\-]{1,90}$")
_METRIC_NAME = re.compile(r"^[A-Za-z0-9_./ ]{1,100}$")
_INTERVALS = {"PT1M", "PT5M", "PT15M", "PT30M", "PT1H", "PT6H", "PT12H", "P1D"}
_AGGREGATIONS = {"Average", "Minimum", "Maximum", "Total", "Count"}


def get_attempt_limiter(settings: Settings = Depends(get_settings)) -> SlidingWindowLimiter:
    connect_attempt_limiter.configure(settings.azure_live_connect_attempts_per_minute)
    return connect_attempt_limiter


def connection_info(session: AzureSession) -> AzureConnectionInfo:
    return AzureConnectionInfo(
        connection_id=session.connection_id,
        tenant_id=session.tenant_id,
        client_id=session.client_id,
        connected_at=datetime.fromtimestamp(session.created_at, UTC),
        expires_at=datetime.fromtimestamp(session.expires_at, UTC),
    )


async def _owned_service(
    connection_id: str,
    user: AuthenticatedUser,
    settings: Settings,
    store: AzureSessionStore,
    transport: httpx.AsyncBaseTransport | None,
    manager: ConnectionManager,
) -> AzureLiveDataService:
    """Resolve the caller's connection: an active session, or a saved (persistent) connection
    whose stored credential is used to mint a fresh Azure token. 404 for anything not theirs."""
    owner = owner_key_for(user)
    try:
        session = store.get(connection_id, owner)
    except HTTPException as exc:
        if exc.status_code != 404 or not is_guid(connection_id):
            raise
        session = await manager.activate_session(owner, connection_id)
    return AzureLiveDataService(session, settings, transport)


def _group(value: str | None) -> str | None:
    if value is None:
        return None
    if not _RESOURCE_GROUP.match(value):
        raise HTTPException(
            status_code=422,
            detail={"error_code": "INVALID_IDENTIFIER", "message": "Invalid resource group name."},
        )
    return value


@router.get(
    "",
    response_model=list[AzureConnectionInfo],
    summary="List active live Azure connections for the authenticated caller",
)
async def list_azure_connections(
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    store: Annotated[AzureSessionStore, Depends(get_session_store)],
) -> list[AzureConnectionInfo]:
    owner = owner_key_for(user)
    sessions = store.list_for_owner(owner)
    return [connection_info(s) for s in sessions]


@router.get(
    "/{connection_id}",
    response_model=AzureConnectionInfo,
    summary="Get details of an active live Azure connection",
)
async def get_azure_connection(
    connection_id: str,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    store: Annotated[AzureSessionStore, Depends(get_session_store)],
) -> AzureConnectionInfo:
    owner = owner_key_for(user)
    session = store.get(connection_id, owner)
    return connection_info(session)


@router.post(
    "",
    response_model=ConnectResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Connect an Azure service principal and discover accessible subscriptions",
)
async def connect_azure(
    payload: ConnectAzureRequest,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[AzureSessionStore, Depends(get_session_store)],
    limiter: Annotated[SlidingWindowLimiter, Depends(get_attempt_limiter)],
    transport: Annotated[httpx.AsyncBaseTransport | None, Depends(get_azure_http_transport)],
) -> ConnectResponse:
    """Validate the supplied credentials directly with Microsoft Entra ID.

    The secret is used once and discarded; only a short-lived token is kept in memory.
    """
    owner = owner_key_for(user)
    limiter.check(owner)
    tenant_id = require_guid(payload.tenant_id, "tenant_id")
    client_id = require_guid(payload.client_id, "client_id")
    requested_subscription = (
        require_guid(payload.subscription_id, "subscription_id")
        if payload.subscription_id
        else None
    )

    try:
        token = await acquire_service_principal_token(
            authority_url=settings.azure_authority_url,
            tenant_id=tenant_id,
            client_id=client_id,
            client_secret=payload.client_secret.get_secret_value(),
            timeout=float(settings.azure_live_request_timeout_seconds),
            transport=transport,
        )
    except AzureCredentialError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY
            if exc.upstream
            else status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "ENTRA_UNAVAILABLE" if exc.upstream else "INVALID_AZURE_CREDENTIALS",
                "category": exc.category,
                "message": exc.message,
                "aadsts": exc.aadsts,
            },
        ) from None

    session = store.create(owner, tenant_id, client_id, token)
    service = AzureLiveDataService(session, settings, transport)
    subscriptions = await service.list_subscriptions()
    requested = (
        await service.verify_subscription(requested_subscription)
        if requested_subscription
        else None
    )
    logger.info(
        "azure_connection_established",
        connection_id=session.connection_id,
        tenant_id=tenant_id,
        client_id=client_id,
        subscriptions_state=subscriptions.state.value,
    )
    return ConnectResponse(
        connection=connection_info(session),
        subscriptions=subscriptions,
        requested_subscription=requested,
    )


@router.post(
    "/{connection_id}/validate",
    response_model=ValidateResponse,
    summary="Re-validate an active connection against Azure",
)
async def validate_azure_connection(
    connection_id: str,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[AzureSessionStore, Depends(get_session_store)],
    manager: Annotated[ConnectionManager, Depends(get_connection_manager)],
    limiter: Annotated[SlidingWindowLimiter, Depends(get_attempt_limiter)],
    transport: Annotated[httpx.AsyncBaseTransport | None, Depends(get_azure_http_transport)],
) -> ValidateResponse:
    service = await _owned_service(connection_id, user, settings, store, transport, manager)
    limiter.check(owner_key_for(user))
    subscriptions = await service.list_subscriptions()
    valid = subscriptions.state.value in ("accessible", "empty")
    return ValidateResponse(
        valid=valid, connection=connection_info(service.session), subscriptions=subscriptions
    )


@router.delete(
    "/{connection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Disconnect: forget the connection token",
)
async def disconnect_azure(
    connection_id: str,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    store: Annotated[AzureSessionStore, Depends(get_session_store)],
) -> Response:
    store.delete(connection_id, owner_key_for(user))
    logger.info("azure_connection_closed", connection_id=connection_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{connection_id}/subscriptions", response_model=DataDomain)
async def list_subscriptions(
    connection_id: str,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[AzureSessionStore, Depends(get_session_store)],
    manager: Annotated[ConnectionManager, Depends(get_connection_manager)],
    transport: Annotated[httpx.AsyncBaseTransport | None, Depends(get_azure_http_transport)],
) -> DataDomain:
    service = await _owned_service(connection_id, user, settings, store, transport, manager)
    return await service.list_subscriptions()


@router.get(
    "/{connection_id}/subscriptions/{subscription_id}/resource-groups", response_model=DataDomain
)
async def list_resource_groups(
    connection_id: str,
    subscription_id: str,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[AzureSessionStore, Depends(get_session_store)],
    manager: Annotated[ConnectionManager, Depends(get_connection_manager)],
    transport: Annotated[httpx.AsyncBaseTransport | None, Depends(get_azure_http_transport)],
) -> DataDomain:
    sub = require_guid(subscription_id, "subscription_id")
    service = await _owned_service(connection_id, user, settings, store, transport, manager)
    return await service.list_resource_groups(sub)


@router.get(
    "/{connection_id}/subscriptions/{subscription_id}/resources",
    response_model=ResourceListResponse,
)
async def list_resources(
    connection_id: str,
    subscription_id: str,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[AzureSessionStore, Depends(get_session_store)],
    manager: Annotated[ConnectionManager, Depends(get_connection_manager)],
    transport: Annotated[httpx.AsyncBaseTransport | None, Depends(get_azure_http_transport)],
    resource_group: Annotated[str | None, Query()] = None,
) -> ResourceListResponse:
    sub = require_guid(subscription_id, "subscription_id")
    service = await _owned_service(connection_id, user, settings, store, transport, manager)
    domain, breakdown = await service.list_resources(sub, _group(resource_group))
    return ResourceListResponse(resources=domain, type_breakdown=breakdown)


@router.get("/{connection_id}/subscriptions/{subscription_id}/resource", response_model=DataDomain)
async def get_resource_detail(
    connection_id: str,
    subscription_id: str,
    resource_id: Annotated[str, Query()],
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[AzureSessionStore, Depends(get_session_store)],
    manager: Annotated[ConnectionManager, Depends(get_connection_manager)],
    transport: Annotated[httpx.AsyncBaseTransport | None, Depends(get_azure_http_transport)],
) -> DataDomain:
    sub = require_guid(subscription_id, "subscription_id")
    rid = require_resource_id(resource_id, sub)
    service = await _owned_service(connection_id, user, settings, store, transport, manager)
    return await service.get_resource(sub, rid)


@router.get(
    "/{connection_id}/subscriptions/{subscription_id}/metrics/definitions",
    response_model=DataDomain,
)
async def get_metric_definitions(
    connection_id: str,
    subscription_id: str,
    resource_id: Annotated[str, Query()],
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[AzureSessionStore, Depends(get_session_store)],
    manager: Annotated[ConnectionManager, Depends(get_connection_manager)],
    transport: Annotated[httpx.AsyncBaseTransport | None, Depends(get_azure_http_transport)],
) -> DataDomain:
    sub = require_guid(subscription_id, "subscription_id")
    rid = require_resource_id(resource_id, sub)
    service = await _owned_service(connection_id, user, settings, store, transport, manager)
    return await service.metric_definitions(sub, rid)


@router.get(
    "/{connection_id}/subscriptions/{subscription_id}/metrics", response_model=MetricValuesResponse
)
async def get_metric_values(
    connection_id: str,
    subscription_id: str,
    resource_id: Annotated[str, Query()],
    metric_names: Annotated[str, Query(description="Comma separated metric names (max 20).")],
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[AzureSessionStore, Depends(get_session_store)],
    manager: Annotated[ConnectionManager, Depends(get_connection_manager)],
    transport: Annotated[httpx.AsyncBaseTransport | None, Depends(get_azure_http_transport)],
    hours: Annotated[int, Query(ge=1, le=168)] = 24,
    interval: Annotated[str, Query()] = "PT1H",
    aggregation: Annotated[str, Query()] = "Average",
) -> MetricValuesResponse:
    sub = require_guid(subscription_id, "subscription_id")
    rid = require_resource_id(resource_id, sub)
    names = [n.strip() for n in metric_names.split(",") if n.strip()]
    if not names or len(names) > 20 or any(not _METRIC_NAME.match(n) for n in names):
        raise HTTPException(
            status_code=422,
            detail={
                "error_code": "INVALID_METRIC_NAMES",
                "message": "Provide 1-20 valid metric names.",
            },
        )
    if interval not in _INTERVALS or aggregation not in _AGGREGATIONS:
        raise HTTPException(
            status_code=422,
            detail={
                "error_code": "INVALID_METRIC_QUERY",
                "message": "Unsupported interval or aggregation.",
            },
        )
    service = await _owned_service(connection_id, user, settings, store, transport, manager)
    domain = await service.metric_values(sub, rid, names, hours, interval, aggregation)
    return MetricValuesResponse(metrics=domain)


@router.get("/{connection_id}/subscriptions/{subscription_id}/cost", response_model=DataDomain)
async def get_cost(
    connection_id: str,
    subscription_id: str,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[AzureSessionStore, Depends(get_session_store)],
    manager: Annotated[ConnectionManager, Depends(get_connection_manager)],
    transport: Annotated[httpx.AsyncBaseTransport | None, Depends(get_azure_http_transport)],
    period: Annotated[str, Query()] = "month_to_date",
) -> DataDomain:
    sub = require_guid(subscription_id, "subscription_id")
    if period not in COST_PERIODS:
        raise HTTPException(
            status_code=422,
            detail={
                "error_code": "INVALID_PERIOD",
                "message": f"period must be one of {sorted(COST_PERIODS)}.",
            },
        )
    service = await _owned_service(connection_id, user, settings, store, transport, manager)
    subs_domain = await service.list_subscriptions()
    matched_sub = next(
        (
            s
            for s in (subs_domain.items or [])
            if str(s.get("subscription_id", "")).lower() == sub.lower()
        ),
        None,
    )
    if matched_sub is not None:
        lifecycle = classify_subscription_state(matched_sub.get("state"))
        if not lifecycle.supports_financial_sync:
            raise HTTPException(
                status_code=409,
                detail={
                    "error_code": "SUBSCRIPTION_DISABLED",
                    "message": lifecycle.reason,
                    "historical_evidence_available": lifecycle.historical_evidence_available,
                },
            )
    return await service.cost(sub, period)


@router.post("/{connection_id}/subscriptions/{subscription_id}/billing/import-csv")
async def import_azure_billing_csv(
    connection_id: str,
    subscription_id: str,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    csv_content: str = Body(..., media_type="text/plain"),
    filename: Annotated[str, Query()] = "cost-analysis.csv",
) -> dict[str, object]:
    """Idempotently import provider-generated Azure billing CSV into PostgreSQL for an owned subscription."""
    from cloud_recommender.services.billing.azure_historical_service import import_csv_to_db

    sub = require_guid(subscription_id, "subscription_id")
    return await import_csv_to_db(
        db,
        csv_text=csv_content,
        owner_key=owner_key_for(user),
        connection_id=connection_id,
        subscription_id=sub,
        source_filename=filename,
    )


@router.get("/{connection_id}/subscriptions/{subscription_id}/billing/historical")
async def get_azure_historical_billing(
    connection_id: str,
    subscription_id: str,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    date_preset: Annotated[str, Query()] = "last_6_completed",
    start_month: Annotated[str | None, Query()] = None,
    end_month: Annotated[str | None, Query()] = None,
    arbitrary_daily_requested: Annotated[bool, Query()] = False,
) -> dict[str, object]:
    """Return persisted Azure historical billing KPIs, monthly series, anomalies, and sync status."""
    from cloud_recommender.services.billing.azure_historical_service import (
        DatePresetLiteral,
        get_azure_historical_summary,
    )

    sub = require_guid(subscription_id, "subscription_id")
    valid_presets = {
        "last_3_completed",
        "last_6_completed",
        "current_month",
        "previous_month",
        "ytd",
        "all",
        "custom",
    }
    preset: DatePresetLiteral = (
        date_preset if date_preset in valid_presets else "last_3_completed"  # type: ignore[assignment]
    )
    res = await get_azure_historical_summary(
        db,
        owner_key=owner_key_for(user),
        connection_id=connection_id,
        subscription_id=sub,
        date_preset=preset,
        start_month=start_month,
        end_month=end_month,
        arbitrary_daily_requested=arbitrary_daily_requested,
    )
    return res.model_dump(mode="json")


class AzureBillingSyncRequest(BaseModel):
    from_date: str = "2026-01-01"
    to_date: str = "2026-11-30"
    granularity: str = "Monthly"


@router.post("/{connection_id}/subscriptions/{subscription_id}/billing/sync")
async def sync_azure_billing_live(
    connection_id: str,
    subscription_id: str,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[AzureSessionStore, Depends(get_session_store)],
    manager: Annotated[ConnectionManager, Depends(get_connection_manager)],
    transport: Annotated[httpx.AsyncBaseTransport | None, Depends(get_azure_http_transport)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    payload: AzureBillingSyncRequest = Body(default_factory=AzureBillingSyncRequest),
) -> dict[str, object]:
    """Sync Azure Cost Management Query API (2026-06-01) without overwriting historical snapshots on failure."""
    from cloud_recommender.services.billing.azure_historical_service import (
        record_live_sync_failure,
        upsert_live_cost_records_to_db,
    )

    sub = require_guid(subscription_id, "subscription_id")
    owner = owner_key_for(user)
    try:
        service = await _owned_service(connection_id, user, settings, store, transport, manager)
    except HTTPException as exc:
        msg = (
            exc.detail.get("message") if isinstance(exc.detail, dict) else str(exc.detail)
        ) or "Azure connection credentials are not active."
        await record_live_sync_failure(
            db,
            owner_key=owner,
            connection_id=connection_id,
            subscription_id=sub,
            status_str="auth_unavailable",
            http_status=exc.status_code,
            error_message=msg,
        )
        return {
            "synced": False,
            "api_version": "2026-06-01",
            "status": "auth_unavailable",
            "http_status": exc.status_code,
            "error_message": msg,
            "historical_snapshot_preserved": True,
        }

    domain = await service.cost_query(
        sub,
        from_date=payload.from_date,
        to_date=payload.to_date,
        granularity=payload.granularity,
    )
    if domain.state.value not in ("accessible", "empty"):
        await record_live_sync_failure(
            db,
            owner_key=owner,
            connection_id=connection_id,
            subscription_id=sub,
            status_str=domain.state.value,
            http_status=domain.http_status,
            error_message=domain.message or "Azure Cost Management API failed.",
            retry_after_seconds=domain.retry_after_seconds,
        )
        return {
            "synced": False,
            "api_version": "2026-06-01",
            "status": domain.state.value,
            "http_status": domain.http_status,
            "error_message": domain.message,
            "retry_after_seconds": domain.retry_after_seconds,
            "historical_snapshot_preserved": True,
        }

    # Aggregate rows by YYYY-MM
    by_month: dict[str, dict[str, object]] = {}
    for item in domain.items or []:
        raw_date = str(item.get("BillingMonth") or item.get("UsageDate") or payload.from_date)
        ym = (
            f"{raw_date[:4]}-{raw_date[4:6]}"
            if len(raw_date) >= 6 and raw_date[:6].isdigit()
            else raw_date[:7]
        )
        cost_val = float(item.get("cost") or item.get("PreTaxCost") or item.get("Cost") or 0.0)
        curr = str(item.get("currency") or item.get("Currency") or "USD")
        entry = by_month.setdefault(ym, {"billing_month": ym, "actual_cost": 0.0, "currency": curr})
        entry["actual_cost"] = float(entry["actual_cost"]) + cost_val  # type: ignore[arg-type]

    upserted = await upsert_live_cost_records_to_db(
        db,
        owner_key=owner,
        connection_id=connection_id,
        subscription_id=sub,
        monthly_totals=list(by_month.values()),
    )
    return {
        "synced": True,
        "api_version": "2026-06-01",
        "status": "synced",
        "http_status": 200,
        "upserted_months": upserted,
        "historical_snapshot_preserved": True,
    }


class AzureAiAnalyzeRequest(BaseModel):
    date_preset: str = "last_3_completed"
    start_month: str | None = None
    end_month: str | None = None
    approved: bool = False
    force: bool = False


@router.post("/{connection_id}/subscriptions/{subscription_id}/billing/analyze-ai")
async def analyze_azure_billing_with_ai(
    connection_id: str,
    subscription_id: str,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    payload: AzureAiAnalyzeRequest = Body(default_factory=AzureAiAnalyzeRequest),
) -> dict[str, object]:
    """Explicit Groq AI cost intelligence analysis for the selected Azure subscription and date range."""
    from cloud_recommender.services.billing.azure_historical_service import (
        DatePresetLiteral,
        analyze_azure_spending_with_ai,
    )

    sub = require_guid(subscription_id, "subscription_id")
    valid_presets = {
        "last_3_completed",
        "last_6_completed",
        "current_month",
        "previous_month",
        "ytd",
        "all",
        "custom",
    }
    preset: DatePresetLiteral = (
        payload.date_preset if payload.date_preset in valid_presets else "last_3_completed"  # type: ignore[assignment]
    )
    res = await analyze_azure_spending_with_ai(
        db,
        owner_key=owner_key_for(user),
        connection_id=connection_id,
        subscription_id=sub,
        date_preset=preset,
        start_month=payload.start_month,
        end_month=payload.end_month,
        approved=payload.approved,
        force=payload.force,
        settings=settings,
    )
    return res.model_dump(mode="json")


@router.get("/{connection_id}/subscriptions/{subscription_id}/tokens/summary")
async def get_azure_token_economics_summary(
    connection_id: str,
    subscription_id: str,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    date_preset: Annotated[str, Query()] = "last_6_completed",
    start_date: Annotated[str | None, Query()] = None,
    end_date: Annotated[str | None, Query()] = None,
) -> dict[str, object]:
    """Return persisted Azure Token Economics summary (observed vs billed tokens strictly separated)."""
    from cloud_recommender.services.billing.azure_token_service import (
        TokenDatePreset,
        get_azure_token_summary,
    )

    sub = require_guid(subscription_id, "subscription_id")
    valid = {"7d", "30d", "last_3_completed", "last_6_completed", "all", "custom"}
    preset: TokenDatePreset = (
        date_preset if date_preset in valid else "last_3_completed"  # type: ignore[assignment]
    )
    res = await get_azure_token_summary(
        db,
        owner_key=owner_key_for(user),
        connection_id=connection_id,
        subscription_id=sub,
        date_preset=preset,
        start_date=start_date,
        end_date=end_date,
    )
    return res.model_dump(mode="json")


@router.post("/{connection_id}/subscriptions/{subscription_id}/tokens/import-csv")
async def import_azure_token_cost_details_csv(
    connection_id: str,
    subscription_id: str,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    csv_content: str = Body(..., media_type="text/plain"),
    filename: Annotated[str, Query()] = "azure-cost-details.csv",
) -> dict[str, object]:
    """Idempotently import Azure Cost Details CSV and normalize verified AI token meters."""
    from cloud_recommender.services.billing.azure_token_service import (
        import_cost_details_csv_for_tokens,
    )

    sub = require_guid(subscription_id, "subscription_id")
    return await import_cost_details_csv_for_tokens(
        db,
        csv_text=csv_content,
        owner_key=owner_key_for(user),
        connection_id=connection_id,
        subscription_id=sub,
        source_filename=filename,
    )


@router.post("/{connection_id}/subscriptions/{subscription_id}/billing/import-provider-export")
async def import_azure_provider_export(
    connection_id: str,
    subscription_id: str,
    request: Request,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    filename: Annotated[str, Query()] = "CostManagement_Microsoft Azure India_2026-12-07-1430.xlsx",
) -> dict[str, object]:
    """Idempotently import Azure Cost Management Summary+Data XLSX or CSV export."""
    from cloud_recommender.services.billing.azure_provider_export_importer import (
        import_azure_cost_management_export,
    )

    sub = require_guid(subscription_id, "subscription_id")
    raw_bytes = await request.body()
    return await import_azure_cost_management_export(
        db,
        raw_bytes=raw_bytes,
        owner_key=owner_key_for(user),
        connection_id=connection_id,
        subscription_id=sub,
        source_filename=filename,
    )


class AzureTokenAiRequest(BaseModel):
    date_preset: str = "last_3_completed"
    start_date: str | None = None
    end_date: str | None = None
    approved: bool = False


@router.post("/{connection_id}/subscriptions/{subscription_id}/tokens/analyze-ai")
async def analyze_azure_token_economics_with_ai(
    connection_id: str,
    subscription_id: str,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    payload: AzureTokenAiRequest = Body(default_factory=AzureTokenAiRequest),
) -> dict[str, object]:
    """Explicit Groq AI analysis over verified Azure Token Economics evidence."""
    from cloud_recommender.services.billing.azure_token_service import (
        TokenDatePreset,
        analyze_azure_tokens_with_ai,
    )

    sub = require_guid(subscription_id, "subscription_id")
    valid = {"7d", "30d", "last_3_completed", "last_6_completed", "all", "custom"}
    preset: TokenDatePreset = (
        payload.date_preset if payload.date_preset in valid else "last_3_completed"  # type: ignore[assignment]
    )
    res = await analyze_azure_tokens_with_ai(
        db,
        owner_key=owner_key_for(user),
        connection_id=connection_id,
        subscription_id=sub,
        date_preset=preset,
        start_date=payload.start_date,
        end_date=payload.end_date,
        approved=payload.approved,
        settings=settings,
    )
    return res.model_dump(mode="json")


@router.get(
    "/{connection_id}/subscriptions/{subscription_id}/overview", response_model=OverviewResponse
)
async def get_overview(
    connection_id: str,
    subscription_id: str,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[AzureSessionStore, Depends(get_session_store)],
    manager: Annotated[ConnectionManager, Depends(get_connection_manager)],
    transport: Annotated[httpx.AsyncBaseTransport | None, Depends(get_azure_http_transport)],
) -> OverviewResponse:
    """All dashboard domains for one subscription; each carries its own access state."""
    sub = require_guid(subscription_id, "subscription_id")
    service = await _owned_service(connection_id, user, settings, store, transport, manager)
    return await service.overview(connection_info, sub)
