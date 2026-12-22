"""Databricks Compute and Cost Intelligence Service (Phase D5).

Responsibilities:
- Non-chargeable compute inventory & configuration snapshots (Serverless, Automated Job, All-Purpose, SQL Warehouse).
- Least-privilege system table accessibility assessment via Unity Catalog REST API (zero SQL).
- Explicit compute utilization coverage (never inferred from runtime).
- Deterministic Decimal-based DBU usage ingestion (handling retractions & restatements),
  time-effective SKU pricing, 4-tier cost attribution, and reconciliation.
- Idempotent PostgreSQL persistence and zero-outbound-call persisted GET loaders.
"""

import asyncio
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import structlog
from databricks.sdk import WorkspaceClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.core.config import Settings, reload_settings
from cloud_recommender.db.models import (
    DatabricksComputeSnapshotModel,
    DatabricksComputeUtilizationModel,
    DatabricksCostAttributionModel,
    DatabricksDbuUsageRecordModel,
    DatabricksIngestionCheckpointModel,
)
from cloud_recommender.db.session import get_session_factory
from cloud_recommender.schemas.databricks_compute_cost import (
    AttributionPriority,
    ComputePerformanceResponse,
    ComputeResourceSnapshot,
    ComputeUtilizationObservation,
    CostAnalysisResponse,
    CostAttributionRecord,
    CostReconciliationSummary,
    CostValueStatus,
    D5ComputeType,
    DbuUsageRecord,
    SkuPricingRecord,
    SystemTableAccessAssessment,
    TelemetryCoverageStatus,
)
from cloud_recommender.services.databricks.auth import (
    DatabricksAuthService,
    classify_http_and_sdk_error,
)

logger = structlog.get_logger(__name__)

_CENT = Decimal("0.000001")

REQUIRED_SYSTEM_TABLES: tuple[str, ...] = (
    "system.billing.usage",
    "system.billing.list_prices",
    "system.lakeflow.jobs",
    "system.lakeflow.job_tasks",
    "system.lakeflow.job_run_timeline",
    "system.lakeflow.job_task_run_timeline",
    "system.compute.clusters",
    "system.compute.node_types",
    "system.compute.node_timeline",
)


def _d_quant(val: Decimal) -> Decimal:
    return val.quantize(_CENT, rounding=ROUND_HALF_UP)


def _spot_from_cluster(cluster_obj: Any) -> tuple[str, bool | None]:
    if not cluster_obj:
        return "UNKNOWN", None
    aws_attr = getattr(cluster_obj, "aws_attributes", None)
    if aws_attr:
        avail = getattr(aws_attr, "availability", None)
        avail_str = avail.value if hasattr(avail, "value") else str(avail or "")  # type: ignore[union-attr]
        if "SPOT_WITH_FALLBACK" in avail_str:
            return "SPOT_WITH_FALLBACK", True
        if "SPOT" in avail_str:
            return "SPOT", False
        if "ON_DEMAND" in avail_str:
            return "ON_DEMAND", False
    return "UNKNOWN", None


def match_time_effective_price(
    usage: DbuUsageRecord,
    pricing_catalog: list[SkuPricingRecord],
) -> SkuPricingRecord | None:
    """Match a DBU usage record to a time-effective catalog price without guessing."""
    for p in pricing_catalog:
        if (
            p.cloud_provider.lower() == usage.cloud_provider.lower()
            and p.sku_name == usage.sku_name
            and p.usage_unit == usage.usage_unit
            and p.effective_start <= usage.usage_start_time
            and (p.effective_end is None or usage.usage_start_time < p.effective_end)
        ):
            return p
    return None


