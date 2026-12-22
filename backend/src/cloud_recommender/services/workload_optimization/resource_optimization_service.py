"""Unified Multi-Cloud Resource Optimization & Rightsizing Engine (U6.6).

Evaluates AWS, Azure, GCP, and Databricks inventory, telemetry, and billing
evidence using deterministic, configurable thresholds. Strictly advisory and
read-only: never recommends deletion when telemetry is missing and keeps
unsupported savings or utilization metrics as None (NULL).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

CloudProviderLiteral = Literal["aws", "azure", "gcp", "databricks"]
ConfidenceLiteral = Literal["high", "medium", "low"]
RiskLiteral = Literal["low", "medium", "high"]


class OptimizationThresholds(BaseModel):
    """Configurable thresholds and observation window for deterministic rightsizing."""

    observation_days: int = Field(default=14, ge=1, le=90)
    idle_cpu_pct: float = Field(default=5.0, ge=0.0, le=50.0)
    underutilized_cpu_pct: float = Field(default=20.0, ge=1.0, le=70.0)
    overloaded_cpu_pct: float = Field(default=85.0, ge=50.0, le=100.0)
    underutilized_memory_pct: float = Field(default=25.0, ge=1.0, le=70.0)
    overloaded_memory_pct: float = Field(default=85.0, ge=50.0, le=100.0)
    require_tag_keys: list[str] = Field(default_factory=lambda: ["owner", "environment"])


class ResourceEvidenceInput(BaseModel):
    """Normalized resource evidence snapshot from inventory, monitoring, and billing."""

    resource_id: str
    resource_name: str
    provider: CloudProviderLiteral
    resource_type: str
    region: str = "unknown"
    status: str = "unknown"
    current_configuration: dict[str, Any] = Field(default_factory=dict)
    tags: dict[str, str] = Field(default_factory=dict)
    cpu_avg_pct: float | None = None
    memory_avg_pct: float | None = None
    storage_used_pct: float | None = None
    network_bytes_total: int | None = None
    telemetry_datapoints: int = 0
    is_attached: bool | None = None
    verified_monthly_cost_usd: Decimal | None = None
    recommended_configuration: dict[str, Any] | None = None
    recommended_monthly_cost_usd: Decimal | None = None


class ResourceOptimizationFinding(BaseModel):
    """Deterministic, advisory-only optimization recommendation."""

    finding_id: str
    category: Literal[
        "unused_idle_resource",
        "underutilized_resource",
        "overloaded_resource",
        "resource_rightsizing",
        "orphaned_resource",
        "oversized_compute",
        "idle_warehouse_cluster",
        "missing_tags_governance",
        "technical_debt",
        "lifecycle_configuration",
    ]
    provider: CloudProviderLiteral
    resource_id: str
    resource_name: str
    resource_type: str
    current_configuration: dict[str, Any]
    observed_evidence: dict[str, Any]
    issue: str
    recommended_configuration: dict[str, Any]
    estimated_monthly_savings_usd: Decimal | None = None
    confidence: ConfidenceLiteral
    evidence_coverage_pct: float
    risk: RiskLiteral
    implementation_steps: list[str]
    advisory_only: bool = True


class ResourceOptimizationReport(BaseModel):
    """Aggregated multi-cloud rightsizing & optimization report."""

    thresholds: OptimizationThresholds
    total_resources_evaluated: int
    findings_count: int
    total_supported_monthly_savings_usd: Decimal | None
    unsupported_savings_count: int
    findings: list[ResourceOptimizationFinding]


def _compute_evidence_coverage(item: ResourceEvidenceInput) -> float:
    signals = [
        item.cpu_avg_pct is not None,
        item.memory_avg_pct is not None,
        item.storage_used_pct is not None,
        item.network_bytes_total is not None,
        item.verified_monthly_cost_usd is not None,
    ]
    return round((sum(1 for s in signals if s) / len(signals)) * 100.0, 1)


def _supported_savings(
    current: Decimal | None,
    recommended: Decimal | None,
    fallback_ratio: Decimal | None = None,
) -> Decimal | None:
    if current is None:
        return None
    if recommended is not None:
        diff = current - recommended
        return diff.quantize(Decimal("0.01")) if diff > Decimal("0") else None
    if fallback_ratio is not None:
        return (current * fallback_ratio).quantize(Decimal("0.01"))
    return None


class UnifiedResourceOptimizationService:
    """Deterministic multi-cloud resource optimization and rightsizing evaluator."""

    def evaluate(
        self,
        resources: list[ResourceEvidenceInput],
        thresholds: OptimizationThresholds | None = None,
    ) -> ResourceOptimizationReport:
        cfg = thresholds or OptimizationThresholds()
        findings: list[ResourceOptimizationFinding] = []

        for item in resources:
            cov = _compute_evidence_coverage(item)
            rtype_l = item.resource_type.lower()
            status_l = item.status.lower()
            has_telemetry = (
                item.telemetry_datapoints > 0
                or item.cpu_avg_pct is not None
                or item.memory_avg_pct is not None
            )

            # 1. Orphaned resources (explicitly unattached disks / public IPs / snapshots)
            if item.is_attached is False:
                savings = _supported_savings(item.verified_monthly_cost_usd, Decimal("0.00"))
                findings.append(
                    ResourceOptimizationFinding(
                        finding_id=f"opt-orphan-{item.provider}-{item.resource_id}",
                        category="orphaned_resource",
                        provider=item.provider,
                        resource_id=item.resource_id,
                        resource_name=item.resource_name,
                        resource_type=item.resource_type,
                        current_configuration=item.current_configuration,
                        observed_evidence={"is_attached": False, "region": item.region},
                        issue=f"Unattached {item.resource_type} incurs ongoing storage/allocation charges with no active parent.",
                        recommended_configuration={
                            "action": "snapshot_and_archive_after_owner_signoff"
                        },
                        estimated_monthly_savings_usd=savings,
                        confidence="high",
                        evidence_coverage_pct=cov,
                        risk="low",
                        implementation_steps=[
                            "Confirm with workload owner that no disaster-recovery attachment is pending.",
                            "Take a verified snapshot or backup before deprovisioning.",
                            "Obtain human approval before removing the orphaned resource.",
                        ],
                    )
                )

            # 2. Idle Databricks warehouses / clusters
            if item.provider == "databricks" and any(
                k in rtype_l for k in ("warehouse", "cluster")
            ):
                auto_stop = item.current_configuration.get("auto_stop_mins")
                if status_l in ("idle", "running") and (auto_stop is None or int(auto_stop) > 10):
                    findings.append(
                        ResourceOptimizationFinding(
                            finding_id=f"opt-dbx-idle-{item.resource_id}",
                            category="idle_warehouse_cluster",
                            provider=item.provider,
                            resource_id=item.resource_id,
                            resource_name=item.resource_name,
                            resource_type=item.resource_type,
                            current_configuration=item.current_configuration,
                            observed_evidence={"status": item.status, "auto_stop_mins": auto_stop},
                            issue="Databricks compute has high or missing auto-termination window.",
                            recommended_configuration={
                                "auto_stop_mins": 5,
                                "enable_serverless_or_autoscale": True,
                            },
                            estimated_monthly_savings_usd=_supported_savings(
                                item.verified_monthly_cost_usd, item.recommended_monthly_cost_usd
                            ),
                            confidence="medium",
                            evidence_coverage_pct=cov,
                            risk="low",
                            implementation_steps=[
                                "Set auto-termination / auto-stop to 5-10 minutes.",
                                "Schedule periodic review with workspace admins before modifying cluster policy.",
                            ],
                        )
                    )

            # 3. CPU / Memory utilization analysis (NEVER recommend deletion when telemetry is missing)
            if has_telemetry:
                if (
                    item.cpu_avg_pct is not None
                    and item.cpu_avg_pct <= cfg.idle_cpu_pct
                    and item.telemetry_datapoints > 0
                ):
                    findings.append(
                        ResourceOptimizationFinding(
                            finding_id=f"opt-idle-{item.provider}-{item.resource_id}",
                            category="unused_idle_resource",
                            provider=item.provider,
                            resource_id=item.resource_id,
                            resource_name=item.resource_name,
                            resource_type=item.resource_type,
                            current_configuration=item.current_configuration,
                            observed_evidence={
                                "cpu_avg_pct": item.cpu_avg_pct,
                                "memory_avg_pct": item.memory_avg_pct,
                                "telemetry_datapoints": item.telemetry_datapoints,
                                "observation_days": cfg.observation_days,
                            },
                            issue=f"Observed CPU utilization ({item.cpu_avg_pct:.1f}%) is at or below idle threshold ({cfg.idle_cpu_pct}%).",
                            recommended_configuration=item.recommended_configuration
                            or {"action": "stop_or_downsize_after_review"},
                            estimated_monthly_savings_usd=_supported_savings(
                                item.verified_monthly_cost_usd, item.recommended_monthly_cost_usd
                            ),
                            confidence="high" if item.telemetry_datapoints >= 24 else "medium",
                            evidence_coverage_pct=cov,
                            risk="medium",
                            implementation_steps=[
                                "Verify scheduled batch/DR dependencies with the service owner.",
                                "Rightsize down one SKU tier or schedule off-hours stop.",
                            ],
                        )
                    )
                elif item.cpu_avg_pct is not None and item.cpu_avg_pct <= cfg.underutilized_cpu_pct:
                    findings.append(
                        ResourceOptimizationFinding(
                            finding_id=f"opt-rightsize-{item.provider}-{item.resource_id}",
                            category="resource_rightsizing",
                            provider=item.provider,
                            resource_id=item.resource_id,
                            resource_name=item.resource_name,
                            resource_type=item.resource_type,
                            current_configuration=item.current_configuration,
                            observed_evidence={
                                "cpu_avg_pct": item.cpu_avg_pct,
                                "memory_avg_pct": item.memory_avg_pct,
                                "observation_days": cfg.observation_days,
                            },
                            issue=f"Oversized compute: CPU avg {item.cpu_avg_pct:.1f}% <= {cfg.underutilized_cpu_pct}% threshold.",
                            recommended_configuration=item.recommended_configuration
                            or {"rightsize": "step_down_one_sku_tier"},
                            estimated_monthly_savings_usd=_supported_savings(
                                item.verified_monthly_cost_usd, item.recommended_monthly_cost_usd
                            ),
                            confidence="medium",
                            evidence_coverage_pct=cov,
                            risk="low",
                            implementation_steps=[
                                "Benchmark target smaller SKU in staging.",
                                "Apply SKU resize during an approved maintenance window.",
                            ],
                        )
                    )
                elif (
                    item.cpu_avg_pct is not None and item.cpu_avg_pct >= cfg.overloaded_cpu_pct
                ) or (
                    item.memory_avg_pct is not None
                    and item.memory_avg_pct >= cfg.overloaded_memory_pct
                ):
                    findings.append(
                        ResourceOptimizationFinding(
                            finding_id=f"opt-overload-{item.provider}-{item.resource_id}",
                            category="overloaded_resource",
                            provider=item.provider,
                            resource_id=item.resource_id,
                            resource_name=item.resource_name,
                            resource_type=item.resource_type,
                            current_configuration=item.current_configuration,
                            observed_evidence={
                                "cpu_avg_pct": item.cpu_avg_pct,
                                "memory_avg_pct": item.memory_avg_pct,
                                "observation_days": cfg.observation_days,
                            },
                            issue="Resource is operating near saturation (CPU or memory >= overload threshold).",
                            recommended_configuration=item.recommended_configuration
                            or {"scale": "enable_autoscale_or_scale_up"},
                            estimated_monthly_savings_usd=None,
                            confidence="high" if item.telemetry_datapoints >= 24 else "medium",
                            evidence_coverage_pct=cov,
                            risk="high",
                            implementation_steps=[
                                "Enable horizontal autoscaling or step up compute tier.",
                                "Review P95 latency and error rates after scaling.",
                            ],
                        )
                    )

            # 4. Missing tags & governance technical debt
            missing_tags = [k for k in cfg.require_tag_keys if not item.tags.get(k)]
            if missing_tags:
                findings.append(
                    ResourceOptimizationFinding(
                        finding_id=f"opt-tags-{item.provider}-{item.resource_id}",
                        category="missing_tags_governance",
                        provider=item.provider,
                        resource_id=item.resource_id,
                        resource_name=item.resource_name,
                        resource_type=item.resource_type,
                        current_configuration={"tags": item.tags},
                        observed_evidence={"missing_required_tags": missing_tags},
                        issue=f"Missing required FinOps governance tags: {', '.join(missing_tags)}.",
                        recommended_configuration={
                            "add_tags": dict.fromkeys(missing_tags, "<owner-value>")
                        },
                        estimated_monthly_savings_usd=None,
                        confidence="high",
                        evidence_coverage_pct=cov,
                        risk="low",
                        implementation_steps=[
                            "Assign owner and environment tags via IaC (Terraform/Bicep).",
                            "Enforce tag policy in audit-only mode before blocking.",
                        ],
                    )
                )

        supported_vals = [
            f.estimated_monthly_savings_usd
            for f in findings
            if f.estimated_monthly_savings_usd is not None
        ]
        total_savings = sum(supported_vals, Decimal("0.00")) if supported_vals else None
        unsupported_count = sum(1 for f in findings if f.estimated_monthly_savings_usd is None)

        return ResourceOptimizationReport(
            thresholds=cfg,
            total_resources_evaluated=len(resources),
            findings_count=len(findings),
            total_supported_monthly_savings_usd=total_savings,
            unsupported_savings_count=unsupported_count,
            findings=findings,
        )
