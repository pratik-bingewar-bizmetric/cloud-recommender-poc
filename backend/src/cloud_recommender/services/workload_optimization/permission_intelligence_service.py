"""Reusable Permission Intelligence Service (Phase D9).

Evaluates capabilities independently using read-only evidence, distinguishes
missing source / unsupported source type / confirmed permission denial /
missing billing grants, and produces least-privilege grant instructions.
Never treats RESOURCE_DOES_NOT_EXIST alone as confirmed permission denial.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from cloud_recommender.schemas.workload_optimization import (
    PermissionAvailabilityStatus as Status,
)
from cloud_recommender.schemas.workload_optimization import (
    PermissionFindingItem,
)

# Least-privilege provider grant instructions per capability
GRANT_GUIDANCE: dict[str, dict[str, Any]] = {
    "databricks_job_metadata": {
        "required_permission": "CAN_VIEW on Databricks Job",
        "provider_permission_id": "jobs:CAN_VIEW",
        "instructions": [
            "Open the Databricks Workspace -> Workflows -> select the target job.",
            "Click Permissions -> Add the FinOps read-only service principal or group.",
            "Assign 'Can View' (least-privilege read-only; do NOT grant Can Manage Run or Is Owner).",
        ],
    },
    "databricks_notebook_source": {
        "required_permission": "CAN_READ on Job Notebook / Workspace Folder",
        "provider_permission_id": "workspace:CAN_READ",
        "instructions": [
            "Open the Databricks Workspace -> navigate to the job's notebook folder path.",
            "Click Share (Permissions) -> Add the FinOps read-only service principal or group.",
            "Assign 'Can Read' only (do NOT grant Can Run or Can Edit).",
        ],
    },
    "databricks_git_source": {
        "required_permission": "Read-only Repository / Git Folder Access",
        "provider_permission_id": "repos:CAN_READ",
        "instructions": [
            "Ensure the Databricks Git folder / Repo grants 'Can Read' to the FinOps inspection identity.",
            "If external Git inspection is desired, provide a scoped read-only repository PAT via approved backend secret config.",
        ],
    },
    "databricks_system_tables": {
        "required_permission": "USE CATALOG + USE SCHEMA + SELECT on system.billing, system.compute, system.lakeflow",
        "provider_permission_id": "unity_catalog:USE_SCHEMA,SELECT",
        "instructions": [
            "In Unity Catalog (Account/Metastore Admin), run:",
            "GRANT USE CATALOG ON CATALOG system TO `<finops_sp_or_group>`;",
            "GRANT USE SCHEMA, SELECT ON SCHEMA system.billing TO `<finops_sp_or_group>`;",
            "GRANT USE SCHEMA, SELECT ON SCHEMA system.compute TO `<finops_sp_or_group>`;",
            "GRANT USE SCHEMA, SELECT ON SCHEMA system.lakeflow TO `<finops_sp_or_group>`;",
        ],
    },
    "azure_monitoring_metrics": {
        "required_permission": "Azure Monitoring Reader (scoped to Resource Group or Subscription)",
        "provider_permission_id": "Microsoft.Insights/Metrics/Read",
        "instructions": [
            "Open Azure Portal -> Target Resource Group or Subscription -> Access control (IAM).",
            "Add role assignment -> Select 'Monitoring Reader' (do NOT grant Contributor or Owner).",
            "Assign to the FinOps Service Principal.",
        ],
    },
    "azure_cost_attribution": {
        "required_permission": "Azure Cost Management Reader",
        "provider_permission_id": "Microsoft.CostManagement/*/read",
        "instructions": [
            "Open Azure Portal -> Target Subscription -> Access control (IAM).",
            "Add role assignment -> Select 'Cost Management Reader' for the FinOps Service Principal.",
        ],
    },
    "aws_cloudwatch_metrics": {
        "required_permission": "cloudwatch:GetMetricData & cloudwatch:ListMetrics",
        "provider_permission_id": "cloudwatch:GetMetricData",
        "instructions": [
            "Attach a narrowly scoped read-only IAM policy allowing cloudwatch:GetMetricData and cloudwatch:ListMetrics on the target workload.",
            "Do NOT attach AdministratorAccess or PowerUserAccess.",
        ],
    },
    "aws_workload_source": {
        "required_permission": "Read-only S3 script / Lambda code configuration access",
        "provider_permission_id": "s3:GetObject (scoped prefix) / lambda:GetFunction",
        "instructions": [
            "Grant s3:GetObject strictly on the specific Glue/EMR script S3 prefix, or lambda:GetFunction on the target function ARN.",
        ],
    },
    "gcp_monitoring_metrics": {
        "required_permission": "roles/monitoring.viewer",
        "provider_permission_id": "monitoring.timeSeries.list",
        "instructions": [
            "In Google Cloud IAM, grant roles/monitoring.viewer on the target project to the FinOps Service Account.",
            "Do NOT grant roles/editor or roles/owner.",
        ],
    },
    "gcp_cost_attribution": {
        "required_permission": "BigQuery Billing Export Viewer (roles/bigquery.dataViewer + roles/bigquery.jobUser)",
        "provider_permission_id": "bigquery.tables.getData",
        "instructions": [
            "Ensure Cloud Billing BigQuery Export is enabled on an authorized billing dataset.",
            "Grant roles/bigquery.dataViewer on the billing export dataset and roles/bigquery.jobUser on the query project.",
        ],
    },
}


class PermissionIntelligenceService:
    """Evaluates per-capability read-only access for Databricks, Azure, AWS, and GCP workloads."""

    def evaluate_databricks_job_permissions(
        self,
        *,
        job_id: str,
        job_name: str,
        workspace_id: str,
        identity_requiring_access: str,
        tasks: list[dict[str, Any]],
        source_records: list[dict[str, Any]],
        has_execution_history: bool,
        history_status: str | None,
        has_compute_metrics: bool,
        cost_status: str | None,
        system_tables_error: str | None = None,
        active_requests_by_cap: dict[str, tuple[str, str]] | None = None,
    ) -> list[PermissionFindingItem]:
        now = datetime.now(UTC)
        active_map = active_requests_by_cap or {}
        findings: list[PermissionFindingItem] = []

        def _attach_active(item: PermissionFindingItem) -> PermissionFindingItem:
            if item.capability in active_map:
                req_id, req_status = active_map[item.capability]
                item.active_request_id = req_id
                item.active_request_status = req_status
            return item

        # 1. Workload metadata & configuration (already discovered -> ACCESS_GRANTED)
        findings.append(
            _attach_active(
                PermissionFindingItem(
                    capability="workload_metadata",
                    label="Job Metadata & Configuration",
                    availability_status=Status.ACCESS_GRANTED,
                    required_permission=GRANT_GUIDANCE["databricks_job_metadata"][
                        "required_permission"
                    ],
                    provider_permission_id=GRANT_GUIDANCE["databricks_job_metadata"][
                        "provider_permission_id"
                    ],
                    resource_scope=f"workspace:{workspace_id}/job:{job_id}",
                    identity_requiring_access=identity_requiring_access,
                    reason="Job definition and task graph retrieved via read-only Jobs API.",
                    user_message="Job metadata and task configuration are available.",
                    supporting_evidence=f"Discovered {len(tasks)} task(s) for job '{job_name}'.",
                    last_checked_at=now,
                    recommended_corrective_action="No action required.",
                    grant_instructions=[],
                    request_eligible=False,
                    is_mandatory=True,
                )
            )
        )

        # 2. Execution history
        if has_execution_history:
            hist_status = Status.ACCESS_GRANTED
            hist_msg = "Execution history is available."
            hist_reason = (
                "Recent job runs retrieved within configured read-only observation window."
            )
            hist_req = False
        elif history_status == "PERMISSION_DENIED":
            hist_status = Status.ACCESS_DENIED
            hist_msg = "Execution history access denied."
            hist_reason = "Databricks Jobs Runs API returned a permission error for this job."
            hist_req = True
        else:
            hist_status = Status.DATA_UNAVAILABLE
            hist_msg = "No visible runs returned within the verified query scope."
            hist_reason = "Job may be newly created, unscheduled, or outside retention window."
            hist_req = False

        findings.append(
            _attach_active(
                PermissionFindingItem(
                    capability="execution_history",
                    label="Execution History",
                    availability_status=hist_status,
                    required_permission="CAN_VIEW on Databricks Job",
                    provider_permission_id="jobs:runs:list",
                    resource_scope=f"workspace:{workspace_id}/job:{job_id}/runs",
                    identity_requiring_access=identity_requiring_access,
                    reason=hist_reason,
                    user_message=hist_msg,
                    supporting_evidence=f"history_status={history_status or 'observed'}",
                    last_checked_at=now,
                    recommended_corrective_action=(
                        "Grant CAN_VIEW on the job."
                        if hist_req
                        else "No permission action required."
                    ),
                    grant_instructions=GRANT_GUIDANCE["databricks_job_metadata"]["instructions"]
                    if hist_req
                    else [],
                    request_eligible=hist_req,
                    is_mandatory=False,
                )
            )
        )

        # 3. Source code / Notebook / Git / Unsupported task types
        # Distinguish ACCESS_DENIED vs SOURCE_NOT_FOUND vs SOURCE_TYPE_UNSUPPORTED vs ACCESS_GRANTED
        restricted_paths: list[str] = []
        missing_paths: list[str] = []
        unsupported_types: list[str] = []
        accessible_paths: list[str] = []
        git_paths: list[str] = []

        for src in source_records:
            st = str(src.get("access_status") or src.get("status") or "").upper()
            path = str(
                src.get("source_path")
                or src.get("original_path")
                or src.get("task_key")
                or "unknown"
            )
            src_type = str(src.get("source_type") or "").lower()
            if st in ("ACCESSIBLE", "SOURCE_ACCESSIBLE", "ACCESS_GRANTED"):
                accessible_paths.append(path)
            elif st in ("SOURCE_RESTRICTED", "PERMISSION_DENIED", "ACCESS_DENIED"):
                restricted_paths.append(path)
            elif st in ("SOURCE_NOT_FOUND", "RESOURCE_DOES_NOT_EXIST"):
                missing_paths.append(path)
            elif st in ("GIT_EXTERNAL_UNVERIFIED", "GIT_REPO"):
                git_paths.append(path)
            elif st in ("UNSUPPORTED_SOURCE_TYPE", "NO_NOTEBOOK_SOURCE"):
                unsupported_types.append(f"{path} ({src_type or 'non-notebook'})")

        for t in tasks:
            tt = str(t.get("task_type") or "").lower()
            if tt in ("python_wheel_task", "spark_jar_task", "dbt_task", "pipeline_task"):
                unsupported_types.append(f"{t.get('task_key', 'task')} ({tt})")

        if restricted_paths:
            src_status = Status.ACCESS_DENIED
            src_msg = "Source code access required."
            src_reason = f"Confirmed read restriction on {len(restricted_paths)} notebook path(s)."
            src_req = True
            guidance = GRANT_GUIDANCE["databricks_notebook_source"]["instructions"]
        elif accessible_paths and not missing_paths and not git_paths:
            src_status = Status.ACCESS_GRANTED
            src_msg = f"Source code access verified ({len(accessible_paths)} notebook(s))."
            src_reason = "All job-associated notebook sources are readable."
            src_req = False
            guidance = []
        elif git_paths:
            src_status = Status.DATA_UNAVAILABLE
            src_msg = "Git-backed source requires repository read access."
            src_reason = f"Job references Git-backed source ({', '.join(git_paths[:3])})."
            src_req = True
            guidance = GRANT_GUIDANCE["databricks_git_source"]["instructions"]
        elif missing_paths and not accessible_paths:
            # Never auto-classify RESOURCE_DOES_NOT_EXIST as confirmed permission denial!
            src_status = Status.SOURCE_NOT_FOUND
            src_msg = "Referenced source path was not found or may have moved."
            src_reason = (
                "Workspace API returned RESOURCE_DOES_NOT_EXIST for referenced path(s). "
                "Do not assume permission denial; verify whether the notebook was moved, renamed, or deleted."
            )
            src_req = False
            guidance = [
                "Verify the notebook path in the Databricks job definition; it may have been moved or deleted.",
                "If the path exists for the owner, grant CAN_READ to the FinOps inspection identity.",
            ]
        elif unsupported_types and not accessible_paths:
            src_status = Status.SOURCE_TYPE_UNSUPPORTED
            src_msg = "Task uses a non-notebook source type (e.g., wheel, JAR, or SQL/pipeline)."
            src_reason = (
                f"Source inspection is not applicable to: {', '.join(unsupported_types[:3])}."
            )
            src_req = False
            guidance = []
        elif accessible_paths:
            src_status = Status.ACCESS_GRANTED
            src_msg = f"Partial source code available ({len(accessible_paths)} readable)."
            src_reason = (
                "Some tasks use readable notebooks while others are missing or non-notebook."
            )
            src_req = False
            guidance = []
        else:
            src_status = Status.NOT_YET_VERIFIED
            src_msg = "Source availability has not been inspected for this job yet."
            src_reason = (
                "Open Source Intelligence or run Check Access to inspect job-associated sources."
            )
            src_req = False
            guidance = GRANT_GUIDANCE["databricks_notebook_source"]["instructions"]

        findings.append(
            _attach_active(
                PermissionFindingItem(
                    capability="source_code",
                    label="Notebook / Repository Source Code",
                    availability_status=src_status,
                    required_permission=GRANT_GUIDANCE["databricks_notebook_source"][
                        "required_permission"
                    ],
                    provider_permission_id=GRANT_GUIDANCE["databricks_notebook_source"][
                        "provider_permission_id"
                    ],
                    resource_scope=f"workspace:{workspace_id}/job:{job_id}/sources",
                    identity_requiring_access=identity_requiring_access,
                    reason=src_reason,
                    user_message=src_msg,
                    supporting_evidence=(
                        f"accessible={len(accessible_paths)}, restricted={len(restricted_paths)}, "
                        f"not_found={len(missing_paths)}, git={len(git_paths)}"
                    ),
                    last_checked_at=now,
                    recommended_corrective_action=(
                        "Request CAN_READ on job notebooks or Git repo."
                        if src_req
                        else "Review task source configuration."
                    ),
                    grant_instructions=guidance,
                    request_eligible=src_req,
                    is_mandatory=False,
                )
            )
        )

        # 4. Compute metrics
        findings.append(
            _attach_active(
                PermissionFindingItem(
                    capability="compute_metrics",
                    label="Compute Performance & Cluster Configuration",
                    availability_status=Status.ACCESS_GRANTED
                    if has_compute_metrics
                    else Status.DATA_UNAVAILABLE,
                    required_permission="CAN_VIEW on Databricks Job & Clusters",
                    provider_permission_id="clusters:get",
                    resource_scope=f"workspace:{workspace_id}/job:{job_id}/compute",
                    identity_requiring_access=identity_requiring_access,
                    reason=(
                        "Cluster sizing, autoscaling, and Spark/cluster settings inspected via read-only API."
                        if has_compute_metrics
                        else "Job uses serverless or transient compute without persisted cluster telemetry."
                    ),
                    user_message=(
                        "Compute performance configuration is available."
                        if has_compute_metrics
                        else "Compute telemetry unavailable (serverless or no recent cluster runs)."
                    ),
                    supporting_evidence=None,
                    last_checked_at=now,
                    recommended_corrective_action="No action required."
                    if has_compute_metrics
                    else "Verify job compute mode.",
                    grant_instructions=[],
                    request_eligible=False,
                    is_mandatory=False,
                )
            )
        )

        # 5. Cost attribution / Unity Catalog System Tables
        cost_norm = (cost_status or "").upper()
        if cost_norm in ("OBSERVED", "AVAILABLE", "ACCESS_GRANTED"):
            cost_avail = Status.ACCESS_GRANTED
            cost_msg = "Observed billing and DBU cost attribution are available."
            cost_reason = "Unity Catalog system.billing tables returned attributed DBU usage."
            cost_req = False
        else:
            cost_avail = Status.ACCESS_DENIED
            cost_msg = "Detailed cost attribution requires additional permissions."
            cost_reason = (
                system_tables_error
                or "Unity Catalog system.billing / system.compute / system.lakeflow schemas require USE SCHEMA + SELECT."
            )
            cost_req = True

        findings.append(
            _attach_active(
                PermissionFindingItem(
                    capability="cost_attribution",
                    label="Billing & Cost Attribution (Unity Catalog System Tables)",
                    availability_status=cost_avail,
                    required_permission=GRANT_GUIDANCE["databricks_system_tables"][
                        "required_permission"
                    ],
                    provider_permission_id=GRANT_GUIDANCE["databricks_system_tables"][
                        "provider_permission_id"
                    ],
                    resource_scope=f"workspace:{workspace_id}/catalog:system",
                    identity_requiring_access=identity_requiring_access,
                    reason=cost_reason,
                    user_message=cost_msg,
                    supporting_evidence=f"cost_status={cost_status or 'restricted'}",
                    last_checked_at=now,
                    recommended_corrective_action=(
                        "Request Unity Catalog USE SCHEMA + SELECT on system.billing, system.compute, system.lakeflow."
                        if cost_req
                        else "No action required."
                    ),
                    grant_instructions=GRANT_GUIDANCE["databricks_system_tables"]["instructions"]
                    if cost_req
                    else [],
                    request_eligible=cost_req,
                    is_mandatory=False,
                )
            )
        )

        return findings

    def evaluate_cloud_workload_permissions(
        self,
        *,
        provider: str,
        connection_id: str,
        workload_id: str,
        workload_type: str,
        identity_requiring_access: str,
        has_metrics: bool,
        has_cost: bool,
        metrics_restricted: bool = False,
        cost_restricted: bool = True,
        api_disabled: bool = False,
        active_requests_by_cap: dict[str, tuple[str, str]] | None = None,
    ) -> list[PermissionFindingItem]:
        """Evaluate read-only capabilities for Azure, AWS, and GCP workloads."""
        now = datetime.now(UTC)
        active_map = active_requests_by_cap or {}
        findings: list[PermissionFindingItem] = []

        def _attach(item: PermissionFindingItem) -> PermissionFindingItem:
            if item.capability in active_map:
                rid, rstat = active_map[item.capability]
                item.active_request_id = rid
                item.active_request_status = rstat
            return item

        # 1. Metadata
        findings.append(
            _attach(
                PermissionFindingItem(
                    capability="workload_metadata",
                    label="Workload Configuration & Inventory",
                    availability_status=Status.ACCESS_GRANTED,
                    required_permission=f"Read-only {provider.upper()} inventory access",
                    provider_permission_id=f"{provider}:inventory:read",
                    resource_scope=f"{provider}:{connection_id}:{workload_id}",
                    identity_requiring_access=identity_requiring_access,
                    reason="Workload configuration discovered via read-only provider inventory.",
                    user_message="Workload configuration is available.",
                    last_checked_at=now,
                    recommended_corrective_action="No action required.",
                    request_eligible=False,
                    is_mandatory=True,
                )
            )
        )

        # 2. Compute / Monitoring metrics
        metric_key = (
            "azure_monitoring_metrics"
            if provider == "azure"
            else "aws_cloudwatch_metrics"
            if provider == "aws"
            else "gcp_monitoring_metrics"
        )
        m_guide = GRANT_GUIDANCE[metric_key]
        if api_disabled:
            m_status = Status.API_DISABLED
            m_msg = f"Monitoring API is disabled on this {provider.upper()} scope."
            m_req = False
        elif metrics_restricted:
            m_status = Status.ACCESS_DENIED
            m_msg = "Monitoring metrics require read-only telemetry permissions."
            m_req = True
        elif has_metrics:
            m_status = Status.ACCESS_GRANTED
            m_msg = "Compute and execution telemetry are available."
            m_req = False
        else:
            m_status = Status.DATA_UNAVAILABLE
            m_msg = "No active monitoring datapoints found in the current lookback window."
            m_req = False

        findings.append(
            _attach(
                PermissionFindingItem(
                    capability="compute_metrics",
                    label="Execution & Compute Telemetry",
                    availability_status=m_status,
                    required_permission=m_guide["required_permission"],
                    provider_permission_id=m_guide["provider_permission_id"],
                    resource_scope=f"{provider}:{connection_id}:{workload_id}/metrics",
                    identity_requiring_access=identity_requiring_access,
                    reason=m_msg,
                    user_message=m_msg,
                    last_checked_at=now,
                    recommended_corrective_action="Request monitoring viewer role."
                    if m_req
                    else "No action required.",
                    grant_instructions=m_guide["instructions"] if m_req else [],
                    request_eligible=m_req,
                    is_mandatory=False,
                )
            )
        )

        # 3. Cost attribution
        cost_key = "azure_cost_attribution" if provider == "azure" else "gcp_cost_attribution"
        c_guide = GRANT_GUIDANCE.get(cost_key)
        if has_cost:
            c_status = Status.ACCESS_GRANTED
            c_msg = "Cost attribution is available."
            c_req = False
        elif provider == "gcp":
            c_status = Status.DATA_UNAVAILABLE
            c_msg = "Detailed cost attribution requires BigQuery billing export configuration."
            c_req = True
        elif cost_restricted:
            c_status = Status.ACCESS_DENIED
            c_msg = "Detailed cost attribution requires additional permissions."
            c_req = True
        else:
            c_status = Status.DATA_UNAVAILABLE
            c_msg = "Observed billing attribution unavailable for this workload."
            c_req = False

        findings.append(
            _attach(
                PermissionFindingItem(
                    capability="cost_attribution",
                    label="Cost & Billing Attribution",
                    availability_status=c_status,
                    required_permission=(
                        c_guide["required_permission"]
                        if c_guide
                        else "ce:GetCostAndUsage (read-only Cost Explorer)"
                    ),
                    provider_permission_id=c_guide["provider_permission_id"]
                    if c_guide
                    else "ce:GetCostAndUsage",
                    resource_scope=f"{provider}:{connection_id}:{workload_id}/billing",
                    identity_requiring_access=identity_requiring_access,
                    reason=c_msg,
                    user_message=c_msg,
                    last_checked_at=now,
                    recommended_corrective_action=(
                        "Request read-only billing viewer access."
                        if c_req
                        else "No action required."
                    ),
                    grant_instructions=(
                        c_guide["instructions"]
                        if c_guide
                        else ["Grant ce:GetCostAndUsage on the target AWS payer/linked account."]
                    )
                    if c_req
                    else [],
                    request_eligible=c_req,
                    is_mandatory=False,
                )
            )
        )

        # 4. Source code (only where applicable; mark unsupported cleanly otherwise)
        if workload_type in ("aws_lambda_function", "aws_glue_job", "azure_function"):
            s_guide = GRANT_GUIDANCE["aws_workload_source"]
            findings.append(
                _attach(
                    PermissionFindingItem(
                        capability="source_code",
                        label="Workload Script / Function Code",
                        availability_status=Status.ACCESS_DENIED,
                        required_permission=s_guide["required_permission"],
                        provider_permission_id=s_guide["provider_permission_id"],
                        resource_scope=f"{provider}:{connection_id}:{workload_id}/source",
                        identity_requiring_access=identity_requiring_access,
                        reason="Source inspection is not authorized without explicit script/function read permission.",
                        user_message="Source code access required.",
                        last_checked_at=now,
                        recommended_corrective_action="Request scoped read-only source access.",
                        grant_instructions=s_guide["instructions"],
                        request_eligible=True,
                        is_mandatory=False,
                    )
                )
            )

        return findings
