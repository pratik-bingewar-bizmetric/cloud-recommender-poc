"""Unified Multi-Cloud Workload Optimization Adapters (Phase D9)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.db.models import (
    AccessRequestItemModel,
    AccessRequestModel,
    CloudConnectionModel,
    DatabricksComplexityAssessmentModel,
    DatabricksCostAttributionModel,
    DatabricksJobRunModel,
    DatabricksJobSnapshotModel,
    DatabricksJobTaskModel,
    DatabricksOptimizationRecommendationModel,
    DatabricksSourceRecordModel,
    IngestionResourceRecordModel,
    IngestionRunModel,
    WorkloadOwnerMappingModel,
)
from cloud_recommender.schemas.workload_optimization import (
    NormalizedWorkloadDetail,
    NormalizedWorkloadSummary,
    PermissionAvailabilityStatus,
    PermissionFindingItem,
    WorkloadCostAttributionSummary,
    WorkloadListResponse,
    WorkloadPermissionsResponse,
    WorkloadRecommendationItem,
)
from cloud_recommender.services.workload_optimization.owner_resolution_service import (
    OwnerResolutionService,
)
from cloud_recommender.services.workload_optimization.permission_intelligence_service import (
    PermissionIntelligenceService,
)

ACTIVE_REQUEST_STATUSES = {
    "DRAFT",
    "REQUEST_RAISED",
    "AWAITING_APPROVAL",
    "APPROVED_PENDING_GRANT",
    "ACCESS_VERIFICATION_PENDING",
}

AZURE_WORKLOAD_TYPE_MAP = {
    "microsoft.datafactory/factories/pipelines": (
        "azure_data_factory_pipeline",
        "Azure Data Factory Pipeline",
    ),
    "microsoft.synapse/workspaces/pipelines": ("azure_synapse_pipeline", "Azure Synapse Pipeline"),
    "microsoft.web/sites": ("azure_function", "Azure Function App"),
    "microsoft.automation/automationaccounts": ("azure_automation_job", "Azure Automation Job"),
    "microsoft.app/jobs": ("azure_container_apps_job", "Azure Container Apps Job"),
}

AWS_WORKLOAD_TYPE_MAP = {
    "aws::lambda::function": ("aws_lambda_function", "AWS Lambda Function"),
    "lambda": ("aws_lambda_function", "AWS Lambda Function"),
    "aws::glue::job": ("aws_glue_job", "AWS Glue Job"),
    "glue": ("aws_glue_job", "AWS Glue Job"),
    "aws::stepfunctions::statemachine": ("aws_step_functions", "AWS Step Functions"),
    "aws::batch::jobdefinition": ("aws_batch", "AWS Batch"),
    "aws::emr::cluster": ("aws_emr", "Amazon EMR"),
}

GCP_WORKLOAD_TYPE_MAP = {
    "dataflow.googleapis.com/job": ("gcp_dataflow", "Cloud Dataflow Job"),
    "dataproc.googleapis.com/job": ("gcp_dataproc", "Cloud Dataproc Job"),
    "run.googleapis.com/job": ("gcp_cloud_run_job", "Cloud Run Job"),
    "composer.googleapis.com/environment": ("gcp_cloud_composer", "Cloud Composer Workflow"),
    "bigquerydatatransfer.googleapis.com/transferconfig": (
        "gcp_scheduled_bigquery",
        "Scheduled BigQuery",
    ),
}


class UnifiedWorkloadOptimizationService:
    """Aggregates and normalizes workloads across Databricks, Azure, AWS, and GCP."""

    def __init__(
        self,
        permission_service: PermissionIntelligenceService | None = None,
        owner_service: OwnerResolutionService | None = None,
    ) -> None:
        self.permission_service = permission_service or PermissionIntelligenceService()
        self.owner_service = owner_service or OwnerResolutionService()

    async def _load_active_requests_map(
        self,
        db: AsyncSession,
        owner_key: str,
    ) -> dict[tuple[str, str], dict[str, tuple[str, str]]]:
        """Map (connection_id, workload_id) -> {capability: (request_id, status)}."""
        stmt = (
            select(AccessRequestModel, AccessRequestItemModel)
            .join(
                AccessRequestItemModel, AccessRequestItemModel.request_id == AccessRequestModel.id
            )
            .where(
                AccessRequestModel.owner_key == owner_key,
                AccessRequestModel.status.in_(ACTIVE_REQUEST_STATUSES),
            )
        )
        rows = (await db.execute(stmt)).all()
        out: dict[tuple[str, str], dict[str, tuple[str, str]]] = {}
        for req, item in rows:
            out.setdefault((req.connection_id, req.workload_id), {})[item.capability] = (
                str(req.id),
                req.status,
            )
        return out

    async def _load_owner_mappings(
        self,
        db: AsyncSession,
        owner_key: str,
    ) -> dict[tuple[str, str], dict[str, Any]]:
        stmt = select(WorkloadOwnerMappingModel).where(
            WorkloadOwnerMappingModel.owner_key == owner_key
        )
        rows = (await db.execute(stmt)).scalars().all()
        return {
            (r.connection_id, r.workload_id): {
                "job_creator": r.job_creator,
                "job_owner": r.job_owner,
                "runtime_identity": r.runtime_identity,
                "resource_owner": r.resource_owner,
                "source_code_owner": r.source_code_owner,
                "access_approver_name": r.access_approver_name,
                "access_approver_email": r.access_approver_email,
            }
            for r in rows
        }

    def _summarize_access_status(
        self, findings: list[PermissionFindingItem]
    ) -> tuple[str, int, int]:
        avail = sum(
            1
            for f in findings
            if f.availability_status == PermissionAvailabilityStatus.ACCESS_GRANTED
        )
        restr = sum(
            1
            for f in findings
            if f.availability_status
            in (
                PermissionAvailabilityStatus.ACCESS_DENIED,
                PermissionAvailabilityStatus.AUTHENTICATION_REQUIRED,
            )
        )
        if restr > 0 and avail == 0:
            return "restricted", avail, restr
        if restr > 0:
            return "partial", avail, restr
        if avail > 0:
            return "complete", avail, restr
        return "unknown", avail, restr

    async def list_workloads(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        tenant_id: str,
        provider_filter: str | None = None,
        connection_id_filter: str | None = None,
    ) -> WorkloadListResponse:
        owner_tid, _, owner_oid = owner_key.partition(":")
        conns_stmt = select(CloudConnectionModel).where(
            CloudConnectionModel.owner_tid == owner_tid,
            CloudConnectionModel.owner_oid == owner_oid,
        )
        conns = (await db.execute(conns_stmt)).scalars().all()
        conn_by_id = {str(c.id): c for c in conns}
        authorized_conn_ids = list(conn_by_id.keys())

        # Include organization-configured Databricks workspace connections for the active tenant/dev scope
        org_dbx_conns: dict[str, Any] = {}
        try:
            from cloud_recommender.services.databricks.workspace_service import (
                DatabricksWorkspaceService,
            )

            for dbx_c in DatabricksWorkspaceService().list_connections():
                org_dbx_conns[dbx_c.connection_id] = dbx_c
        except Exception:
            org_dbx_conns = {}

        active_reqs = await self._load_active_requests_map(db, owner_key)
        owner_maps = await self._load_owner_mappings(db, owner_key)

        workloads: list[NormalizedWorkloadSummary] = []

        # 1. Databricks Jobs (Azure / AWS / GCP Databricks)
        # Strict tenant membership: never allow an untrusted JWT tid="dev"/"default" alone
        # to access organization-configured Databricks workspaces. Only explicit tenant_id
        # matches (or explicit local-dev opt-in when dev_auth_enabled=True) are permitted.
        from cloud_recommender.core.config import get_settings

        settings = get_settings()
        is_explicit_local_dev = (
            settings.dev_auth_enabled
            and not settings.entra_auth_enabled
            and settings.app_env in ("development", "testing")
            and owner_key == "dev:local-dev-user"
        )
        allowed_dbx_tenants = {tenant_id, "default"} if is_explicit_local_dev else {tenant_id}
        all_dbx_conn_ids = list(dict.fromkeys([*authorized_conn_ids, *org_dbx_conns.keys()]))
        if all_dbx_conn_ids and (not provider_filter or "databricks" in provider_filter.lower()):
            dbx_stmt = select(DatabricksJobSnapshotModel).where(
                or_(
                    DatabricksJobSnapshotModel.connection_id.in_(authorized_conn_ids)
                    if authorized_conn_ids
                    else False,
                    (  # type: ignore[arg-type]
                        DatabricksJobSnapshotModel.connection_id.in_(list(org_dbx_conns.keys()))
                        & DatabricksJobSnapshotModel.tenant_id.in_(list(allowed_dbx_tenants))
                    )
                    if org_dbx_conns
                    else False,
                )
            )
            if connection_id_filter:
                dbx_stmt = dbx_stmt.where(
                    DatabricksJobSnapshotModel.connection_id == connection_id_filter
                )
            dbx_jobs = (await db.execute(dbx_stmt)).scalars().all()

            for job in dbx_jobs:
                conn = conn_by_id.get(job.connection_id)
                org_conn = org_dbx_conns.get(job.connection_id)
                cloud_hint = (
                    conn.provider
                    if conn
                    else str(
                        org_conn.cloud.value if hasattr(org_conn.cloud, "value") else org_conn.cloud
                    )
                    if org_conn
                    else job.cloud
                )
                dbx_provider = (
                    "aws_databricks"
                    if cloud_hint == "aws"
                    else "gcp_databricks"
                    if cloud_hint == "gcp"
                    else "azure_databricks"
                )
                if provider_filter and provider_filter.lower() not in (dbx_provider, "databricks"):
                    continue

                tasks = (
                    (
                        await db.execute(
                            select(DatabricksJobTaskModel).where(
                                DatabricksJobTaskModel.connection_id == job.connection_id,
                                DatabricksJobTaskModel.job_id == job.job_id,
                            )
                        )
                    )
                    .scalars()
                    .all()
                )

                sources = (
                    (
                        await db.execute(
                            select(DatabricksSourceRecordModel).where(
                                DatabricksSourceRecordModel.connection_id == job.connection_id,
                                DatabricksSourceRecordModel.job_id == job.job_id,
                                DatabricksSourceRecordModel.is_standalone_sample.is_(False),
                            )
                        )
                    )
                    .scalars()
                    .all()
                )

                runs = (
                    (
                        await db.execute(
                            select(DatabricksJobRunModel)
                            .where(
                                DatabricksJobRunModel.connection_id == job.connection_id,
                                DatabricksJobRunModel.job_id == job.job_id,
                            )
                            .order_by(DatabricksJobRunModel.start_time.desc())
                            .limit(5)
                        )
                    )
                    .scalars()
                    .all()
                )

                cost_row = (
                    (
                        await db.execute(
                            select(DatabricksCostAttributionModel).where(
                                DatabricksCostAttributionModel.connection_id == job.connection_id,
                                DatabricksCostAttributionModel.job_id == job.job_id,
                            )
                        )
                    )
                    .scalars()
                    .first()
                )

                comp_row = (
                    (
                        await db.execute(
                            select(DatabricksComplexityAssessmentModel).where(
                                DatabricksComplexityAssessmentModel.connection_id
                                == job.connection_id,
                                DatabricksComplexityAssessmentModel.job_id == job.job_id,
                            )
                        )
                    )
                    .scalars()
                    .first()
                )

                recs = (
                    (
                        await db.execute(
                            select(DatabricksOptimizationRecommendationModel).where(
                                DatabricksOptimizationRecommendationModel.connection_id
                                == job.connection_id,
                                DatabricksOptimizationRecommendationModel.job_id == job.job_id,
                            )
                        )
                    )
                    .scalars()
                    .all()
                )

                org_label = (
                    (
                        getattr(org_conn, "display_name", None)
                        or getattr(org_conn, "workspace_name", None)
                        or job.connection_id
                    )
                    if org_conn
                    else job.connection_id
                )
                identity_req = f"Connection:{conn.name}" if conn else f"Connection:{org_label}"
                findings = self.permission_service.evaluate_databricks_job_permissions(
                    job_id=job.job_id,
                    job_name=job.job_name,
                    workspace_id=job.workspace_id,
                    identity_requiring_access=identity_req,
                    tasks=[{"task_key": t.task_key, "task_type": t.task_type} for t in tasks],
                    source_records=[
                        {
                            "access_status": s.accessibility_status,
                            "source_path": s.normalized_path or s.original_path,
                            "original_path": s.original_path,
                            "source_type": s.source_type,
                            "task_key": s.task_key,
                        }
                        for s in sources
                    ],
                    has_execution_history=len(runs) > 0,
                    history_status=job.history_status,
                    has_compute_metrics=len(tasks) > 0,
                    cost_status=cost_row.cost_status if cost_row else "RESTRICTED",
                    active_requests_by_cap=active_reqs.get((job.connection_id, job.job_id), {}),
                )

                owner_res = self.owner_service.resolve_owner(
                    workload_id=job.job_id,
                    provider=dbx_provider,
                    creator_user_name=job.creator_user_name,
                    run_as_user_name=(job.tags or {}).get("run_as"),
                    owner_tag=(job.tags or {}).get("owner") or (job.tags or {}).get("Owner"),
                    owner_email_tag=(job.tags or {}).get("owner_email")
                    or (job.tags or {}).get("OwnerEmail"),
                    persisted_mapping=owner_maps.get((job.connection_id, job.job_id)),
                )
                acc_status, avail_cnt, restr_cnt = self._summarize_access_status(findings)
                durations = [
                    r.run_duration_seconds
                    for r in runs
                    if r.run_duration_seconds and r.run_duration_seconds > 0
                ]
                avg_dur = round(sum(durations) / len(durations), 1) if durations else None

                workloads.append(
                    NormalizedWorkloadSummary(
                        workload_key=f"{dbx_provider}:{job.connection_id}:{job.workspace_id}:{job.job_id}",
                        provider=dbx_provider,
                        tenant_id=tenant_id,
                        connection_id=job.connection_id,
                        account_or_subscription_id=conn.scope_id if conn else job.workspace_id,
                        region=None,
                        workspace_id=job.workspace_id,
                        workspace_name=conn.name
                        if conn
                        else org_label
                        if org_conn
                        else job.workspace_id,
                        workload_id=job.job_id,
                        workload_name=job.job_name,
                        workload_type="databricks_job",
                        owner_summary=owner_res,
                        execution_status=runs[0].result_state
                        or runs[0].life_cycle_state  # type: ignore[attr-defined]
                        or "Observed"
                        if runs
                        else "No visible runs",
                        avg_duration_seconds=avg_dur,
                        complexity=comp_row.complexity_level
                        if comp_row
                        else "insufficient_evidence",
                        optimization_opportunity_count=len(recs),
                        access_status_summary=acc_status,
                        restricted_capabilities_count=restr_cnt,
                        available_capabilities_count=avail_cnt,
                        active_request_count=len(
                            active_reqs.get((job.connection_id, job.job_id), {})
                        ),
                        source_availability=(
                            next(
                                (
                                    f.availability_status.value
                                    for f in findings
                                    if f.capability == "source_code"
                                ),
                                "NOT_YET_VERIFIED",
                            )
                        ),
                        permission_availability=acc_status,
                        cost_attribution=WorkloadCostAttributionSummary(
                            observed_cost_usd=float(cost_row.observed_cost_usd)  # type: ignore[attr-defined]
                            if cost_row and cost_row.observed_cost_usd is not None  # type: ignore[attr-defined]
                            else None,
                            catalog_estimated_cost_usd=float(cost_row.estimated_cost_usd)  # type: ignore[attr-defined]
                            if cost_row and cost_row.estimated_cost_usd is not None  # type: ignore[attr-defined]
                            else None,
                            projected_savings_usd=None,
                            realized_savings_usd=None,
                            availability_status=cost_row.cost_status
                            if cost_row
                            else "PERMISSION_REQUIRED",
                            explanation=(
                                "Observed DBU cost from system.billing."
                                if cost_row and cost_row.observed_cost_usd is not None  # type: ignore[attr-defined]
                                else "Unity Catalog system table permissions required for observed cost."
                            ),
                        ),
                        last_synced_at=job.last_ingested_at,
                        data_availability_status="partial" if restr_cnt > 0 else "complete",
                        supported_tabs=[
                            "overview",
                            "source",
                            "compute",
                            "cost",
                            "ai_optimization",
                            "optimization_roadmap",
                        ],
                    )
                )

        # 2. Azure, AWS, and GCP workloads discovered in ingestion_resource_records
        if authorized_conn_ids:
            resource_rows: list[Any] = []
            try:
                async with db.begin_nested():
                    res_stmt = (
                        select(IngestionResourceRecordModel, IngestionRunModel)
                        .join(
                            IngestionRunModel,
                            IngestionRunModel.run_id == IngestionResourceRecordModel.run_id,
                        )
                        .where(IngestionRunModel.connection_id.in_(authorized_conn_ids))
                    )
                    resource_rows = (await db.execute(res_stmt)).all()  # type: ignore[assignment]
            except Exception:
                resource_rows = []
            seen_keys: set[str] = set()
            for r, run in resource_rows:
                rtype = (r.resource_type or "").lower()
                prov = (run.provider or "").lower()
                if provider_filter and provider_filter.lower() != prov:
                    continue

                mapped: tuple[str, str] | None = None
                if prov == "azure":
                    mapped = AZURE_WORKLOAD_TYPE_MAP.get(rtype)
                elif prov == "aws":
                    mapped = AWS_WORKLOAD_TYPE_MAP.get(rtype)
                elif prov == "gcp":
                    mapped = GCP_WORKLOAD_TYPE_MAP.get(rtype)
                if not mapped:
                    continue

                wtype, _wlabel = mapped
                conn_id = run.connection_id
                if connection_id_filter and conn_id != connection_id_filter:
                    continue
                if r.resource_id in seen_keys:
                    continue
                seen_keys.add(r.resource_id)

                meta = r.metadata_json or {}
                tags = meta.get("tags") or {}
                owner_tag = tags.get("owner") or tags.get("Owner") or tags.get("team")
                owner_email_tag = tags.get("owner_email") or tags.get("OwnerEmail")
                res_name = meta.get("resource_name") or r.resource_id.split("/")[-1].split(":")[-1]
                findings = self.permission_service.evaluate_cloud_workload_permissions(
                    provider=prov,
                    connection_id=conn_id,
                    workload_id=r.resource_id,
                    workload_type=wtype,
                    identity_requiring_access=f"{prov.upper()} Read-Only Connector",
                    has_metrics=False,
                    has_cost=False,
                    metrics_restricted=False,
                    cost_restricted=True,
                    active_requests_by_cap=active_reqs.get((conn_id, r.resource_id), {}),
                )
                owner_res = self.owner_service.resolve_owner(
                    workload_id=r.resource_id,
                    provider=prov,
                    owner_tag=owner_tag,
                    owner_email_tag=owner_email_tag,
                    persisted_mapping=owner_maps.get((conn_id, r.resource_id)),
                )
                acc_status, avail_cnt, restr_cnt = self._summarize_access_status(findings)
                conn_obj = conn_by_id.get(conn_id)
                scope_val = conn_obj.scope_id if conn_obj else conn_id
                workloads.append(
                    NormalizedWorkloadSummary(
                        workload_key=f"{prov}:{conn_id}:{r.resource_group or 'default'}:{r.resource_id}",
                        provider=prov,
                        tenant_id=tenant_id,
                        connection_id=conn_id,
                        account_or_subscription_id=scope_val,
                        region=r.region,
                        workspace_id=r.resource_group,
                        workspace_name=r.resource_group or scope_val,
                        workload_id=r.resource_id,
                        workload_name=str(res_name),
                        workload_type=wtype,
                        owner_summary=owner_res,
                        execution_status="Discovered",
                        avg_duration_seconds=None,
                        complexity="standard",
                        optimization_opportunity_count=1,
                        access_status_summary=acc_status,
                        restricted_capabilities_count=restr_cnt,
                        available_capabilities_count=avail_cnt,
                        active_request_count=len(active_reqs.get((conn_id, r.resource_id), {})),
                        source_availability="UNSUPPORTED_BY_PROVIDER",
                        permission_availability=acc_status,
                        cost_attribution=WorkloadCostAttributionSummary(
                            observed_cost_usd=None,
                            catalog_estimated_cost_usd=None,
                            projected_savings_usd=None,
                            realized_savings_usd=None,
                            availability_status="PERMISSION_REQUIRED",
                            explanation="Billing permissions required for workload-level cost attribution.",
                        ),
                        last_synced_at=run.started_at,
                        data_availability_status="partial",
                        supported_tabs=["overview", "compute", "cost"],
                    )
                )

        return WorkloadListResponse(
            workloads=workloads,
            total=len(workloads),
            last_synced_at=datetime.now(UTC) if workloads else None,
        )

    def _build_cloud_recommendations(
        self,
        summary: NormalizedWorkloadSummary,
    ) -> list[WorkloadRecommendationItem]:
        """Generate deterministic, evidence-backed recommendations for Azure/AWS/GCP workloads."""
        recs: list[WorkloadRecommendationItem] = []
        if summary.provider == "aws":
            if summary.workload_type == "aws_lambda_function":
                recs.append(
                    WorkloadRecommendationItem(
                        recommendation_id=f"d9-aws-lambda-mem-{summary.workload_id}",
                        category="compute_rightsizing",
                        title="Evaluate Lambda Memory & Timeout Allocation via Read-Only Telemetry",
                        priority="medium",
                        confidence="medium",
                        summary="Review configured memory_size and timeout against CloudWatch Duration/MaxMemoryUsed before tuning.",
                        evidence="Discovered AWS Lambda function inventory record; CloudWatch telemetry required for exact rightsizing.",
                        implementation_guidance="Compare provisioned memory MB against p95 max memory used over 14 days; adjust only with human approval.",
                        risks="Over-aggressive memory reduction can increase execution duration or cause OOM errors.",
                        validation_steps="Verify CloudWatch Errors=0 and Duration p95 after staged test.",
                        rollback_considerations="Revert Lambda memory/timeout configuration to prior version.",
                    )
                )
            else:
                recs.append(
                    WorkloadRecommendationItem(
                        recommendation_id=f"d9-aws-compute-{summary.workload_id}",
                        category="resource_utilization",
                        title=f"Review {summary.workload_type.replace('_', ' ').title()} Worker Sizing & Retry Policy",
                        priority="medium",
                        confidence="low",
                        summary="Verify autoscaling worker bounds, idle cluster timeouts, and bounded retry backoff.",
                        evidence="Discovered AWS workload configuration; telemetry permissions enhance precision.",
                        implementation_guidance="Enable autoscaling / idle termination where supported via standard IaC review.",
                        risks="Reducing max workers may increase batch completion time.",
                        validation_steps="Monitor job duration and failure rate across 3 scheduled runs.",
                        rollback_considerations="Restore previous worker count and retry settings.",
                    )
                )
        elif summary.provider == "azure":
            recs.append(
                WorkloadRecommendationItem(
                    recommendation_id=f"d9-azure-{summary.workload_id}",
                    category="compute_rightsizing",
                    title=f"Review {summary.workload_type.replace('_', ' ').title()} Concurrency & Idle Allocation",
                    priority="medium",
                    confidence="medium",
                    summary="Inspect trigger frequency, retry intervals, and compute SKU sizing using Azure Monitor.",
                    evidence="Discovered Azure workload record; Monitoring Reader unlocks execution duration trends.",
                    implementation_guidance="Align trigger schedule and concurrency limits with downstream sink throughput.",
                    risks="Lower concurrency may increase queue latency during peak windows.",
                    validation_steps="Validate run duration and failure rate in Azure Monitor.",
                    rollback_considerations="Revert pipeline concurrency and trigger configuration.",
                )
            )
        elif summary.provider == "gcp":
            recs.append(
                WorkloadRecommendationItem(
                    recommendation_id=f"d9-gcp-{summary.workload_id}",
                    category="data_processing_efficiency",
                    title=f"Review {summary.workload_type.replace('_', ' ').title()} Autoscaling & Worker Sizing",
                    priority="medium",
                    confidence="low",
                    summary="Verify worker machine types, autoscaling bounds, and retry configuration.",
                    evidence="Discovered GCP workload asset; Cloud Monitoring viewer & BigQuery billing export unlock utilization/cost metrics.",
                    implementation_guidance="Review max_num_workers and idle timeouts during non-peak windows.",
                    risks="Tight worker caps can extend batch SLA windows.",
                    validation_steps="Verify job completion SLA and error rate.",
                    rollback_considerations="Restore prior worker pool settings.",
                )
            )
        return recs

    async def get_workload_detail(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        tenant_id: str,
        workload_id_or_key: str,
    ) -> NormalizedWorkloadDetail | None:
        all_resp = await self.list_workloads(db, owner_key=owner_key, tenant_id=tenant_id)
        match = next(
            (
                w
                for w in all_resp.workloads
                if w.workload_key == workload_id_or_key or w.workload_id == workload_id_or_key
            ),
            None,
        )
        if not match:
            return None

        perm_resp = await self.get_workload_permissions(
            db, owner_key=owner_key, tenant_id=tenant_id, workload_id_or_key=match.workload_key
        )
        all_findings = (
            (
                perm_resp.available_capabilities
                + perm_resp.restricted_capabilities
                + perm_resp.unavailable_capabilities
                + perm_resp.unsupported_capabilities
            )
            if perm_resp
            else []
        )

        recs: list[WorkloadRecommendationItem] = []
        if "databricks" in match.provider:
            db_recs = (
                (
                    await db.execute(
                        select(DatabricksOptimizationRecommendationModel).where(
                            DatabricksOptimizationRecommendationModel.connection_id
                            == match.connection_id,
                            DatabricksOptimizationRecommendationModel.job_id == match.workload_id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            for r in db_recs:
                recs.append(
                    WorkloadRecommendationItem(
                        recommendation_id=r.recommendation_id,
                        category=r.category,
                        title=r.title,
                        priority=r.priority,
                        confidence="high"
                        if r.confidence_score >= 0.8
                        else "medium"
                        if r.confidence_score >= 0.5
                        else "low",
                        summary=f"{r.problem_statement} Proposed: {r.proposed_change}",
                        evidence=r.evidence_summary,
                        implementation_guidance="; ".join(r.implementation_steps_json or [])
                        or "Review in Databricks Optimization Roadmap.",
                        risks="; ".join(r.risks_and_tradeoffs_json or [])
                        or "Review cluster/job dependencies before applying.",
                        validation_steps="; ".join(r.validation_steps_json or [])
                        or "Validate next scheduled run.",
                        rollback_considerations=r.rollback_plan or "Revert job configuration.",
                        estimated_monthly_savings_usd=r.estimated_monthly_savings_usd,
                        savings_status=(
                            "estimated"
                            if r.estimated_monthly_savings_usd is not None
                            else "unavailable_missing_evidence"
                        ),
                        source=r.analysis_mode or r.source_type or "deterministic",
                    )
                )
        else:
            recs = self._build_cloud_recommendations(match)

        return NormalizedWorkloadDetail(
            summary=match,
            execution_configuration={
                "workload_type": match.workload_type,
                "workspace": match.workspace_name,
            },
            task_dependencies=[],
            execution_history={
                "status": match.execution_status,
                "avg_duration_seconds": match.avg_duration_seconds,
            },
            compute_configuration={"region": match.region},
            resource_utilization={},
            permission_findings=all_findings,
            recommendations=recs,
            evidence_provenance=[
                f"provider={match.provider}",
                f"connection_id={match.connection_id}",
                "read_only_discovery=true",
            ],
        )

    async def get_workload_permissions(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        tenant_id: str,
        workload_id_or_key: str,
    ) -> WorkloadPermissionsResponse | None:
        all_resp = await self.list_workloads(db, owner_key=owner_key, tenant_id=tenant_id)
        match = next(
            (
                w
                for w in all_resp.workloads
                if w.workload_key == workload_id_or_key or w.workload_id == workload_id_or_key
            ),
            None,
        )
        if not match:
            return None

        active_reqs = await self._load_active_requests_map(db, owner_key)
        req_map = active_reqs.get((match.connection_id, match.workload_id), {})

        if "databricks" in match.provider:
            tasks = (
                (
                    await db.execute(
                        select(DatabricksJobTaskModel).where(
                            DatabricksJobTaskModel.connection_id == match.connection_id,
                            DatabricksJobTaskModel.job_id == match.workload_id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            sources = (
                (
                    await db.execute(
                        select(DatabricksSourceRecordModel).where(
                            DatabricksSourceRecordModel.connection_id == match.connection_id,
                            DatabricksSourceRecordModel.job_id == match.workload_id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            runs = (
                (
                    await db.execute(
                        select(DatabricksJobRunModel)
                        .where(
                            DatabricksJobRunModel.connection_id == match.connection_id,
                            DatabricksJobRunModel.job_id == match.workload_id,
                        )
                        .limit(5)
                    )
                )
                .scalars()
                .all()
            )
            findings = self.permission_service.evaluate_databricks_job_permissions(
                job_id=match.workload_id,
                job_name=match.workload_name,
                workspace_id=match.workspace_id or "",
                identity_requiring_access=f"Connection:{match.workspace_name}",
                tasks=[{"task_key": t.task_key, "task_type": t.task_type} for t in tasks],
                source_records=[
                    {
                        "access_status": s.accessibility_status,
                        "source_path": s.normalized_path or s.original_path,
                        "original_path": s.original_path,
                        "source_type": s.source_type,
                        "task_key": s.task_key,
                    }
                    for s in sources
                ],
                has_execution_history=len(runs) > 0,
                history_status=match.execution_status,
                has_compute_metrics=len(tasks) > 0,
                cost_status=match.cost_attribution.availability_status,
                active_requests_by_cap=req_map,
            )
        else:
            findings = self.permission_service.evaluate_cloud_workload_permissions(
                provider=match.provider,
                connection_id=match.connection_id,
                workload_id=match.workload_id,
                workload_type=match.workload_type,
                identity_requiring_access=f"{match.provider.upper()} Read-Only Connector",
                has_metrics=False,
                has_cost=match.cost_attribution.observed_cost_usd is not None,
                metrics_restricted=False,
                cost_restricted=match.cost_attribution.observed_cost_usd is None,
                active_requests_by_cap=req_map,
            )

        avail = [
            f
            for f in findings
            if f.availability_status == PermissionAvailabilityStatus.ACCESS_GRANTED
        ]
        restr = [
            f
            for f in findings
            if f.availability_status
            in (
                PermissionAvailabilityStatus.ACCESS_DENIED,
                PermissionAvailabilityStatus.AUTHENTICATION_REQUIRED,
            )
        ]
        unsup = [
            f
            for f in findings
            if f.availability_status == PermissionAvailabilityStatus.SOURCE_TYPE_UNSUPPORTED
        ]
        unavail = [f for f in findings if f not in avail and f not in restr and f not in unsup]

        owner = match.owner_summary or self.owner_service.resolve_owner(
            workload_id=match.workload_id, provider=match.provider
        )
        summary_msg = (
            "All inspected analysis capabilities are available."
            if not restr
            else f"{len(restr)} capability area(s) require additional read-only permissions."
        )

        return WorkloadPermissionsResponse(
            workload_key=match.workload_key,
            workload_id=match.workload_id,
            workload_name=match.workload_name,
            provider=match.provider,
            last_checked_at=datetime.now(UTC),
            available_capabilities=avail,
            restricted_capabilities=restr,
            unavailable_capabilities=unavail,
            unsupported_capabilities=unsup,
            owner_resolution=owner,
            overall_status=match.access_status_summary,
            user_summary_message=summary_msg,
        )
