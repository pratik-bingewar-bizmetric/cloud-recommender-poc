"""Unified Multi-Cloud Workload Optimization & Permission Intelligence API routes (Phase D9)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.core.auth import AuthenticatedUser, get_current_user, owner_key_for
from cloud_recommender.db.session import get_db_session
from cloud_recommender.schemas.workload_optimization import (
    CapabilityMatrixResponse,
    CheckAccessRequest,
    NormalizedWorkloadDetail,
    OwnerResolutionResult,
    WorkloadListResponse,
    WorkloadPermissionsResponse,
)
from cloud_recommender.services.workload_optimization.adapters import (
    UnifiedWorkloadOptimizationService,
)
from cloud_recommender.services.workload_optimization.capability_matrix import (
    get_provider_capability_matrix,
)

CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]

router = APIRouter(prefix="/workload-optimization", tags=["Workload Optimization"])


def get_workload_service() -> UnifiedWorkloadOptimizationService:
    return UnifiedWorkloadOptimizationService()


@router.post("/resource-rightsizing")
async def evaluate_resource_rightsizing(
    payload: dict[str, Any],
    user: CurrentUser,
) -> dict[str, Any]:
    """Evaluate unified multi-cloud resource optimization & rightsizing (advisory, read-only)."""
    from cloud_recommender.services.workload_optimization.resource_optimization_service import (
        OptimizationThresholds,
        ResourceEvidenceInput,
        UnifiedResourceOptimizationService,
    )

    _ = user
    raw_resources = payload.get("resources") or []
    raw_thresholds = payload.get("thresholds")
    resources = [ResourceEvidenceInput(**r) for r in raw_resources]
    thresholds = (
        OptimizationThresholds(**raw_thresholds) if isinstance(raw_thresholds, dict) else None
    )
    report = UnifiedResourceOptimizationService().evaluate(resources, thresholds)
    return report.model_dump(mode="json")


@router.post("/ai-intelligence/analyze")
async def analyze_with_unified_ai(
    payload: dict[str, Any],
    user: CurrentUser,
) -> dict[str, Any]:
    """Explicitly trigger or inspect cached Unified Groq AI recommendations (never auto-called)."""
    from cloud_recommender.services.ai.unified_ai_intelligence_service import (
        UnifiedAiAnalysisRequest,
        UnifiedAiIntelligenceService,
    )

    req = UnifiedAiAnalysisRequest(
        tenant_id=user.tid or "default",
        **{k: v for k, v in payload.items() if k != "tenant_id"},
    )
    res = await UnifiedAiIntelligenceService().analyze(req)
    return res.model_dump(mode="json")


@router.get("/capabilities", response_model=CapabilityMatrixResponse)
async def get_capabilities(_user: CurrentUser) -> CapabilityMatrixResponse:
    """Return the authoritative multi-cloud workload optimization capability matrix."""
    return get_provider_capability_matrix()


@router.get("/workloads", response_model=WorkloadListResponse)
async def list_workloads(
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[UnifiedWorkloadOptimizationService, Depends(get_workload_service)],
    provider: str | None = Query(default=None),
    connection_id: str | None = Query(default=None),
) -> WorkloadListResponse:
    """List normalized workloads across Databricks, Azure, AWS, and GCP for the active tenant."""
    return await service.list_workloads(
        db,
        owner_key=owner_key_for(user),
        tenant_id=user.tid or "default",
        provider_filter=provider,
        connection_id_filter=connection_id,
    )


@router.get("/workloads/{workload_id:path}/permissions", response_model=WorkloadPermissionsResponse)
async def get_workload_permissions(
    workload_id: str,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[UnifiedWorkloadOptimizationService, Depends(get_workload_service)],
) -> WorkloadPermissionsResponse:
    """Inspect read-only permission availability for a specific workload."""
    res = await service.get_workload_permissions(
        db,
        owner_key=owner_key_for(user),
        tenant_id=user.tid or "default",
        workload_id_or_key=workload_id,
    )
    if res is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workload not found.")
    return res


@router.get("/workloads/{workload_id:path}/owner", response_model=OwnerResolutionResult)
async def get_workload_owner(
    workload_id: str,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[UnifiedWorkloadOptimizationService, Depends(get_workload_service)],
) -> OwnerResolutionResult:
    """Return authoritative owner & access approver resolution for a workload."""
    res = await service.get_workload_permissions(
        db,
        owner_key=owner_key_for(user),
        tenant_id=user.tid or "default",
        workload_id_or_key=workload_id,
    )
    if res is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workload not found.")
    return res.owner_resolution


@router.post(
    "/workloads/{workload_id:path}/check-access", response_model=WorkloadPermissionsResponse
)
async def check_workload_access(
    workload_id: str,
    _body: CheckAccessRequest,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[UnifiedWorkloadOptimizationService, Depends(get_workload_service)],
) -> WorkloadPermissionsResponse:
    """Perform a read-only permission re-check for a workload."""
    res = await service.get_workload_permissions(
        db,
        owner_key=owner_key_for(user),
        tenant_id=user.tid or "default",
        workload_id_or_key=workload_id,
    )
    if res is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workload not found.")
    return res


@router.get("/workloads/{workload_id:path}", response_model=NormalizedWorkloadDetail)
async def get_workload_detail(
    workload_id: str,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[UnifiedWorkloadOptimizationService, Depends(get_workload_service)],
) -> NormalizedWorkloadDetail:
    """Return normalized workload detail, permission findings, and recommendations."""
    res = await service.get_workload_detail(
        db,
        owner_key=owner_key_for(user),
        tenant_id=user.tid or "default",
        workload_id_or_key=workload_id,
    )
    if res is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workload not found.")
    return res
