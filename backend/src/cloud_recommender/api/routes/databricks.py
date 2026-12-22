"""FastAPI routes for multi-workspace Databricks connectivity, testing, and discovery."""

from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status

from cloud_recommender.core.auth import AuthenticatedUser, get_current_user, owner_key_for
from cloud_recommender.schemas.databricks import (
    DatabricksCategoryPageResponse,
    DatabricksConnectionHealthResponse,
    DatabricksConnectionResponse,
    DatabricksConnectionTestRequest,
    DatabricksConnectionTestResponse,
    DatabricksConnectionUpsertRequest,
    DatabricksCredentialUpdateRequest,
    DatabricksWorkspaceDiscoveryResponse,
    LiveQueryHistoryResponse,
    SystemTablesMetadataResponse,
    UnityCatalogMetadataResponse,
)
from cloud_recommender.schemas.databricks_compute_cost import (
    ComputePerformanceResponse,
    CostAnalysisResponse,
)
from cloud_recommender.schemas.databricks_jobs import (
    JobIntelligenceResponse,
    JobInventoryItem,
    JobRunSummary,
)
from cloud_recommender.schemas.databricks_optimization import (
    EnrichOptimizationRequest,
    GenerateOptimizationRequest,
    OptimizationAnalysisResponse,
    OptimizationRoadmapResponse,
    OptimizeJobRequest,
)
from cloud_recommender.schemas.databricks_source import (
    JobSourceDrilldownResponse,
    SourceFinding,
    SourceIntelligenceResponse,
)
from cloud_recommender.services.connections.authorization import (
    ConnectionPermission,
    filter_authorized_connection_ids,
    resolve_authorized_connection,
)
from cloud_recommender.services.databricks.groq_provider import (
    GroqDisabledError,
    GroqModelUnsupportedError,
    GroqNotConfiguredError,
    GroqProviderError,
)
from cloud_recommender.services.databricks.refresher import get_refresher
from cloud_recommender.services.databricks.workspace_service import (
    DatabricksWorkspaceService,
)

logger = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/databricks", tags=["Databricks Multi-Workspace Connectivity & Discovery"]
)


def get_workspace_service() -> DatabricksWorkspaceService:
    """Dependency injecting DatabricksWorkspaceService."""
    return DatabricksWorkspaceService()


def _split_owner(user: AuthenticatedUser) -> tuple[str, str, str]:
    key = owner_key_for(user)
    if ":" in key:
        tid, oid = key.split(":", 1)
    else:
        tid, oid = (user.tid or "default"), (user.oid or user.sub)
    return tid, oid, key


