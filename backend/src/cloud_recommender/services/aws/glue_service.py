"""Phase D9.6.2C: AWS Glue Workload Discovery, Execution, Role Governance & Optimization."""

from __future__ import annotations

import json
import os
import re
import urllib.parse
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.db.models import (
    AwsGlueJobModel,
    AwsGlueJobRunModel,
    AwsGlueWorkflowModel,
)
from cloud_recommender.schemas.aws_glue import (
    AwsGlueCostSummary,
    AwsGlueGovernanceFinding,
    AwsGlueIntelligenceResponse,
    AwsGlueJobItem,
    AwsGlueJobRunItem,
    AwsGlueNormalizedWorkload,
    AwsGlueOptimizationRecommendation,
    AwsGlueTriggerItem,
    AwsGlueWorkflowEdge,
    AwsGlueWorkflowItem,
    AwsGlueWorkflowNode,
    GlueRoleStatus,
)
from cloud_recommender.services.aws.auth_service import AwsCredentials, _sanitize_aws_error
from cloud_recommender.services.aws.observability_service import redact_log_message
from cloud_recommender.services.aws.sigv4 import sign_aws_request

logger = structlog.get_logger(__name__)

VERIFIED_AWS_REGIONS: tuple[str, ...] = ("us-east-1", "eu-north-1")

# Explicit allowlist of non-sensitive Glue job argument keys
SAFE_GLUE_ARGUMENT_ALLOWLIST: frozenset[str] = frozenset(
    {
        "--job-language",
        "--enable-glue-datacatalog",
        "--enable-job-insights",
        "--enable-continuous-cloudwatch-log",
        "--enable-metrics",
        "--enable-spark-ui",
        "--job-bookmark-option",
        "--TempDir",
        "--spark-event-logs-path",
        "--extra-py-files",
        "--extra-jars",
        "library-set",
        "--class",
        "--enable-auto-scaling",
    }
)

_SENSITIVE_ARG_PATTERN = re.compile(
    r"(?i)(password|passwd|secret|token|api[_-]?key|credential|sfpassword|sfuser|sfaccount|jdbc|auth|private[_-]?key)"
)


def sanitize_glue_arguments(raw_args: dict[str, Any] | None) -> tuple[dict[str, str], list[str]]:
    """Redact sensitive Glue DefaultArguments at SDK boundary; only return allowlisted safe keys + flagged key names."""
    if not isinstance(raw_args, dict):
        return {}, []
    safe: dict[str, str] = {}
    flagged: list[str] = []
    for k, v in sorted(raw_args.items()):
        key_str = str(k)
        if _SENSITIVE_ARG_PATTERN.search(key_str):
            flagged.append(key_str)
            continue
        if key_str in SAFE_GLUE_ARGUMENT_ALLOWLIST:
            safe[key_str] = redact_log_message(str(v))
    return safe, flagged


def _extract_role_name(role_arn_or_name: str | None) -> str | None:
    if not role_arn_or_name:
        return None
    val = role_arn_or_name.strip()
    if "/" in val:
        return val.rsplit("/", 1)[-1]
    return val