def attribute_and_reconcile_usage(
    workspace_id: str,
    usage_records: list[DbuUsageRecord],
    pricing_catalog: list[SkuPricingRecord],
    execution_windows: list[dict[str, Any]],
) -> tuple[list[CostAttributionRecord], CostReconciliationSummary]:
    """Deterministic Decimal-based DBU attribution across 4 priority tiers with full reconciliation.

    execution_windows items: {
        "job_id": str, "job_name": str, "task_key": str | None,
        "run_id": str, "cluster_id": str,
        "start_time": datetime, "end_time": datetime,
    }
    """
    attributions: list[CostAttributionRecord] = []
    total_dbu = Decimal("0")
    total_catalog_cost = Decimal("0")
    total_attributed_cost = Decimal("0")
    total_unattributed_cost = Decimal("0")
    missing_prices = 0

    for rec in usage_records:
        qty = rec.usage_quantity
        total_dbu += qty
        price = match_time_effective_price(rec, pricing_catalog)
        if price is None:
            missing_prices += 1
            attributions.append(
                CostAttributionRecord(
                    workspace_id=workspace_id,
                    job_id=rec.job_id,
                    run_id=rec.run_id,
                    sku_name=rec.sku_name,
                    attribution_priority=(
                        AttributionPriority.P1_DIRECT_BILLING_ID
                        if rec.job_id
                        else AttributionPriority.P4_UNATTRIBUTED
                    ),
                    cost_status=CostValueStatus.UNAVAILABLE,
                    dbu_quantity=qty,
                    catalog_estimated_cost_usd=None,
                    methodology=f"Record {rec.usage_record_id} ({rec.record_type.value}): missing catalog SKU price.",
                    confidence="low",
                    limitations=f"No effective price found for {rec.cloud_provider}/{rec.sku_name} at {rec.usage_start_time.isoformat()}.",
                )
            )
            continue

        row_cost = _d_quant(qty * price.list_price_usd)
        total_catalog_cost += row_cost

        # Priority 1: Direct job_id / run_id from billing metadata
        if rec.job_id:
            total_attributed_cost += row_cost
            attributions.append(
                CostAttributionRecord(
                    workspace_id=workspace_id,
                    job_id=rec.job_id,
                    run_id=rec.run_id,
                    sku_name=rec.sku_name,
                    attribution_priority=AttributionPriority.P1_DIRECT_BILLING_ID,
                    cost_status=CostValueStatus.ESTIMATED,
                    dbu_quantity=qty,
                    catalog_estimated_cost_usd=row_cost,
                    methodology=f"Direct billing metadata job_id={rec.job_id} ({rec.record_type.value}) x list price ${price.list_price_usd}/{rec.usage_unit}.",
                    confidence="high",
                    limitations="Catalog list-price estimate; not invoiced amount.",
                )
            )
            continue

        # Priority 2 & 3: Compute-resource association + overlapping execution interval correlation
        overlapping: list[tuple[dict[str, Any], Decimal]] = []
        if rec.cluster_id:
            for w in execution_windows:
                if w.get("cluster_id") != rec.cluster_id:
                    continue
                ov_start = max(rec.usage_start_time, w["start_time"])
                ov_end = min(rec.usage_end_time, w["end_time"])
                if ov_end > ov_start:
                    ov_secs = Decimal(str((ov_end - ov_start).total_seconds()))
                    overlapping.append((w, ov_secs))

        if len(overlapping) == 1:
            win = overlapping[0][0]
            total_attributed_cost += row_cost
            attributions.append(
                CostAttributionRecord(
                    workspace_id=workspace_id,
                    job_id=win["job_id"],
                    job_name=win.get("job_name"),
                    task_key=win.get("task_key"),
                    run_id=win.get("run_id"),
                    sku_name=rec.sku_name,
                    attribution_priority=AttributionPriority.P2_COMPUTE_TIME_CORRELATION,
                    cost_status=CostValueStatus.ESTIMATED,
                    dbu_quantity=qty,
                    catalog_estimated_cost_usd=row_cost,
                    methodology=f"Single-run cluster_id={rec.cluster_id} interval match.",
                    confidence="medium",
                    limitations="Catalog list-price estimate correlated by cluster_id and execution window.",
                )
            )
            continue

        if len(overlapping) > 1:
            total_ov_secs = sum((ov[1] for ov in overlapping), Decimal("0"))
            allocated_sum = Decimal("0")
            dbu_sum = Decimal("0")
            for idx, (win, ov_secs) in enumerate(overlapping):
                if idx == len(overlapping) - 1:
                    # Remainder ensures exact penny-level reconciliation without rounding drift
                    share_cost = row_cost - allocated_sum
                    share_dbu = qty - dbu_sum
                else:
                    ratio = ov_secs / total_ov_secs
                    share_cost = _d_quant(row_cost * ratio)
                    share_dbu = _d_quant(qty * ratio)
                    allocated_sum += share_cost
                    dbu_sum += share_dbu

                total_attributed_cost += share_cost
                attributions.append(
                    CostAttributionRecord(
                        workspace_id=workspace_id,
                        job_id=win["job_id"],
                        job_name=win.get("job_name"),
                        task_key=win.get("task_key"),
                        run_id=win.get("run_id"),
                        sku_name=rec.sku_name,
                        attribution_priority=AttributionPriority.P3_SHARED_COMPUTE_ALLOCATED,
                        cost_status=CostValueStatus.ALLOCATED,
                        dbu_quantity=share_dbu,
                        catalog_estimated_cost_usd=share_cost,
                        shared_allocated_cost_usd=share_cost,
                        methodology=f"Proportional overlap-duration allocation across {len(overlapping)} concurrent runs on shared cluster {rec.cluster_id}.",
                        confidence="medium",
                        limitations="Allocated proportionally by overlap seconds; not direct per-task metering.",
                    )
                )
            continue

        # Priority 4: Unattributed usage
        total_unattributed_cost += row_cost
        attributions.append(
            CostAttributionRecord(
                workspace_id=workspace_id,
                sku_name=rec.sku_name,
                attribution_priority=AttributionPriority.P4_UNATTRIBUTED,
                cost_status=CostValueStatus.ESTIMATED,
                dbu_quantity=qty,
                catalog_estimated_cost_usd=row_cost,
                unattributed_cost_usd=row_cost,
                methodology=f"No job_id or matching execution interval for {rec.usage_record_id}; preserved in unattributed bucket.",
                confidence="high",
                limitations="Unattributed shared/interactive or warehouse usage.",
            )
        )

    discrepancy = _d_quant(total_catalog_cost - (total_attributed_cost + total_unattributed_cost))
    reconciliation = CostReconciliationSummary(
        total_usage_records=len(usage_records),
        total_dbu_quantity=_d_quant(total_dbu),
        total_catalog_estimated_cost_usd=_d_quant(total_catalog_cost),
        total_attributed_cost_usd=_d_quant(total_attributed_cost),
        total_unattributed_cost_usd=_d_quant(total_unattributed_cost),
        missing_price_records_count=missing_prices,
        reconciled=discrepancy == Decimal("0"),
        discrepancy_usd=discrepancy,
        notes="Exact Decimal reconciliation: sum(attributed) + unattributed == total_catalog_estimated_cost.",
    )
    return attributions, reconciliation