@router.get(
    "/connections",
    response_model=list[DatabricksConnectionResponse],
    summary="List Registered Databricks Workspace Connections",
    description="Returns all configured Azure and AWS Databricks workspace connections with health and connection state.",
)
async def list_databricks_connections(
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    current_user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> list[DatabricksConnectionResponse]:
    """List all registered Databricks workspaces."""
    owner_tid, owner_oid, _ = _split_owner(current_user)
    await service.sync_from_db(owner_tid, owner_oid)
    # H.2 D2: the workspace registry is process-wide; list only connections this caller is
    # authorized for (deployment connections bound to its organization, its tenant's records).
    conns = service.list_connections()
    allowed = await filter_authorized_connection_ids(
        current_user, [c.connection_id for c in conns]
    )
    return [c for c in conns if c.connection_id in allowed]


@router.post(
    "/connections/test",
    response_model=DatabricksConnectionTestResponse,
    summary="Test Databricks Connection Payload (CLI OAuth or PAT)",
    description="Validates CLI OAuth or Personal Access Token credentials without persisting secrets or starting billable compute.",
)
async def test_databricks_connection_payload(
    request: DatabricksConnectionTestRequest,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    current_user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> DatabricksConnectionTestResponse:
    """Test a Databricks workspace connection payload using CLI OAuth or PAT."""
    _, _, key = _split_owner(current_user)
    return await service.test_connection_payload(request, key)


@router.post(
    "/connections",
    response_model=DatabricksConnectionResponse,
    summary="Save Databricks Workspace Connection",
    description="Creates or updates a Databricks workspace connection with encrypted PAT storage or CLI OAuth configuration.",
)
async def save_databricks_connection(
    request: DatabricksConnectionUpsertRequest,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    current_user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> DatabricksConnectionResponse:
    """Save or update a Databricks workspace connection."""
    owner_tid, owner_oid, key = _split_owner(current_user)
    # H.2 D2: saving onto an existing registry entry (by connection or workspace id) changes that
    # connection, so it must be one the caller may manage; new ids are created for the caller.
    existing = (
        service._resolve_raw_connection(request.connection_id) if request.connection_id else None
    ) or service._resolve_raw_connection(request.workspace_id)
    if existing:
        await resolve_authorized_connection(
            current_user, existing["connection_id"], ConnectionPermission.MANAGE
        )
    try:
        return await service.save_connection_payload(request, owner_tid, owner_oid, key)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.put(
    "/connections/{connection_id}/credentials",
    response_model=DatabricksConnectionResponse,
    summary="Update Databricks Connection Credentials or Auth Method",
    description="Replaces the stored PAT or switches between CLI OAuth and PAT while preserving connection ID and historical data.",
)
async def update_databricks_credentials(
    connection_id: str,
    request: DatabricksCredentialUpdateRequest,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    current_user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> DatabricksConnectionResponse:
    """Replace PAT or switch auth method on an existing Databricks connection."""
    owner_tid, owner_oid, key = _split_owner(current_user)
    try:
        return await service.update_connection_credentials(
            connection_id, request, owner_tid, owner_oid, key
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get(
    "/connections/{connection_id}",
    response_model=DatabricksConnectionResponse,
    summary="Get Databricks Workspace Connection Details",
    description="Fetch configuration and connection status for a specific workspace connection.",
)
async def get_databricks_connection(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    current_user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> DatabricksConnectionResponse:
    """Retrieve connection metadata by connection_id."""
    owner_tid, owner_oid, _ = _split_owner(current_user)
    await service.sync_from_db(owner_tid, owner_oid)
    conn = service.get_connection(connection_id)
    if not conn:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Databricks connection '{connection_id}' was not found.",
        )
    return conn


@router.post(
    "/connections/{connection_id}/test",
    response_model=DatabricksConnectionTestResponse,
    summary="Test Databricks Workspace Connection",
    description="Validates live credentials and caller identity against the Databricks workspace.",
)
async def test_databricks_connection(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    current_user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> DatabricksConnectionTestResponse:
    """Validate live connectivity and authentication without exposing credentials."""
    owner_tid, owner_oid, _ = _split_owner(current_user)
    await service.sync_from_db(owner_tid, owner_oid)
    return await service.test_connection(connection_id)


@router.get(
    "/connections/{connection_id}/discovery",
    response_model=DatabricksWorkspaceDiscoveryResponse,
    summary="Get Workspace Discovered Resources",
    description="Returns discovered compute, warehouses, workflows, pipelines, Unity Catalog, and apps for the workspace.",
)
async def get_workspace_discovery(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    current_user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> DatabricksWorkspaceDiscoveryResponse:
    """Retrieve cached discovery snapshot for the workspace."""
    owner_tid, owner_oid, _ = _split_owner(current_user)
    await service.sync_from_db(owner_tid, owner_oid)
    return await service.get_or_discover_workspace(connection_id, force_refresh=False)


@router.post(
    "/connections/{connection_id}/discovery/refresh",
    response_model=DatabricksWorkspaceDiscoveryResponse,
    summary="Refresh Live Workspace Discovery",
    description="Queries live Databricks APIs across all categories and updates discovered inventory with upsert semantics.",
)
async def refresh_workspace_discovery(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    current_user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> DatabricksWorkspaceDiscoveryResponse:
    """Execute live authenticated discovery across all categories."""
    owner_tid, owner_oid, _ = _split_owner(current_user)
    await service.sync_from_db(owner_tid, owner_oid)
    return await service.get_or_discover_workspace(connection_id, force_refresh=True)


@router.get(
    "/connections/{connection_id}/health",
    response_model=DatabricksConnectionHealthResponse,
    summary="Get Connection Health & Permission Status",
    description="Returns a consolidated health, permission limitation, and capability report for the workspace.",
)
async def get_workspace_health(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    current_user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> DatabricksConnectionHealthResponse:
    """Fetch health and permission status breakdown."""
    owner_tid, owner_oid, _ = _split_owner(current_user)
    await service.sync_from_db(owner_tid, owner_oid)
    get_refresher().touch(connection_id)
    return await service.get_health(connection_id)


@router.get(
    "/connections/{connection_id}/categories/{category}",
    response_model=DatabricksCategoryPageResponse,
    summary="Get Paginated Resources for a Workspace Category",
    description="Returns paginated resources, retrieval timestamp, and explicit M2 state for a single discovery category.",
)
async def get_workspace_category_resources(
    connection_id: str,
    category: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    force_refresh: Annotated[bool, Query()] = False,
    job_id: Annotated[int | None, Query(ge=1)] = None,
    page_token: Annotated[str | None, Query()] = None,
) -> DatabricksCategoryPageResponse:
    """Return paginated resources and state for a workspace category."""
    return await service.get_category_resources(
        connection_id=connection_id,
        category=category,
        limit=limit,
        offset=offset,
        force_refresh=force_refresh,
        job_id=job_id,
        page_token=page_token,
    )


@router.get(
    "/connections/{connection_id}/unity-catalog",
    response_model=UnityCatalogMetadataResponse,
    summary="Get Live Unity Catalog Hierarchy & Effective Grants",
    description="Reads Unity Catalog catalogs, schemas, tables, columns, and effective permissions metadata via REST APIs.",
)
async def get_workspace_unity_catalog(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    catalog_name: Annotated[str | None, Query()] = None,
    include_permissions: Annotated[bool, Query()] = True,
    force_refresh: Annotated[bool, Query()] = False,
) -> UnityCatalogMetadataResponse:
    """Discover Unity Catalog catalogs, schemas, tables, and effective grants."""
    return await service.get_unity_catalog_metadata(
        connection_id=connection_id,
        catalog_name=catalog_name,
        include_permissions=include_permissions,
        force_refresh=force_refresh,
    )


@router.get(
    "/connections/{connection_id}/system-tables",
    response_model=SystemTablesMetadataResponse,
    summary="Get Live System Tables Metadata (Zero SQL)",
    description="Discovers available system.* schemas, tables, column metadata, and SELECT grant status without executing SQL or starting compute.",
)
async def get_workspace_system_tables(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    force_refresh: Annotated[bool, Query()] = False,
    warehouse_id: Annotated[str | None, Query()] = None,
) -> SystemTablesMetadataResponse:
    """Discover system.* schemas and tables cleanly via UC REST APIs."""
    return await service.get_system_tables_metadata(
        connection_id=connection_id,
        force_refresh=force_refresh,
        warehouse_id=warehouse_id,
    )


@router.get(
    "/connections/{connection_id}/system-tables/verification-plan",
    summary="Get Bounded System Tables SQL Verification & Cost Plan (Zero SQL Executed)",
    description="Returns bounded SELECT SQL queries for the 15 prioritized system.* tables and retrieval cost guardrails without executing SQL.",
)
async def get_system_tables_verification_plan(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    start_date: Annotated[str, Query()] = "2026-11-01",
    end_date: Annotated[str, Query()] = "2026-12-04",
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict[str, Any]:
    """Return a non-executing bounded SQL verification plan for human approval."""
    from cloud_recommender.services.databricks.billing_sql import build_retrieval_cost_plan

    conn = service._resolve_raw_connection(connection_id)
    if not conn:
        raise HTTPException(status_code=404, detail=f"Databricks connection '{connection_id}' not found.")
    cloud_str = conn["cloud"].value if hasattr(conn["cloud"], "value") else str(conn["cloud"])
    return build_retrieval_cost_plan(
        workspace_id=conn["workspace_id"],
        cloud=cloud_str,
        warehouse_id=conn.get("warehouse_id"),
        warehouse_state="STOPPED" if cloud_str == "aws" else "RUNNING_OR_AUTO_STOP",
        start_date=start_date,
        end_date=end_date,
        limit=limit,
    )


@router.get(
    "/connections/{connection_id}/query-history",
    response_model=LiveQueryHistoryResponse,
    summary="Get Paginated Read-Only SQL Query History",
    description="Retrieves paginated SQL query history metadata via Databricks Query History REST API without executing SQL or starting warehouses.",
)
async def get_workspace_query_history(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    warehouse_id: Annotated[str | None, Query()] = None,
    status: Annotated[str | None, Query()] = None,
    start_time_ms: Annotated[int | None, Query(ge=0)] = None,
    end_time_ms: Annotated[int | None, Query(ge=0)] = None,
    query_source: Annotated[str | None, Query()] = None,
    max_results: Annotated[int, Query(ge=1, le=100)] = 50,
    page_token: Annotated[str | None, Query()] = None,
) -> LiveQueryHistoryResponse:
    """Retrieve paginated SQL query history metadata safely."""
    return await service.get_query_history(
        connection_id=connection_id,
        warehouse_id=warehouse_id,
        status_filter=status,
        start_time_ms=start_time_ms,
        end_time_ms=end_time_ms,
        query_source=query_source,
        max_results=max_results,
        page_token=page_token,
    )


@router.get(
    "/connections/{connection_id}/jobs-intelligence",
    response_model=JobIntelligenceResponse,
    summary="Get Persisted Databricks Job, Task, and Execution Intelligence (Phase D3)",
    description="Reads persisted Job Intelligence from PostgreSQL without triggering live APIs unless refresh=true.",
)
async def get_workspace_jobs_intelligence(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    runs_limit: Annotated[int, Query(ge=1, le=500)] = 100,
    refresh: Annotated[bool, Query()] = False,
) -> JobIntelligenceResponse:
    """Retrieve Job, Task, and Run Intelligence from PostgreSQL (or refresh if requested)."""
    return await service.get_job_intelligence(
        connection_id=connection_id,
        runs_limit_per_job=runs_limit,
        force_refresh=refresh,
    )


@router.post(
    "/connections/{connection_id}/jobs-intelligence/refresh",
    response_model=JobIntelligenceResponse,
    summary="Refresh Live Databricks Job & Run Intelligence (Phase D3)",
    description="Executes read-only Databricks Jobs API discovery and idempotently persists snapshots to PostgreSQL.",
)
async def refresh_workspace_jobs_intelligence(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    runs_limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> JobIntelligenceResponse:
    """Manually refresh live Job Intelligence and persist to PostgreSQL."""
    return await service.refresh_job_intelligence(
        connection_id=connection_id,
        runs_limit_per_job=runs_limit,
    )


@router.get(
    "/connections/{connection_id}/jobs/{job_id}",
    response_model=JobInventoryItem,
    summary="Get Single Job Detail & Task DAG (Phase D3)",
)
async def get_workspace_job_detail(
    connection_id: str,
    job_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
) -> JobInventoryItem:
    """Retrieve persisted job detail, task DAG, and recent runs."""
    res = await service.get_job_intelligence(connection_id=connection_id, force_refresh=False)
    job = next((j for j in res.jobs if j.job_id == job_id), None)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job '{job_id}' not found in persisted snapshot for connection '{connection_id}'.",
        )
    return job


@router.get(
    "/connections/{connection_id}/jobs/{job_id}/runs/{run_id}",
    response_model=JobRunSummary,
    summary="Get Single Job Run & Task Execution Detail (Phase D3)",
)
async def get_workspace_job_run_detail(
    connection_id: str,
    job_id: str,
    run_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
) -> JobRunSummary:
    """Retrieve persisted run detail and child task durations/errors."""
    res = await service.get_job_intelligence(connection_id=connection_id, force_refresh=False)
    job = next((j for j in res.jobs if j.job_id == job_id), None)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job '{job_id}' not found for connection '{connection_id}'.",
        )
    run = next((r for r in job.recent_runs if r.run_id == run_id), None)
    if not run:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Run '{run_id}' not found for job '{job_id}'.",
        )
    return run


@router.get(
    "/connections/{connection_id}/source-intelligence",
    response_model=SourceIntelligenceResponse,
    summary="Get Persisted Databricks Source Code Intelligence (Phase D4)",
    description="Returns persisted source metadata, accessibility status, complexity metrics, dependencies, and static analysis findings.",
)
async def get_workspace_source_intelligence(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    job_id: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> SourceIntelligenceResponse:
    """Retrieve persisted Source Code Intelligence without triggering live source crawl."""
    res = await service.get_source_intelligence(connection_id=connection_id, job_id=job_id)
    res.records = res.records[:limit]
    return res


@router.post(
    "/connections/{connection_id}/source-intelligence/refresh",
    response_model=SourceIntelligenceResponse,
    summary="Retrieve Authorized Sources & Run Deterministic Static Analysis (Phase D4)",
    description="Retrieves authorized job-associated notebooks/scripts, hashes content, runs non-executing AST/SQL analysis, and persists to PostgreSQL.",
)
async def refresh_workspace_source_intelligence(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    include_standalone_sample: Annotated[bool, Query()] = True,
) -> SourceIntelligenceResponse:
    """Manually retrieve authorized sources, analyze locally, and persist to PostgreSQL."""
    return await service.refresh_source_intelligence(
        connection_id=connection_id,
        include_standalone_sample=include_standalone_sample,
    )


@router.get(
    "/connections/{connection_id}/jobs/{job_id}/source",
    response_model=JobSourceDrilldownResponse,
    summary="Get Job- & Task-Associated Source Intelligence Drill-Down (Phase D4)",
)
async def get_workspace_job_source(
    connection_id: str,
    job_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
) -> JobSourceDrilldownResponse:
    """Retrieve persisted task-level source intelligence for a specific job."""
    return await service.get_job_source_drilldown(connection_id=connection_id, job_id=job_id)


@router.get(
    "/connections/{connection_id}/source-intelligence/findings",
    response_model=list[SourceFinding],
    summary="List Static Analysis Findings (Phase D4)",
)
async def list_workspace_source_findings(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    job_id: Annotated[str | None, Query()] = None,
    severity: Annotated[str | None, Query()] = None,
    category: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[SourceFinding]:
    """List persisted static analysis findings with optional filtering."""
    res = await service.get_source_intelligence(connection_id=connection_id, job_id=job_id)
    all_findings: list[SourceFinding] = []
    for rec in res.records:
        all_findings.extend(rec.findings)
    if res.standalone_validation_sample and not job_id:
        all_findings.extend(res.standalone_validation_sample.findings)

    if severity:
        all_findings = [f for f in all_findings if f.severity.value.lower() == severity.lower()]
    if category:
        all_findings = [f for f in all_findings if f.finding_category.lower() == category.lower()]
    return all_findings[:limit]


@router.get(
    "/connections/{connection_id}/compute-performance",
    response_model=ComputePerformanceResponse,
    summary="Get Persisted Databricks Compute Performance & Inventory (Phase D5)",
    description="Reads persisted compute configuration snapshots and utilization coverage from PostgreSQL (zero outbound API calls).",
)
async def get_workspace_compute_performance(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    job_id: Annotated[str | None, Query()] = None,
) -> ComputePerformanceResponse:
    """Retrieve persisted Compute Performance without triggering live APIs or SQL."""
    return await service.get_compute_performance(connection_id=connection_id, job_id=job_id)


@router.post(
    "/connections/{connection_id}/compute-performance/refresh",
    response_model=ComputePerformanceResponse,
    summary="Refresh Non-Chargeable Compute Metadata & System Table Access (Phase D5)",
    description="Queries read-only Jobs, Warehouses, and Unity Catalog table metadata without starting warehouses or executing SQL.",
)
async def refresh_workspace_compute_performance(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
) -> ComputePerformanceResponse:
    """Refresh non-chargeable compute metadata and persist to PostgreSQL."""
    return await service.refresh_compute_metadata(connection_id=connection_id)


@router.get(
    "/connections/{connection_id}/cost-analysis",
    response_model=CostAnalysisResponse,
    summary="Get Persisted Databricks Cost Analysis & Attribution (Phase D5)",
    description="Reads persisted DBU usage, catalog pricing estimates, and job-level cost attribution from PostgreSQL (zero SQL).",
)
async def get_workspace_cost_analysis(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    job_id: Annotated[str | None, Query()] = None,
) -> CostAnalysisResponse:
    """Retrieve persisted Cost Analysis without triggering live billing SQL."""
    return await service.get_cost_analysis(connection_id=connection_id, job_id=job_id)


@router.post(
    "/connections/{connection_id}/cost-analysis/refresh",
    summary="Request Live Billing SQL Ingestion (Approval Gate Enforced, Phase D5)",
    description="Enforces human approval gate before executing any billing SQL or starting a stopped SQL warehouse.",
)
async def refresh_workspace_cost_analysis(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    approved: Annotated[bool, Query()] = False,
) -> dict[str, object]:
    """Enforce approval gate for live billing SQL ingestion; never starts stopped warehouses."""
    cost_state = await service.get_cost_analysis(connection_id=connection_id)
    if not approved:
        return {
            "status": "APPROVAL_REQUIRED",
            "connection_id": connection_id,
            "workspace_id": cost_state.workspace_id,
            "warehouse_id": cost_state.warehouse_id,
            "warehouse_state": cost_state.warehouse_state,
            "message": "Live billing SQL ingestion requires explicit human approval and USE SCHEMA / SELECT privileges on system.billing.*. Stopped warehouses are never started automatically.",
            "approval_plan_doc": "docs/DATABRICKS_BILLING_QUERY_APPROVAL_PLAN.md",
        }
    return {
        "status": "BLOCKED_INSUFFICIENT_PERMISSIONS",
        "connection_id": connection_id,
        "workspace_id": cost_state.workspace_id,
        "warehouse_id": cost_state.warehouse_id,
        "warehouse_state": cost_state.warehouse_state,
        "message": "Cannot execute SQL: SQL Warehouse is STOPPED and principal lacks USE SCHEMA / SELECT on system.billing.usage & system.billing.list_prices.",
    }


@router.get(
    "/connections/{connection_id}/optimization-recommendations",
    response_model=OptimizationAnalysisResponse,
    summary="Get Persisted Databricks AI & Deterministic Optimization Recommendations (Phase D6)",
    description="Reads persisted job complexity assessments, deterministic recommendations, and AI provenance from PostgreSQL with zero outbound API or LLM calls.",
)
async def get_workspace_optimization_recommendations(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    job_id: Annotated[str | None, Query()] = None,
) -> OptimizationAnalysisResponse:
    """Retrieve persisted Phase D6 recommendations without triggering outbound APIs or LLMs."""
    return await service.get_optimization_recommendations(
        connection_id=connection_id, job_id=job_id
    )


@router.post(
    "/connections/{connection_id}/optimization-recommendations/generate",
    response_model=OptimizationAnalysisResponse,
    summary="Generate Deterministic Databricks Optimization Recommendations (Phase D6)",
    description="Computes job complexity scores and deterministic recommendations from persisted D3-D5 evidence with zero LLM calls.",
)
async def generate_workspace_optimization_recommendations(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    _body: GenerateOptimizationRequest | None = None,
) -> OptimizationAnalysisResponse:
    """Generate and persist deterministic complexity scores and optimization recommendations."""
    return await service.generate_optimization_recommendations(connection_id=connection_id)


@router.post(
    "/connections/{connection_id}/optimization-recommendations/enrich",
    response_model=OptimizationAnalysisResponse,
    summary="Run Approval-Gated Groq AI Enrichment on Databricks Recommendations (Phase D6)",
    description="Enriches deterministic recommendations using Groq structured outputs when explicitly human-approved and backend flags are enabled.",
)
async def enrich_workspace_optimization_recommendations(
    connection_id: str,
    request: EnrichOptimizationRequest,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
) -> OptimizationAnalysisResponse:
    """Run approval-gated Groq AI enrichment with strict schema validation and caching."""
    try:
        return await service.enrich_optimization_recommendations(
            connection_id=connection_id, request=request
        )
    except (GroqDisabledError, GroqNotConfiguredError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except (GroqModelUnsupportedError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except GroqProviderError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc


@router.get(
    "/connections/{connection_id}/optimization-roadmap",
    response_model=OptimizationRoadmapResponse,
    summary="Get Phase D7 Financial Benefits & Phased Optimization Roadmap",
    description="Computes phased implementation roadmap and non-fabricated financial benefits from persisted D5/D6 state (zero outbound API or LLM calls).",
)
async def get_workspace_optimization_roadmap(
    connection_id: str,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
    job_id: Annotated[str | None, Query()] = None,
) -> OptimizationRoadmapResponse:
    """Retrieve Phase D7 Financial Benefits & Phased Optimization Roadmap."""
    return await service.get_optimization_roadmap(connection_id=connection_id, job_id=job_id)


@router.post(
    "/connections/{connection_id}/jobs/{job_id}/optimize",
    response_model=OptimizationAnalysisResponse,
    summary="Optimize Single Databricks Job (Deterministic + Approval-Gated AI)",
    description="Coordinates deterministic optimization and optional approval-gated AI enrichment strictly scoped to a single job.",
)
async def optimize_single_databricks_job(
    connection_id: str,
    job_id: str,
    request: OptimizeJobRequest,
    service: Annotated[DatabricksWorkspaceService, Depends(get_workspace_service)],
) -> OptimizationAnalysisResponse:
    """Run job-scoped optimization without mixing workspace-wide recommendations."""
    try:
        return await service.optimize_single_job(
            connection_id=connection_id, job_id=job_id, request=request
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