class AwsGlueIntelligenceService:
    """Read-only AWS Glue discovery, role governance, credential exposure detection & optimization."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def _client_kwargs(self) -> dict[str, Any]:
        ca_bundle = (
            getattr(self.settings, "ssl_ca_bundle", None)
            or os.getenv("REQUESTS_CA_BUNDLE")
            or os.getenv("SSL_CERT_FILE")
        )
        kwargs: dict[str, Any] = {"timeout": 20.0}
        if ca_bundle and os.path.exists(ca_bundle):
            kwargs["verify"] = ca_bundle
        return kwargs

    async def _post_glue(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        *,
        region: str,
        action: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        endpoint = f"https://glue.{region}.amazonaws.com/"
        body = json.dumps(payload)
        headers = {
            "Content-Type": "application/x-amz-json-1.1",
            "X-Amz-Target": f"AWSGlue.{action}",
        }
        signed = sign_aws_request(
            method="POST",
            url=endpoint,
            headers=headers,
            body=body,
            access_key_id=creds.access_key_id,
            secret_access_key=creds.secret_access_key,
            region=region,
            service="glue",
            session_token=creds.session_token,
        )
        resp = await client.post(endpoint, headers=signed, content=body)
        if resp.status_code != 200:
            raise RuntimeError(
                f"glue.{action} HTTP {resp.status_code}: {_sanitize_aws_error(resp.text[:240])}"
            )
        return dict(resp.json())

    async def _check_iam_role(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        role_name: str | None,
    ) -> GlueRoleStatus:
        if not role_name:
            return "ROLE_NOT_YET_VERIFIED"
        endpoint = "https://iam.amazonaws.com/"
        body = urllib.parse.urlencode(
            {"Action": "GetRole", "RoleName": role_name, "Version": "2010-05-08"}
        )
        headers = {"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"}
        signed = sign_aws_request(
            method="POST",
            url=endpoint,
            headers=headers,
            body=body,
            access_key_id=creds.access_key_id,
            secret_access_key=creds.secret_access_key,
            region="us-east-1",
            service="iam",
            session_token=creds.session_token,
        )
        try:
            resp = await client.post(endpoint, headers=signed, content=body)
        except Exception:
            return "ROLE_NOT_YET_VERIFIED"
        if resp.status_code == 200:
            return "ROLE_AVAILABLE"
        txt = resp.text.lower()
        if "nosuchentity" in txt or "cannot be found" in txt:
            return "ROLE_NOT_FOUND"
        if "accessdenied" in txt or "unauthorized" in txt or resp.status_code == 403:
            return "ROLE_ACCESS_RESTRICTED"
        return "ROLE_NOT_YET_VERIFIED"

    # ------------------------------------------------------------------
    # Public Entry Point
    # ------------------------------------------------------------------

    async def get_glue_intelligence(
        self,
        db: AsyncSession,
        creds: AwsCredentials | None,
        *,
        owner_key: str,
        tenant_id: str,
        connection_id: str,
        account_id: str,
        regions: list[str] | None = None,
        refresh: bool = False,
    ) -> AwsGlueIntelligenceResponse:
        target_regions = [r for r in (regions or list(VERIFIED_AWS_REGIONS)) if r]
        if not refresh:
            cached = await self._load_persisted(
                db,
                owner_key=owner_key,
                connection_id=connection_id,
                account_id=account_id,
                regions=target_regions,
            )
            if cached is not None:
                return cached

        if creds is None:
            return AwsGlueIntelligenceResponse(
                account_id=account_id,
                connection_id=connection_id,
                scanned_regions=target_regions,
                data_source="persisted_cache",
                cost_summary=self._build_cost_summary(account_id),
                access_restrictions=[
                    "AWS credentials are unavailable; refresh requires active read-only credentials."
                ],
            )

        jobs: list[AwsGlueJobItem] = []
        workflows: list[AwsGlueWorkflowItem] = []
        triggers: list[AwsGlueTriggerItem] = []
        crawlers_cnt = 0
        sessions_cnt = 0
        dbs_cnt = 0
        restrictions: list[str] = []
        role_cache: dict[str, GlueRoleStatus] = {}

        async with httpx.AsyncClient(**self._client_kwargs()) as client:
            for reg in target_regions:
                # 1. Jobs & Job Runs
                reg_job_names: set[str] = set()
                try:
                    raw_jobs_resp = await self._post_glue(
                        client, creds, region=reg, action="GetJobs", payload={"MaxResults": 100}
                    )
                    for rj in raw_jobs_resp.get("Jobs") or []:
                        jname = str(rj.get("Name") or "")
                        if not jname:
                            continue
                        reg_job_names.add(jname)
                        cmd = str((rj.get("Command") or {}).get("Name") or "glueetl")
                        jcat: Literal["spark_etl", "python_shell", "streaming", "other"] = (
                            "python_shell"
                            if cmd == "pythonshell"
                            else "streaming"
                            if cmd == "gluestreaming"
                            else "spark_etl"
                            if cmd == "glueetl"
                            else "other"
                        )
                        role_arn = rj.get("Role")
                        role_name = _extract_role_name(role_arn)
                        if role_name and role_name not in role_cache:
                            role_cache[role_name] = await self._check_iam_role(
                                client, creds, role_name
                            )
                        role_status: GlueRoleStatus = (
                            role_cache.get(role_name, "ROLE_NOT_YET_VERIFIED")
                            if role_name
                            else "ROLE_NOT_YET_VERIFIED"
                        )

                        safe_args, sensitive_keys = sanitize_glue_arguments(
                            rj.get("DefaultArguments")
                        )

                        # Tags
                        tags: dict[str, str] = {}
                        job_arn = f"arn:aws:glue:{reg}:{account_id}:job/{jname}"
                        try:
                            t_resp = await self._post_glue(
                                client,
                                creds,
                                region=reg,
                                action="GetTags",
                                payload={"ResourceArn": job_arn},
                            )
                            tags = {str(k): str(v) for k, v in (t_resp.get("Tags") or {}).items()}
                        except Exception:
                            pass

                        # Job Runs
                        runs: list[AwsGlueJobRunItem] = []
                        run_status: Literal[
                            "AVAILABLE", "EMPTY_RETAINED_HISTORY", "ACCESS_RESTRICTED"
                        ] = "EMPTY_RETAINED_HISTORY"
                        try:
                            runs_resp = await self._post_glue(
                                client,
                                creds,
                                region=reg,
                                action="GetJobRuns",
                                payload={"JobName": jname, "MaxResults": 25},
                            )
                            raw_runs = runs_resp.get("JobRuns") or []
                            if raw_runs:
                                run_status = "AVAILABLE"
                            for rr in raw_runs:
                                runs.append(
                                    AwsGlueJobRunItem(
                                        run_id=str(rr.get("Id") or ""),
                                        job_name=jname,
                                        region=reg,
                                        job_run_state=str(rr.get("JobRunState") or "UNKNOWN"),
                                        started_on=self._parse_ts(rr.get("StartedOn")),
                                        completed_on=self._parse_ts(rr.get("CompletedOn")),
                                        execution_time_seconds=rr.get("ExecutionTime"),
                                        worker_type=rr.get("WorkerType"),
                                        number_of_workers=rr.get("NumberOfWorkers"),
                                        dpu_seconds=rr.get("DPUSeconds"),
                                        attempt=rr.get("Attempt"),
                                        error_message_redacted=redact_log_message(
                                            str(rr["ErrorMessage"])
                                        )
                                        if rr.get("ErrorMessage")
                                        else None,
                                    )
                                )
                        except Exception as exc:
                            if "accessdenied" in str(exc).lower():
                                run_status = "ACCESS_RESTRICTED"
                            restrictions.append(f"glue.GetJobRuns({jname}) in {reg}: {exc}")

                        mon_caps = (
                            ["CloudWatch Logs (Python Shell)", "Run State & ExecutionTime"]
                            if jcat == "python_shell"
                            else [
                                "CloudWatch Logs (/aws-glue/jobs/output & error)",
                                "Spark UI (when enabled)",
                                "Glue Job Metrics",
                            ]
                        )
                        jobs.append(
                            AwsGlueJobItem(
                                job_name=jname,
                                region=reg,
                                command_name=cmd,
                                job_category=jcat,
                                glue_version=rj.get("GlueVersion"),
                                worker_type=rj.get("WorkerType"),
                                number_of_workers=rj.get("NumberOfWorkers"),
                                max_capacity=rj.get("MaxCapacity"),
                                role_arn=role_arn,
                                role_name=role_name,
                                role_status=role_status,
                                safe_arguments=safe_args,
                                sensitive_argument_keys=sensitive_keys,
                                tags=tags,
                                recent_runs=runs,
                                run_history_status=run_status,
                                monitoring_capabilities=mon_caps,
                                spark_ui_applicable=(jcat != "python_shell"),
                                is_continuously_active=any(
                                    r.job_run_state == "RUNNING" for r in runs
                                ),
                            )
                        )
                except Exception as exc:
                    restrictions.append(f"glue.GetJobs in {reg}: {exc}")

                # 2. Workflows & DAG Validation
                try:
                    wf_list = (
                        await self._post_glue(
                            client,
                            creds,
                            region=reg,
                            action="ListWorkflows",
                            payload={"MaxResults": 50},
                        )
                    ).get("Workflows") or []
                    for wname in wf_list:
                        try:
                            wf_detail = (
                                await self._post_glue(
                                    client,
                                    creds,
                                    region=reg,
                                    action="GetWorkflow",
                                    payload={"Name": wname, "IncludeGraph": True},
                                )
                            ).get("Workflow") or {}
                            graph = wf_detail.get("Graph") or {}
                            nodes: list[AwsGlueWorkflowNode] = []
                            broken: list[dict[str, str]] = []
                            for gn in graph.get("Nodes") or []:
                                ntype = str(gn.get("Type") or "")
                                nname = str(gn.get("Name") or "")
                                ref_st: Literal[
                                    "RESOLVED",
                                    "MISSING_JOB_REFERENCE",
                                    "INACCESSIBLE",
                                    "NOT_APPLICABLE",
                                ] = "NOT_APPLICABLE"
                                if ntype == "JOB":
                                    if nname in reg_job_names:
                                        ref_st = "RESOLVED"
                                    else:
                                        ref_st = "MISSING_JOB_REFERENCE"
                                        broken.append(
                                            {
                                                "workflow": str(wname),
                                                "node_type": ntype,
                                                "missing_job": nname,
                                                "region": reg,
                                            }
                                        )
                                nodes.append(
                                    AwsGlueWorkflowNode(
                                        node_type=ntype,
                                        name=nname,
                                        region=reg,
                                        reference_status=ref_st,
                                    )
                                )
                            edges = [
                                AwsGlueWorkflowEdge(
                                    source_id=str(ge.get("SourceId") or ""),
                                    destination_id=str(ge.get("DestinationId") or ""),
                                )
                                for ge in (graph.get("Edges") or [])
                            ]
                            last_wf_status: str | None = None
                            try:
                                wruns = (
                                    await self._post_glue(
                                        client,
                                        creds,
                                        region=reg,
                                        action="GetWorkflowRuns",
                                        payload={"Name": wname, "MaxResults": 5},
                                    )
                                ).get("Runs") or []
                                if wruns:
                                    last_wf_status = wruns[0].get("Status")
                            except Exception:
                                pass
                            workflows.append(
                                AwsGlueWorkflowItem(
                                    workflow_name=str(wname),
                                    region=reg,
                                    nodes=nodes,
                                    edges=edges,
                                    broken_dependencies=broken,
                                    last_run_status=last_wf_status,
                                )
                            )
                        except Exception as exc:
                            restrictions.append(f"glue.GetWorkflow({wname}) in {reg}: {exc}")
                except Exception as exc:
                    restrictions.append(f"glue.ListWorkflows in {reg}: {exc}")

                # 3. Triggers
                try:
                    t_names = (
                        await self._post_glue(
                            client,
                            creds,
                            region=reg,
                            action="ListTriggers",
                            payload={"MaxResults": 50},
                        )
                    ).get("TriggerNames") or []
                    for tn in t_names[:20]:
                        try:
                            tr = (
                                await self._post_glue(
                                    client,
                                    creds,
                                    region=reg,
                                    action="GetTrigger",
                                    payload={"Name": tn},
                                )
                            ).get("Trigger") or {}
                            ref_jobs = [
                                str(a.get("JobName"))
                                for a in (tr.get("Actions") or [])
                                if a.get("JobName")
                            ]
                            triggers.append(
                                AwsGlueTriggerItem(
                                    trigger_name=str(tn),
                                    region=reg,
                                    trigger_type=str(tr.get("Type") or "UNKNOWN"),
                                    state=str(tr.get("State") or "UNKNOWN"),
                                    workflow_name=tr.get("WorkflowName"),
                                    referenced_jobs=ref_jobs,
                                )
                            )
                        except Exception:
                            pass
                except Exception as exc:
                    restrictions.append(f"glue.ListTriggers in {reg}: {exc}")

                # 4. Crawlers, Sessions & Data Catalog Databases (counts only)
                for action, key, setter in (
                    ("ListCrawlers", "CrawlerNames", "crawlers"),
                    ("ListSessions", "Ids", "sessions"),
                    ("GetDatabases", "DatabaseList", "dbs"),
                ):
                    try:
                        res = await self._post_glue(
                            client, creds, region=reg, action=action, payload={"MaxResults": 50}
                        )
                        cnt = len(res.get(key) or [])
                        if setter == "crawlers":
                            crawlers_cnt += cnt
                        elif setter == "sessions":
                            sessions_cnt += cnt
                        else:
                            dbs_cnt += cnt
                    except Exception as exc:
                        restrictions.append(f"glue.{action} in {reg}: {exc}")

        findings = self._build_governance_findings(jobs=jobs, workflows=workflows)
        recs = self._build_optimization_recommendations(jobs=jobs)
        normalized = self._to_normalized_workloads(jobs=jobs, findings=findings, recs=recs)
        now = datetime.now(UTC)

        await self._persist(
            db,
            owner_key=owner_key,
            tenant_id=tenant_id,
            connection_id=connection_id,
            account_id=account_id,
            jobs=jobs,
            workflows=workflows,
            synced_at=now,
        )

        return AwsGlueIntelligenceResponse(
            account_id=account_id,
            connection_id=connection_id,
            scanned_regions=target_regions,
            data_source="live_aws_sdk",
            jobs=jobs,
            workflows=workflows,
            triggers=triggers,
            crawlers_count=crawlers_cnt,
            sessions_count=sessions_cnt,
            catalog_databases_count=dbs_cnt,
            governance_findings=findings,
            optimization_recommendations=recs,
            normalized_workloads=normalized,
            cost_summary=self._build_cost_summary(account_id),
            access_restrictions=restrictions,
            last_synced_at=now,
        )

    # ------------------------------------------------------------------
    # Governance, Optimization & Normalization
    # ------------------------------------------------------------------

    @staticmethod
    def _build_cost_summary(account_id: str) -> AwsGlueCostSummary:
        return AwsGlueCostSummary(
            account_id=account_id,
            billed_attribution_available=False,
            attribution_notes=[
                "No live Cost Explorer query was executed automatically (requires explicit approval).",
                "Actual billed cost is never calculated from configured DPU capacity without observed run duration.",
            ],
        )

    @staticmethod
    def _build_governance_findings(
        *,
        jobs: list[AwsGlueJobItem],
        workflows: list[AwsGlueWorkflowItem],
    ) -> list[AwsGlueGovernanceFinding]:
        findings: list[AwsGlueGovernanceFinding] = []
        for j in jobs:
            if j.role_status == "ROLE_NOT_FOUND":
                findings.append(
                    AwsGlueGovernanceFinding(
                        finding_id=f"glue-role-missing-{j.region}-{j.job_name}",
                        resource_id=j.job_name,
                        resource_type="iam_role",
                        region=j.region,
                        category="missing_execution_role",
                        severity="high",
                        title="Missing IAM Execution Role Referenced by Glue Job",
                        evidence=f"Job '{j.job_name}' references '{j.role_name}', which returned IAM NoSuchEntity.",
                        impact="Job runs will fail immediately at launch because AWS Glue cannot assume the execution role.",
                        advisory_guidance="Verify intended IAM role ownership and update job configuration via approved IaC/change request.",
                    )
                )
            elif j.role_status == "ROLE_ACCESS_RESTRICTED":
                findings.append(
                    AwsGlueGovernanceFinding(
                        finding_id=f"glue-role-restricted-{j.region}-{j.job_name}",
                        resource_id=j.job_name,
                        resource_type="iam_role",
                        region=j.region,
                        category="role_verification_restricted",
                        severity="info",
                        title="IAM Execution Role Verification Restricted",
                        evidence=f"iam:GetRole for '{j.role_name}' was denied (AccessDenied); this does not prove the role is missing.",
                        impact="Execution readiness cannot be verified until read-only IAM GetRole access is granted.",
                        advisory_guidance="Request read-only IAM inspection permission through the Access Request Center.",
                    )
                )

            if j.sensitive_argument_keys:
                findings.append(
                    AwsGlueGovernanceFinding(
                        finding_id=f"glue-creds-args-{j.region}-{j.job_name}",
                        resource_id=j.job_name,
                        resource_type="glue_job",
                        region=j.region,
                        category="credential_exposure",
                        severity="high",
                        title="Potentially Sensitive Credential Parameters in Glue DefaultArguments",
                        evidence=f"Flagged parameter names (values redacted): {', '.join(j.sensitive_argument_keys)}",
                        impact="Plaintext credentials in job DefaultArguments risk exposure via console, APIs, or logs.",
                        advisory_guidance="Migrate secrets to AWS Secrets Manager and trigger owner-led credential rotation.",
                    )
                )

        for wf in workflows:
            for bd in wf.broken_dependencies:
                findings.append(
                    AwsGlueGovernanceFinding(
                        finding_id=f"glue-wf-broken-{wf.region}-{wf.workflow_name}-{bd['missing_job']}",
                        resource_id=wf.workflow_name,
                        resource_type="glue_workflow",
                        region=wf.region,
                        category="broken_workflow_dependency",
                        severity="medium",
                        title="Broken Glue Workflow Job Reference",
                        evidence=f"Workflow '{wf.workflow_name}' in {wf.region} references job '{bd['missing_job']}', which does not exist in this region.",
                        impact="Scheduled or triggered workflow executions referencing the missing job will fail or stall.",
                        advisory_guidance="Review workflow graph and either decommission stale triggers or restore the target job via change management.",
                    )
                )
        return findings

    @staticmethod
    def _build_optimization_recommendations(
        jobs: list[AwsGlueJobItem],
    ) -> list[AwsGlueOptimizationRecommendation]:
        recs: list[AwsGlueOptimizationRecommendation] = []
        for j in jobs:
            if j.job_category == "python_shell":
                # Never recommend Spark UI or Spark profiling for Python Shell jobs
                recs.append(
                    AwsGlueOptimizationRecommendation(
                        recommendation_id=f"glue-opt-pyshell-{j.region}-{j.job_name}",
                        job_name=j.job_name,
                        region=j.region,
                        job_category=j.job_category,
                        title="Python Shell Job Uses Minimal 0.0625 DPU Baseline",
                        category="rightsizing_review",
                        evidence=f"Configured maxCapacity={j.max_capacity}; run history={j.run_history_status}.",
                        advisory_guidance="Python Shell is already at minimal DPU capacity; focus on Secrets Manager migration and run duration tracking.",
                    )
                )
            else:
                if j.glue_version and j.glue_version in ("2.0", "3.0"):
                    recs.append(
                        AwsGlueOptimizationRecommendation(
                            recommendation_id=f"glue-opt-version-{j.region}-{j.job_name}",
                            job_name=j.job_name,
                            region=j.region,
                            job_category=j.job_category,
                            title=f"Evaluate Glue {j.glue_version} to Glue 4.0 Upgrade",
                            category="runtime_modernization",
                            evidence=f"Job '{j.job_name}' is configured on Glue {j.glue_version} ({j.worker_type} x {j.number_of_workers}).",
                            advisory_guidance="Glue 4.0 provides faster Spark startup and native optimizations; validate compatibility before upgrading.",
                        )
                    )
                if j.run_history_status == "EMPTY_RETAINED_HISTORY":
                    recs.append(
                        AwsGlueOptimizationRecommendation(
                            recommendation_id=f"glue-opt-history-{j.region}-{j.job_name}",
                            job_name=j.job_name,
                            region=j.region,
                            job_category=j.job_category,
                            title="Retained Run History Empty — Verify Execution Cadence",
                            category="telemetry_coverage",
                            evidence="GetJobRuns returned 0 retained runs; configured workers cannot be rightsized without execution metrics.",
                            advisory_guidance="Confirm whether the job is dormant or runs infrequently before adjusting worker count or auto-scaling.",
                        )
                    )
        return recs

    @staticmethod
    def _to_normalized_workloads(
        *,
        jobs: list[AwsGlueJobItem],
        findings: list[AwsGlueGovernanceFinding],
        recs: list[AwsGlueOptimizationRecommendation],
    ) -> list[AwsGlueNormalizedWorkload]:
        out: list[AwsGlueNormalizedWorkload] = []
        for j in jobs:
            w_summary = (
                f"{j.max_capacity or 0.0625} DPU (Python Shell)"
                if j.job_category == "python_shell"
                else f"{j.worker_type or 'G.1X'} x {j.number_of_workers or '?'}"
            )
            out.append(
                AwsGlueNormalizedWorkload(
                    workload_id=f"aws:glue:{j.region}:{j.job_name}",
                    workload_name=j.job_name,
                    region=j.region,
                    workload_type=j.job_category,
                    runtime_version=f"Glue {j.glue_version}" if j.glue_version else None,
                    worker_summary=w_summary,
                    role_status=j.role_status,
                    governance_risk_count=sum(
                        1 for f in findings if f.resource_id == j.job_name and f.region == j.region
                    ),
                    optimization_count=sum(
                        1 for r in recs if r.job_name == j.job_name and r.region == j.region
                    ),
                    is_continuously_active=j.is_continuously_active,
                )
            )
        return out

    @staticmethod
    def _parse_ts(val: Any) -> datetime | None:
        if val is None:
            return None
        if isinstance(val, (int, float)):
            return datetime.fromtimestamp(float(val), tz=UTC)
        try:
            return datetime.fromisoformat(str(val).replace("Z", "+00:00"))
        except Exception:
            return None

    # ------------------------------------------------------------------
    # PostgreSQL Persistence
    # ------------------------------------------------------------------

    async def _persist(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        tenant_id: str,
        connection_id: str,
        account_id: str,
        jobs: list[AwsGlueJobItem],
        workflows: list[AwsGlueWorkflowItem],
        synced_at: datetime,
    ) -> None:
        for j in jobs:
            existing = (
                (
                    await db.execute(
                        select(AwsGlueJobModel).where(
                            AwsGlueJobModel.owner_key == owner_key,
                            AwsGlueJobModel.connection_id == connection_id,
                            AwsGlueJobModel.region == j.region,
                            AwsGlueJobModel.job_name == j.job_name,
                        )
                    )
                )
                .scalars()
                .first()
            )
            if existing is None:
                db.add(
                    AwsGlueJobModel(
                        id=uuid.uuid4(),
                        tenant_id=tenant_id,
                        owner_key=owner_key,
                        connection_id=connection_id,
                        account_id=account_id,
                        region=j.region,
                        job_name=j.job_name,
                        command_name=j.command_name,
                        glue_version=j.glue_version,
                        worker_type=j.worker_type,
                        number_of_workers=j.number_of_workers,
                        max_capacity=j.max_capacity,
                        role_arn=j.role_arn,
                        role_name=j.role_name,
                        role_status=j.role_status,
                        safe_arguments_json=j.safe_arguments,
                        sensitive_arg_keys_json=j.sensitive_argument_keys,
                        tags_json=j.tags,
                        last_synced_at=synced_at,
                    )
                )
            else:
                existing.role_status = j.role_status
                existing.safe_arguments_json = j.safe_arguments
                existing.sensitive_arg_keys_json = j.sensitive_argument_keys
                existing.tags_json = j.tags
                existing.last_synced_at = synced_at

            for r in j.recent_runs:
                existing_run = (
                    (
                        await db.execute(
                            select(AwsGlueJobRunModel).where(
                                AwsGlueJobRunModel.owner_key == owner_key,
                                AwsGlueJobRunModel.connection_id == connection_id,
                                AwsGlueJobRunModel.region == r.region,
                                AwsGlueJobRunModel.job_name == r.job_name,
                                AwsGlueJobRunModel.run_id == r.run_id,
                            )
                        )
                    )
                    .scalars()
                    .first()
                )
                if existing_run is None:
                    db.add(
                        AwsGlueJobRunModel(
                            id=uuid.uuid4(),
                            tenant_id=tenant_id,
                            owner_key=owner_key,
                            connection_id=connection_id,
                            account_id=account_id,
                            region=r.region,
                            job_name=r.job_name,
                            run_id=r.run_id,
                            job_run_state=r.job_run_state,
                            started_on=r.started_on,
                            completed_on=r.completed_on,
                            execution_time_seconds=r.execution_time_seconds,
                            worker_type=r.worker_type,
                            number_of_workers=r.number_of_workers,
                            dpu_seconds=r.dpu_seconds,
                            attempt=r.attempt,
                            error_message_redacted=r.error_message_redacted,
                            last_synced_at=synced_at,
                        )
                    )

        for wf in workflows:
            existing_wf = (
                (
                    await db.execute(
                        select(AwsGlueWorkflowModel).where(
                            AwsGlueWorkflowModel.owner_key == owner_key,
                            AwsGlueWorkflowModel.connection_id == connection_id,
                            AwsGlueWorkflowModel.region == wf.region,
                            AwsGlueWorkflowModel.workflow_name == wf.workflow_name,
                        )
                    )
                )
                .scalars()
                .first()
            )
            nodes_json = [n.model_dump(mode="json") for n in wf.nodes]
            edges_json = [e.model_dump(mode="json") for e in wf.edges]
            if existing_wf is None:
                db.add(
                    AwsGlueWorkflowModel(
                        id=uuid.uuid4(),
                        tenant_id=tenant_id,
                        owner_key=owner_key,
                        connection_id=connection_id,
                        account_id=account_id,
                        region=wf.region,
                        workflow_name=wf.workflow_name,
                        nodes_json=nodes_json,
                        edges_json=edges_json,
                        broken_dependencies_json=wf.broken_dependencies,
                        last_run_status=wf.last_run_status,
                        last_synced_at=synced_at,
                    )
                )
            else:
                existing_wf.nodes_json = nodes_json
                existing_wf.edges_json = edges_json
                existing_wf.broken_dependencies_json = wf.broken_dependencies
                existing_wf.last_run_status = wf.last_run_status
                existing_wf.last_synced_at = synced_at

        await db.commit()

    async def _load_persisted(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        connection_id: str,
        account_id: str,
        regions: list[str],
    ) -> AwsGlueIntelligenceResponse | None:
        job_rows = (
            (
                await db.execute(
                    select(AwsGlueJobModel).where(
                        AwsGlueJobModel.owner_key == owner_key,
                        AwsGlueJobModel.connection_id == connection_id,
                        AwsGlueJobModel.region.in_(regions),
                    )
                )
            )
            .scalars()
            .all()
        )
        wf_rows = (
            (
                await db.execute(
                    select(AwsGlueWorkflowModel).where(
                        AwsGlueWorkflowModel.owner_key == owner_key,
                        AwsGlueWorkflowModel.connection_id == connection_id,
                        AwsGlueWorkflowModel.region.in_(regions),
                    )
                )
            )
            .scalars()
            .all()
        )
        if not job_rows and not wf_rows:
            return None

        run_rows = (
            (
                await db.execute(
                    select(AwsGlueJobRunModel).where(
                        AwsGlueJobRunModel.owner_key == owner_key,
                        AwsGlueJobRunModel.connection_id == connection_id,
                        AwsGlueJobRunModel.region.in_(regions),
                    )
                )
            )
            .scalars()
            .all()
        )
        runs_by_job: dict[tuple[str, str], list[AwsGlueJobRunItem]] = {}
        for rr in run_rows:
            runs_by_job.setdefault((rr.region, rr.job_name), []).append(
                AwsGlueJobRunItem(
                    run_id=rr.run_id,
                    job_name=rr.job_name,
                    region=rr.region,
                    job_run_state=rr.job_run_state,
                    started_on=rr.started_on,
                    completed_on=rr.completed_on,
                    execution_time_seconds=rr.execution_time_seconds,
                    worker_type=rr.worker_type,
                    number_of_workers=rr.number_of_workers,
                    dpu_seconds=rr.dpu_seconds,
                    attempt=rr.attempt,
                    error_message_redacted=rr.error_message_redacted,
                )
            )

        jobs: list[AwsGlueJobItem] = []
        for jr in job_rows:
            jcat: Literal["spark_etl", "python_shell", "streaming", "other"] = (
                "python_shell"
                if jr.command_name == "pythonshell"
                else "streaming"
                if jr.command_name == "gluestreaming"
                else "spark_etl"
                if jr.command_name == "glueetl"
                else "other"
            )
            jruns = runs_by_job.get((jr.region, jr.job_name), [])
            jobs.append(
                AwsGlueJobItem(
                    job_name=jr.job_name,
                    region=jr.region,
                    command_name=jr.command_name,
                    job_category=jcat,
                    glue_version=jr.glue_version,
                    worker_type=jr.worker_type,
                    number_of_workers=jr.number_of_workers,
                    max_capacity=jr.max_capacity,
                    role_arn=jr.role_arn,
                    role_name=jr.role_name,
                    role_status=jr.role_status,  # type: ignore[arg-type]
                    safe_arguments=jr.safe_arguments_json or {},
                    sensitive_argument_keys=jr.sensitive_arg_keys_json or [],
                    tags=jr.tags_json or {},
                    recent_runs=jruns,
                    run_history_status="AVAILABLE" if jruns else "EMPTY_RETAINED_HISTORY",
                    spark_ui_applicable=(jcat != "python_shell"),
                    is_continuously_active=any(r.job_run_state == "RUNNING" for r in jruns),
                )
            )

        workflows = [
            AwsGlueWorkflowItem(
                workflow_name=wr.workflow_name,
                region=wr.region,
                nodes=[AwsGlueWorkflowNode(**n) for n in (wr.nodes_json or [])],
                edges=[AwsGlueWorkflowEdge(**e) for e in (wr.edges_json or [])],
                broken_dependencies=wr.broken_dependencies_json or [],
                last_run_status=wr.last_run_status,
            )
            for wr in wf_rows
        ]
        findings = self._build_governance_findings(jobs=jobs, workflows=workflows)
        recs = self._build_optimization_recommendations(jobs=jobs)
        normalized = self._to_normalized_workloads(jobs=jobs, findings=findings, recs=recs)
        all_ts = [*(j.last_synced_at for j in job_rows), *(w.last_synced_at for w in wf_rows)]

        return AwsGlueIntelligenceResponse(
            account_id=account_id,
            connection_id=connection_id,
            scanned_regions=regions,
            data_source="persisted_cache",
            jobs=jobs,
            workflows=workflows,
            governance_findings=findings,
            optimization_recommendations=recs,
            normalized_workloads=normalized,
            cost_summary=self._build_cost_summary(account_id),
            last_synced_at=max(all_ts) if all_ts else None,
        )