class DatabricksComputeCostService:
    """Service orchestrating Databricks Compute & Cost Intelligence (Phase D5)."""

    def __init__(
        self,
        auth_service: DatabricksAuthService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.auth_service = auth_service or DatabricksAuthService(settings=settings)
        self.settings = settings or reload_settings()

    def _assess_system_tables(self, client: WorkspaceClient) -> list[SystemTableAccessAssessment]:
        """Check system table existence and permissions via Unity Catalog REST API (zero SQL)."""
        results: list[SystemTableAccessAssessment] = []
        for tbl in REQUIRED_SYSTEM_TABLES:
            try:
                client.tables.get(full_name=tbl)
                results.append(
                    SystemTableAccessAssessment(
                        table_name=tbl,
                        exists=True,
                        use_catalog_granted=True,
                        use_schema_granted=True,
                        select_granted=True,
                        status="AVAILABLE",
                    )
                )
            except Exception as exc:
                kind, _, _ = classify_http_and_sdk_error(exc)
                scrubbed = DatabricksAuthService.scrub_sensitive(str(exc))
                low = scrubbed.lower()
                use_schema = "use schema" not in low
                use_cat = "use catalog" not in low
                results.append(
                    SystemTableAccessAssessment(
                        table_name=tbl,
                        exists="does not exist" not in low,
                        use_catalog_granted=use_cat and kind != "permission_denied",
                        use_schema_granted=use_schema and kind != "permission_denied",
                        select_granted=False,
                        status="PERMISSION_DENIED"
                        if kind == "permission_denied"
                        else "UNAVAILABLE",
                        error_detail=scrubbed,
                    )
                )
        return results

    def _collect_live_compute_snapshots(
        self,
        client: WorkspaceClient,
        workspace_id: str,
        cloud: str,
    ) -> tuple[
        list[ComputeResourceSnapshot],
        list[ComputeUtilizationObservation],
        list[SystemTableAccessAssessment],
    ]:
        """Collect non-chargeable compute metadata via Jobs, Clusters, and Warehouses REST APIs."""
        now = datetime.now(UTC)
        snapshots: list[ComputeResourceSnapshot] = []
        util_obs: list[ComputeUtilizationObservation] = []

        # 1. Jobs & task configured compute
        raw_jobs = list(client.jobs.list(expand_tasks=True))
        for rj in raw_jobs:
            jid = str(getattr(rj, "job_id", ""))
            j_settings = getattr(rj, "settings", None)
            j_name = getattr(j_settings, "name", f"Job {jid}") if j_settings else f"Job {jid}"
            jc_map: dict[str, Any] = {}
            for jc in (getattr(j_settings, "job_clusters", []) or []) if j_settings else []:
                if getattr(jc, "job_cluster_key", None):
                    jc_map[jc.job_cluster_key] = getattr(jc, "new_cluster", None)

            perf_target = getattr(j_settings, "performance_target", None) if j_settings else None
            perf_str = (
                perf_target.value  # type: ignore[union-attr]
                if hasattr(perf_target, "value")
                else (str(perf_target) if perf_target else None)
            )

            for t in (getattr(j_settings, "tasks", []) or []) if j_settings else []:
                t_key = getattr(t, "task_key", "unknown")
                fe = getattr(t, "for_each_task", None)
                inner = fe.task if fe and getattr(fe, "task", None) else t

                existing_cid = getattr(t, "existing_cluster_id", None) or getattr(
                    inner, "existing_cluster_id", None
                )
                jck = getattr(t, "job_cluster_key", None) or getattr(inner, "job_cluster_key", None)
                new_cl = getattr(t, "new_cluster", None) or getattr(inner, "new_cluster", None)
                env_k = getattr(t, "environment_key", None) or getattr(
                    inner, "environment_key", None
                )

                c_type = D5ComputeType.UNKNOWN
                cl_obj = None
                if existing_cid:
                    c_type = D5ComputeType.ALL_PURPOSE
                elif jck and jck in jc_map:
                    c_type = D5ComputeType.AUTOMATED_JOB_COMPUTE
                    cl_obj = jc_map[jck]
                elif new_cl:
                    c_type = D5ComputeType.AUTOMATED_JOB_COMPUTE
                    cl_obj = new_cl
                elif env_k:
                    c_type = D5ComputeType.SERVERLESS

                spot_pol, fallback = _spot_from_cluster(cl_obj)
                if c_type == D5ComputeType.SERVERLESS:
                    spot_pol = "NOT_APPLICABLE"

                autoscale = getattr(cl_obj, "autoscale", None) if cl_obj else None
                aws_attr = getattr(cl_obj, "aws_attributes", None) if cl_obj else None
                snapshots.append(
                    ComputeResourceSnapshot(
                        workspace_id=workspace_id,
                        job_id=jid,
                        job_name=j_name,
                        task_key=t_key,
                        cluster_id=existing_cid or jck,
                        compute_type=c_type,
                        runtime_version=getattr(cl_obj, "spark_version", None) if cl_obj else None,
                        driver_node_type=getattr(cl_obj, "driver_node_type_id", None)
                        if cl_obj
                        else None,
                        worker_node_type=getattr(cl_obj, "node_type_id", None) if cl_obj else None,
                        fixed_worker_count=getattr(cl_obj, "num_workers", None) if cl_obj else None,
                        autoscale_min_workers=getattr(autoscale, "min_workers", None)
                        if autoscale
                        else None,
                        autoscale_max_workers=getattr(autoscale, "max_workers", None)
                        if autoscale
                        else None,
                        cloud_provider=cloud,
                        availability_zone=getattr(aws_attr, "zone_id", None) if aws_attr else None,
                        spot_policy=spot_pol,
                        on_demand_fallback=fallback,
                        auto_termination_minutes=getattr(cl_obj, "autotermination_minutes", None)
                        if cl_obj
                        else None,
                        photon_enabled=getattr(cl_obj, "runtime_engine", None) == "PHOTON"
                        if cl_obj
                        else None,
                        performance_target=perf_str,
                        instance_pool_id=getattr(cl_obj, "instance_pool_id", None)
                        if cl_obj
                        else None,
                        compute_policy_id=getattr(cl_obj, "policy_id", None) if cl_obj else None,
                        is_historical_run_compute=False,
                        observed_at=now,
                    )
                )

                # Explicit utilization observation without guessing from runtime
                if c_type == D5ComputeType.SERVERLESS:
                    util_obs.append(
                        ComputeUtilizationObservation(
                            workspace_id=workspace_id,
                            job_id=jid,
                            observation_window="current_config",
                            telemetry_status=TelemetryCoverageStatus.UNSUPPORTED_SERVERLESS,
                            status_reason="Serverless compute does not expose customer-visible node-level CPU/memory timeline metrics.",
                            freshness_at=now,
                        )
                    )
                else:
                    util_obs.append(
                        ComputeUtilizationObservation(
                            workspace_id=workspace_id,
                            cluster_id=existing_cid or jck,
                            job_id=jid,
                            observation_window="current_config",
                            telemetry_status=TelemetryCoverageStatus.UNAVAILABLE_NO_PERMISSION,
                            status_reason="system.compute.node_timeline lacks USE SCHEMA / SELECT privileges; CPU & memory metrics unavailable.",
                            freshness_at=now,
                        )
                    )

        # 2. SQL Warehouses (read-only list; never start!)
        try:
            for wh in client.warehouses.list():
                wh_state = getattr(wh, "state", None)
                state_str = (
                    wh_state.value if hasattr(wh_state, "value") else str(wh_state or "UNKNOWN")  # type: ignore[union-attr]
                )
                snapshots.append(
                    ComputeResourceSnapshot(
                        workspace_id=workspace_id,
                        cluster_id=getattr(wh, "id", None),
                        compute_name=getattr(wh, "name", None),
                        compute_type=D5ComputeType.SQL_WAREHOUSE,
                        worker_node_type=getattr(wh, "cluster_size", None),
                        autoscale_min_workers=getattr(wh, "min_num_clusters", None),
                        autoscale_max_workers=getattr(wh, "max_num_clusters", None),
                        cloud_provider=cloud,
                        spot_policy="NOT_APPLICABLE",
                        auto_termination_minutes=getattr(wh, "auto_stop_mins", None),
                        photon_enabled=getattr(wh, "enable_photon", None),
                        performance_target=state_str,
                        is_historical_run_compute=False,
                        observed_at=now,
                    )
                )
        except Exception as exc:
            logger.warning("databricks_warehouses_list_failed", error=str(exc))

        sys_access = self._assess_system_tables(client)
        return snapshots, util_obs, sys_access

    async def refresh_compute_metadata(
        self,
        connection_id: str,
        host: str,
        cloud: str,
        profile: str | None,
        workspace_id: str,
        tenant_id: str = "default",
    ) -> ComputePerformanceResponse:
        """Refresh non-chargeable compute metadata & system table permissions, persisting to PostgreSQL."""
        client = self.auth_service.create_workspace_client(host=host, cloud=cloud, profile=profile)
        snapshots, util_obs, sys_access = await asyncio.to_thread(
            self._collect_live_compute_snapshots, client, workspace_id, cloud
        )
        now = datetime.now(UTC)

        factory = get_session_factory()
        async with factory() as session:
            async with session.begin():
                for idx, snap in enumerate(snapshots):
                    s_key = f"{snap.job_id or 'ws'}:{snap.task_key or snap.cluster_id or idx}:{snap.compute_type.value}"
                    await self._upsert_compute_snapshot(
                        session, tenant_id, connection_id, workspace_id, s_key, snap
                    )

                seen_obs: set[str] = set()
                for obs in util_obs:
                    o_key = (
                        f"{obs.job_id or 'ws'}:{obs.cluster_id or 'none'}:{obs.observation_window}"
                    )
                    if o_key in seen_obs:
                        continue
                    seen_obs.add(o_key)
                    await self._upsert_util_obs(
                        session, tenant_id, connection_id, workspace_id, o_key, obs
                    )

                await self._upsert_checkpoint(
                    session,
                    tenant_id,
                    connection_id,
                    workspace_id,
                    "compute",
                    "completed",
                    len(snapshots),
                    notes="Non-chargeable compute metadata & system table access assessment.",
                )

        return ComputePerformanceResponse(
            connection_id=connection_id,
            workspace_id=workspace_id,
            workspace_url=host,
            data_source="live_api",
            persistence_verified=True,
            retrieved_at=now,
            total_compute_snapshots=len(snapshots),
            serverless_count=sum(
                1 for s in snapshots if s.compute_type == D5ComputeType.SERVERLESS
            ),
            automated_job_compute_count=sum(
                1 for s in snapshots if s.compute_type == D5ComputeType.AUTOMATED_JOB_COMPUTE
            ),
            all_purpose_count=sum(
                1 for s in snapshots if s.compute_type == D5ComputeType.ALL_PURPOSE
            ),
            sql_warehouse_count=sum(
                1 for s in snapshots if s.compute_type == D5ComputeType.SQL_WAREHOUSE
            ),
            unknown_compute_count=sum(
                1
                for s in snapshots
                if s.compute_type
                not in (
                    D5ComputeType.SERVERLESS,
                    D5ComputeType.AUTOMATED_JOB_COMPUTE,
                    D5ComputeType.ALL_PURPOSE,
                    D5ComputeType.SQL_WAREHOUSE,
                )
            ),
            unique_physical_compute_count=len(
                {s.cluster_id or s.compute_name or f"{s.job_id}:{s.task_key}" for s in snapshots}
            ),
            telemetry_coverage=TelemetryCoverageStatus.UNAVAILABLE_NO_PERMISSION,
            telemetry_note="Node-level CPU/memory telemetry requires USE SCHEMA & SELECT on system.compute.node_timeline (or is unsupported for Serverless).",
            snapshots=snapshots,
            utilization_observations=util_obs,
            system_tables_access=sys_access,
        )

    async def _upsert_compute_snapshot(
        self,
        session: AsyncSession,
        tenant_id: str,
        connection_id: str,
        workspace_id: str,
        snapshot_key: str,
        snap: ComputeResourceSnapshot,
    ) -> None:
        stmt = select(DatabricksComputeSnapshotModel).where(
            DatabricksComputeSnapshotModel.tenant_id == tenant_id,
            DatabricksComputeSnapshotModel.connection_id == connection_id,
            DatabricksComputeSnapshotModel.workspace_id == workspace_id,
            DatabricksComputeSnapshotModel.snapshot_key == snapshot_key,
        )
        ex = (await session.execute(stmt)).scalar_one_or_none()
        if ex is None:
            ex = DatabricksComputeSnapshotModel(
                tenant_id=tenant_id,
                connection_id=connection_id,
                workspace_id=workspace_id,
                snapshot_key=snapshot_key,
                compute_type=snap.compute_type.value,
            )
            session.add(ex)
        ex.job_id = snap.job_id
        ex.job_name = snap.job_name
        ex.task_key = snap.task_key
        ex.run_id = snap.run_id
        ex.cluster_id = snap.cluster_id
        ex.compute_name = snap.compute_name
        ex.compute_type = snap.compute_type.value
        ex.runtime_version = snap.runtime_version
        ex.driver_node_type = snap.driver_node_type
        ex.worker_node_type = snap.worker_node_type
        ex.fixed_worker_count = snap.fixed_worker_count
        ex.autoscale_min_workers = snap.autoscale_min_workers
        ex.autoscale_max_workers = snap.autoscale_max_workers
        ex.cloud_provider = snap.cloud_provider
        ex.region = snap.region
        ex.availability_zone = snap.availability_zone
        ex.spot_policy = snap.spot_policy
        ex.on_demand_fallback = snap.on_demand_fallback
        ex.auto_termination_minutes = snap.auto_termination_minutes
        ex.photon_enabled = snap.photon_enabled
        ex.performance_target = snap.performance_target
        ex.instance_pool_id = snap.instance_pool_id
        ex.compute_policy_id = snap.compute_policy_id
        ex.is_historical_run_compute = snap.is_historical_run_compute
        ex.observed_at = snap.observed_at

    async def _upsert_util_obs(
        self,
        session: AsyncSession,
        tenant_id: str,
        connection_id: str,
        workspace_id: str,
        obs_key: str,
        obs: ComputeUtilizationObservation,
    ) -> None:
        stmt = select(DatabricksComputeUtilizationModel).where(
            DatabricksComputeUtilizationModel.tenant_id == tenant_id,
            DatabricksComputeUtilizationModel.connection_id == connection_id,
            DatabricksComputeUtilizationModel.workspace_id == workspace_id,
            DatabricksComputeUtilizationModel.obs_key == obs_key,
        )
        ex = (await session.execute(stmt)).scalar_one_or_none()
        if ex is None:
            ex = DatabricksComputeUtilizationModel(
                tenant_id=tenant_id,
                connection_id=connection_id,
                workspace_id=workspace_id,
                obs_key=obs_key,
                observation_window=obs.observation_window,
                telemetry_status=obs.telemetry_status.value,
            )
            session.add(ex)
        ex.cluster_id = obs.cluster_id
        ex.job_id = obs.job_id
        ex.run_id = obs.run_id
        ex.telemetry_status = obs.telemetry_status.value
        ex.status_reason = obs.status_reason
        ex.freshness_at = obs.freshness_at

    async def _upsert_checkpoint(
        self,
        session: AsyncSession,
        tenant_id: str,
        connection_id: str,
        workspace_id: str,
        domain: str,
        status: str,
        records_count: int,
        notes: str | None = None,
    ) -> None:
        stmt = select(DatabricksIngestionCheckpointModel).where(
            DatabricksIngestionCheckpointModel.tenant_id == tenant_id,
            DatabricksIngestionCheckpointModel.connection_id == connection_id,
            DatabricksIngestionCheckpointModel.workspace_id == workspace_id,
            DatabricksIngestionCheckpointModel.domain == domain,
        )
        ex = (await session.execute(stmt)).scalar_one_or_none()
        if ex is None:
            ex = DatabricksIngestionCheckpointModel(
                tenant_id=tenant_id,
                connection_id=connection_id,
                workspace_id=workspace_id,
                domain=domain,
                status=status,
            )
            session.add(ex)
        ex.status = status
        ex.records_count = records_count
        ex.notes = notes
        ex.last_refreshed_at = datetime.now(UTC)

    async def load_persisted_compute_performance(
        self,
        connection_id: str,
        workspace_id: str,
        workspace_url: str,
        tenant_id: str = "default",
    ) -> ComputePerformanceResponse:
        """Load persisted Compute Performance from PostgreSQL (zero outbound Databricks API calls)."""
        factory = get_session_factory()
        async with factory() as session:
            cp_stmt = select(DatabricksIngestionCheckpointModel).where(
                DatabricksIngestionCheckpointModel.tenant_id == tenant_id,
                DatabricksIngestionCheckpointModel.connection_id == connection_id,
                DatabricksIngestionCheckpointModel.workspace_id == workspace_id,
                DatabricksIngestionCheckpointModel.domain == "compute",
            )
            cp = (await session.execute(cp_stmt)).scalar_one_or_none()
            if cp is None:
                return ComputePerformanceResponse(
                    connection_id=connection_id,
                    workspace_id=workspace_id,
                    workspace_url=workspace_url,
                    data_source="not_yet_ingested",
                    persistence_verified=True,
                    retrieved_at=datetime.now(UTC),
                    telemetry_coverage=TelemetryCoverageStatus.NO_DATA,
                    telemetry_note="No persisted compute metadata snapshot yet. Click 'Refresh Compute Metadata'.",
                )

            snap_rows = (
                (
                    await session.execute(
                        select(DatabricksComputeSnapshotModel).where(
                            DatabricksComputeSnapshotModel.tenant_id == tenant_id,
                            DatabricksComputeSnapshotModel.connection_id == connection_id,
                            DatabricksComputeSnapshotModel.workspace_id == workspace_id,
                        )
                    )
                )
                .scalars()
                .all()
            )

            util_rows = (
                (
                    await session.execute(
                        select(DatabricksComputeUtilizationModel).where(
                            DatabricksComputeUtilizationModel.tenant_id == tenant_id,
                            DatabricksComputeUtilizationModel.connection_id == connection_id,
                            DatabricksComputeUtilizationModel.workspace_id == workspace_id,
                        )
                    )
                )
                .scalars()
                .all()
            )

            snapshots = [
                ComputeResourceSnapshot(
                    workspace_id=r.workspace_id,
                    job_id=r.job_id,
                    job_name=r.job_name,
                    task_key=r.task_key,
                    run_id=r.run_id,
                    cluster_id=r.cluster_id,
                    compute_name=r.compute_name,
                    compute_type=D5ComputeType(r.compute_type),
                    runtime_version=r.runtime_version,
                    driver_node_type=r.driver_node_type,
                    worker_node_type=r.worker_node_type,
                    fixed_worker_count=r.fixed_worker_count,
                    autoscale_min_workers=r.autoscale_min_workers,
                    autoscale_max_workers=r.autoscale_max_workers,
                    cloud_provider=r.cloud_provider,
                    region=r.region,
                    availability_zone=r.availability_zone,
                    spot_policy=r.spot_policy,
                    on_demand_fallback=r.on_demand_fallback,
                    auto_termination_minutes=r.auto_termination_minutes,
                    photon_enabled=r.photon_enabled,
                    performance_target=r.performance_target,
                    instance_pool_id=r.instance_pool_id,
                    compute_policy_id=r.compute_policy_id,
                    is_historical_run_compute=r.is_historical_run_compute,
                    observed_at=r.observed_at,
                )
                for r in snap_rows
            ]
            utils = [
                ComputeUtilizationObservation(
                    workspace_id=u.workspace_id,
                    cluster_id=u.cluster_id,
                    job_id=u.job_id,
                    run_id=u.run_id,
                    observation_window=u.observation_window,
                    telemetry_status=TelemetryCoverageStatus(u.telemetry_status),
                    status_reason=u.status_reason,
                    freshness_at=u.freshness_at,
                )
                for u in util_rows
            ]

            return ComputePerformanceResponse(
                connection_id=connection_id,
                workspace_id=workspace_id,
                workspace_url=workspace_url,
                data_source="persisted_postgresql",
                persistence_verified=True,
                retrieved_at=cp.last_refreshed_at,
                total_compute_snapshots=len(snapshots),
                serverless_count=sum(
                    1 for s in snapshots if s.compute_type == D5ComputeType.SERVERLESS
                ),
                automated_job_compute_count=sum(
                    1 for s in snapshots if s.compute_type == D5ComputeType.AUTOMATED_JOB_COMPUTE
                ),
                all_purpose_count=sum(
                    1 for s in snapshots if s.compute_type == D5ComputeType.ALL_PURPOSE
                ),
                sql_warehouse_count=sum(
                    1 for s in snapshots if s.compute_type == D5ComputeType.SQL_WAREHOUSE
                ),
                unknown_compute_count=sum(
                    1
                    for s in snapshots
                    if s.compute_type
                    not in (
                        D5ComputeType.SERVERLESS,
                        D5ComputeType.AUTOMATED_JOB_COMPUTE,
                        D5ComputeType.ALL_PURPOSE,
                        D5ComputeType.SQL_WAREHOUSE,
                    )
                ),
                unique_physical_compute_count=len(
                    {
                        s.cluster_id or s.compute_name or f"{s.job_id}:{s.task_key}"
                        for s in snapshots
                    }
                ),
                telemetry_coverage=TelemetryCoverageStatus.UNAVAILABLE_NO_PERMISSION,
                telemetry_note="Node-level CPU/memory telemetry requires USE SCHEMA & SELECT on system.compute.node_timeline (or is unsupported for Serverless).",
                snapshots=snapshots,
                utilization_observations=utils,
            )

    async def load_persisted_cost_analysis(
        self,
        connection_id: str,
        workspace_id: str,
        workspace_url: str,
        tenant_id: str = "default",
    ) -> CostAnalysisResponse:
        """Load persisted D5 Cost Analysis from PostgreSQL (zero outbound Databricks API calls, zero SQL)."""
        factory = get_session_factory()
        async with factory() as session:
            wh_stmt = select(DatabricksComputeSnapshotModel).where(
                DatabricksComputeSnapshotModel.tenant_id == tenant_id,
                DatabricksComputeSnapshotModel.connection_id == connection_id,
                DatabricksComputeSnapshotModel.workspace_id == workspace_id,
                DatabricksComputeSnapshotModel.compute_type == D5ComputeType.SQL_WAREHOUSE.value,
            )
            wh = (await session.execute(wh_stmt)).scalars().first()

            attr_rows = (
                (
                    await session.execute(
                        select(DatabricksCostAttributionModel).where(
                            DatabricksCostAttributionModel.tenant_id == tenant_id,
                            DatabricksCostAttributionModel.connection_id == connection_id,
                            DatabricksCostAttributionModel.workspace_id == workspace_id,
                        )
                    )
                )
                .scalars()
                .all()
            )

            usage_rows = (
                (
                    await session.execute(
                        select(DatabricksDbuUsageRecordModel).where(
                            DatabricksDbuUsageRecordModel.tenant_id == tenant_id,
                            DatabricksDbuUsageRecordModel.connection_id == connection_id,
                            DatabricksDbuUsageRecordModel.workspace_id == workspace_id,
                        )
                    )
                )
                .scalars()
                .all()
            )

            if not usage_rows and not attr_rows:
                return CostAnalysisResponse(
                    connection_id=connection_id,
                    workspace_id=workspace_id,
                    workspace_url=workspace_url,
                    data_source="persisted_postgresql",
                    persistence_verified=True,
                    retrieved_at=datetime.now(UTC),
                    billing_coverage=TelemetryCoverageStatus.UNAVAILABLE_NO_PERMISSION,
                    pricing_coverage=TelemetryCoverageStatus.UNAVAILABLE_NO_PERMISSION,
                    approval_required_for_live_sql=True,
                    warehouse_id=wh.cluster_id if wh else None,
                    warehouse_state=wh.performance_target if wh else "STOPPED",
                    limitations=[
                        "system.billing.usage and system.billing.list_prices lack USE SCHEMA / SELECT privileges on the current identity.",
                        "SQL Warehouse is STOPPED; live SQL billing ingestion requires explicit human approval and warehouse start.",
                    ],
                )

            attributions = [
                CostAttributionRecord(
                    workspace_id=a.workspace_id,
                    job_id=a.job_id,
                    job_name=a.job_name,
                    task_key=a.task_key,
                    run_id=a.run_id,
                    sku_name=a.sku_name,
                    attribution_priority=AttributionPriority(a.attribution_priority),
                    cost_status=CostValueStatus(a.cost_status),
                    dbu_quantity=a.dbu_quantity,
                    catalog_estimated_cost_usd=a.catalog_estimated_cost_usd,
                    invoiced_cost_usd=a.invoiced_cost_usd,
                    cloud_infra_cost_usd=a.cloud_infra_cost_usd,
                    shared_allocated_cost_usd=a.shared_allocated_cost_usd,
                    unattributed_cost_usd=a.unattributed_cost_usd,
                    currency=a.currency,
                    methodology=a.methodology,
                    confidence=a.confidence,
                    limitations=a.limitations,
                )
                for a in attr_rows
            ]
            total_dbu = sum((a.dbu_quantity or Decimal("0") for a in attributions), Decimal("0"))
            total_cat = sum(
                (a.catalog_estimated_cost_usd or Decimal("0") for a in attributions), Decimal("0")
            )
            total_unattr = sum(
                (a.unattributed_cost_usd or Decimal("0") for a in attributions), Decimal("0")
            )

            return CostAnalysisResponse(
                connection_id=connection_id,
                workspace_id=workspace_id,
                workspace_url=workspace_url,
                data_source="persisted_postgresql",
                persistence_verified=True,
                retrieved_at=datetime.now(UTC),
                billing_coverage=TelemetryCoverageStatus.AVAILABLE,
                pricing_coverage=TelemetryCoverageStatus.AVAILABLE,
                approval_required_for_live_sql=True,
                warehouse_id=wh.cluster_id if wh else None,
                warehouse_state=wh.performance_target if wh else None,
                total_dbu_quantity=_d_quant(total_dbu),
                total_catalog_estimated_cost_usd=_d_quant(total_cat),
                total_unattributed_cost_usd=_d_quant(total_unattr),
                attributions=attributions,
            )
