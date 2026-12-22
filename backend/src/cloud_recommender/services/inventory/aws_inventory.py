"""Service discovering and analyzing AWS Account hierarchy and resources.

Follows the exact pattern of AzureInventoryService and GcpInventoryService.
Converts AWS discovered resources into normalized DiscoveredResource instances,
evaluates deterministic waste/technical debt findings via WasteAndTechnicalDebtEngine,
and builds canonical SubscriptionOrProjectAnalysis records for multi-cloud parity.
Strictly read-only and zero-execution.
"""

from __future__ import annotations

import os
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal

import structlog
from fastapi import HTTPException

from cloud_recommender.core.auth import owner_key_for
from cloud_recommender.core.config import Settings, get_settings

if TYPE_CHECKING:
    from cloud_recommender.core.auth import AuthenticatedUser
    from cloud_recommender.services.connections.connection_manager import ConnectionManager
from cloud_recommender.schemas.analysis import WorkloadAssumptions
from cloud_recommender.schemas.aws import AwsResourceItem
from cloud_recommender.schemas.common import CloudProvider, ServiceCategory
from cloud_recommender.schemas.inventory import (
    CloudScopeSummary,
    DiscoveredResource,
    HierarchyNode,
    ScopeCostGroup,
    SubscriptionOrProjectAnalysis,
    SubscriptionRecommendation,
)
from cloud_recommender.schemas.recommendation import CostBreakdown
from cloud_recommender.services.aws.auth_service import AwsAuthenticationError, AwsCredentials
from cloud_recommender.services.aws.connectivity_service import (
    AwsConnectivityService,
    get_aws_connectivity_service,
    resolve_authorized_aws_connection_and_credentials,
)
from cloud_recommender.services.aws.pricing_service import (
    AwsPricingService,
    get_aws_pricing_service,
)
from cloud_recommender.services.inventory.cost_evidence import build_cost_evidence, is_priced
from cloud_recommender.services.inventory.waste_debt_engine import (
    WasteAndTechnicalDebtEngine,
    get_aws_ebs_unit_rate,
)

logger = structlog.get_logger(__name__)


# AWS does not bill for these resource types (AWS pricing pages: IAM, VPC, subnets, route tables, security
# groups and internet gateways carry no charge), so a zero estimate is a verified fact, not a default.
AWS_NO_CHARGE_TYPES = frozenset(
    {
        "aws::iam::role",
        "aws::iam::policy",
        "aws::iam::user",
        "aws::ec2::vpc",
        "aws::ec2::subnet",
        "aws::ec2::routetable",
        "aws::ec2::securitygroup",
        "aws::ec2::internetgateway",
    }
)


AWS_TAGS_NOT_RETRIEVED_TYPES = frozenset(
    {
        "aws::iam::role",
        "aws::iam::policy",
        "aws::iam::user",
        "aws::s3::bucket",
        "aws::ec2::vpc",
        "aws::ec2::subnet",
        "aws::ec2::routetable",
    }
)


def price_aws_resource(
    resource_type: str, details: dict[str, Any], region: str
) -> tuple[Decimal, Literal["verified", "provisional", "bundled", "unpriced"], str, str | None]:
    """AWS-only pricing from AWS evidence. Never uses another provider's catalog and never invents usage.

    Returns (estimate, pricing_status, explanation, warning). An unpriced resource carries 0.00 only as a
    storage placeholder; callers must consult pricing_status and treat it as unknown.
    """
    t = resource_type.lower()
    if t in AWS_NO_CHARGE_TYPES:
        return Decimal("0.00"), "verified", "AWS does not charge for this resource type.", None
    if "volume" in t and details.get("size_gb") is not None:
        size_gb = Decimal(str(details["size_gb"]))
        vol_type = str(details.get("volume_type") or details.get("tier") or "gp3")
        ebs_rate, _ = get_aws_ebs_unit_rate(vol_type, region)
        cost = Decimal(str(round(float(size_gb * ebs_rate), 2)))
        return (
            cost,
            "provisional",
            f"{size_gb} GB x ${ebs_rate}/GB-month ({vol_type}, {region}); provisioned size only, snapshots and IOPS excluded.",
            None,
        )
    return (
        Decimal("0.00"),
        "unpriced",
        "",
        f"No pricing evidence for {resource_type}: its cost depends on usage (size, requests, instance type, state) that discovery does not provide.",
    )


class AwsInventoryService:
    """Service discovering and analyzing AWS account hierarchy, inventory, and cost rollups."""

    def __init__(
        self,
        settings: Settings | None = None,
        connectivity_service: AwsConnectivityService | None = None,
        pricing_service: AwsPricingService | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.connectivity_service = connectivity_service or get_aws_connectivity_service()
        self.pricing_service = pricing_service or get_aws_pricing_service()

    def _map_service_category(
        self, aws_type: str, raw_category: str | None = None
    ) -> ServiceCategory:
        """Map AWS resource type or category string to normalized ServiceCategory."""
        type_lower = aws_type.lower()
        if raw_category:
            cat_lower = raw_category.lower()
            if "compute" in cat_lower:
                return ServiceCategory.COMPUTE
            if "storage" in cat_lower:
                return ServiceCategory.STORAGE
            if "network" in cat_lower:
                return ServiceCategory.NETWORKING
            if "security" in cat_lower or "iam" in cat_lower:
                return ServiceCategory.SECURITY
            if "database" in cat_lower or "db" in cat_lower:
                return ServiceCategory.DATABASE
            if "ai" in cat_lower or "ml" in cat_lower:
                return ServiceCategory.AI_ML
            if "monitor" in cat_lower:
                return ServiceCategory.MONITORING

        if (
            "ec2" in type_lower
            or "lambda" in type_lower
            or "ecs" in type_lower
            or "eks" in type_lower
        ):
            return ServiceCategory.COMPUTE
        if "s3" in type_lower or "ebs" in type_lower or "volume" in type_lower:
            return ServiceCategory.STORAGE
        if "rds" in type_lower or "dynamodb" in type_lower:
            return ServiceCategory.DATABASE
        if (
            "vpc" in type_lower
            or "subnet" in type_lower
            or "route" in type_lower
            or "eip" in type_lower
        ):
            return ServiceCategory.NETWORKING
        if "iam" in type_lower or "kms" in type_lower or "secretsmanager" in type_lower:
            return ServiceCategory.SECURITY
        if "cloudwatch" in type_lower:
            return ServiceCategory.MONITORING

        return ServiceCategory.COMPUTE

    def _to_discovered_resource(
        self,
        item: AwsResourceItem,
        account_id: str,
        region: str,
        is_live: bool,
    ) -> DiscoveredResource:
        """Convert an AwsResourceItem into a normalized DiscoveredResource."""
        category = self._map_service_category(item.resource_type, item.category)
        clean_region = item.region or region
        res_name = item.resource_name or item.resource_id.split("/")[-1].split(":")[-1]

        # Cost is evidence-based (U6.3): per-type constants such as "$5.00 per S3 bucket" were removed
        # because nothing in discovery supports them (bucket size, requests and storage class are unknown).
        monthly_cost, pricing_status, cost_explanation, price_warning = price_aws_resource(
            item.resource_type, item.details, clean_region
        )

        canonical_id = f"aws-{category.value}-{res_name.lower().replace(' ', '-')}"

        cfg = dict(item.details)
        # Discovery lists these types without fetching their tags (IAM needs ListRoleTags, S3 needs
        # GetBucketTagging, ...). Empty tags therefore mean "not retrieved", not "untagged".
        if item.resource_type.lower() in AWS_TAGS_NOT_RETRIEVED_TYPES and not item.tags:
            cfg["tags_evidence"] = "not_retrieved"
        cfg["telemetry_source"] = (
            "Amazon CloudWatch & AWS Resource Discovery (Live Authenticated)"
            if is_live
            else "Amazon CloudWatch Simulation"
        )
        cfg["data_source"] = "live_authenticated" if is_live else "mock_fixture"

        return DiscoveredResource(
            provider=CloudProvider.AWS,
            resource_id=item.resource_id,
            resource_name=res_name,
            native_resource_type=item.resource_type,
            canonical_service_id=canonical_id,
            service_category=category,
            region=clean_region,
            sku_or_tier=item.details.get("instance_type") or item.details.get("tier"),
            parent_scope_id=account_id,
            account_id=account_id,  # type: ignore[call-arg]
            estimated_monthly_cost=monthly_cost,
            pricing_status=pricing_status,
            calculation_explanation=cost_explanation,
            missing_price_warning=price_warning,
            tags_or_labels=item.tags,
            configuration=cfg,
        )

    def _build_mermaid_diagram(
        self,
        account_name: str,
        groups: list[ScopeCostGroup],
    ) -> str:
        """Build renderable Mermaid flowchart illustrating AWS account inventory hierarchy."""
        lines = ["flowchart TD"]
        lines.append(f'  subgraph Account["AWS Account: {account_name}"]')
        for g_idx, group in enumerate(groups):
            g_node_id = f"G_{g_idx}"
            lines.append(f'    subgraph {g_node_id}["Region: {group.group_name}"]')
            for r_idx, r in enumerate(group.resources):
                r_code = f"res_{g_idx}_{r_idx}"
                clean_name = r.resource_name.replace('"', "'")
                lines.append(f'      {r_code}["{clean_name} (${r.estimated_monthly_cost:.2f}/mo)"]')
            lines.append("    end")
        lines.append("  end")
        return "\n".join(lines)

    async def list_accounts(
        self,
        *,
        owner_key: str | None = None,
        manager: ConnectionManager | None = None,
    ) -> list[CloudScopeSummary]:
        """List accessible AWS accounts from saved authorized connections or dev/benchmark fixtures."""
        if manager is not None and owner_key is not None:
            saved_conns = await manager.list(owner_key)
            aws_scopes: list[CloudScopeSummary] = []
            for conn in saved_conns:
                prov = str(
                    getattr(getattr(conn, "provider", ""), "value", getattr(conn, "provider", ""))
                ).lower()
                if prov != "aws":
                    continue
                raw_state = str(
                    getattr(conn, "status", None)
                    or getattr(conn, "state", "connected")
                    or "connected"
                ).lower()
                scope_state = (
                    "Enabled"
                    if raw_state
                    in (
                        "connected",
                        "enabled",
                        "active",
                        "partially_connected",
                        "partially connected",
                    )
                    else str(getattr(conn, "status", None) or getattr(conn, "state", "Enabled"))
                )
                aws_scopes.append(
                    CloudScopeSummary(
                        provider=CloudProvider.AWS,
                        scope_id=conn.scope_id,
                        display_name=conn.name or f"AWS Account ({conn.scope_id})",
                        state=scope_state,
                        data_source="live_authenticated",
                        tenant_or_org_id=(
                            getattr(conn, "tenant_or_org_id", None)
                            or getattr(conn, "credential_tenant_id", None)
                            or "aws-global"
                        ),
                    )
                )
            if aws_scopes:
                return aws_scopes

        try:
            env_profile = os.environ.get("AWS_PROFILE", "").strip()
            app_env = os.environ.get("APP_ENV", "development").strip().lower()
            if env_profile and app_env in ("development", "testing"):
                parsed = self.connectivity_service.auth_service.parse_profile_credentials(
                    env_profile
                )
                acct = parsed.get("account_id")
                if acct:
                    return [
                        CloudScopeSummary(
                            provider=CloudProvider.AWS,
                            scope_id=acct,
                            display_name=f"AWS Account ({acct})",
                            state="Enabled",
                            data_source="live_authenticated",
                            tenant_or_org_id="aws-global",
                        )
                    ]
        except Exception:
            pass

        env_acct = os.environ.get("AWS_ACCOUNT_ID")
        env_ak = os.environ.get("AWS_ACCESS_KEY_ID")
        if env_acct and env_ak:
            return [
                CloudScopeSummary(
                    provider=CloudProvider.AWS,
                    scope_id=env_acct,
                    display_name=f"AWS Account ({env_acct})",
                    state="Enabled",
                    data_source="live_authenticated",
                    tenant_or_org_id="aws-global",
                )
            ]

        # Explicit opt-in only: labelled demo fixture subscription
        if self.settings.allow_demo_fixtures:
            return [
                CloudScopeSummary(
                    provider=CloudProvider.AWS,
                    scope_id="smart-expense-aws-prod",
                    display_name="Smart Expense AWS (Reference Architecture Fixture)",
                    state="Enabled",
                    data_source="mock_fixture",
                    tenant_or_org_id="aws-global",
                )
            ]

        raise HTTPException(
            status_code=401,
            detail={
                "error_code": "MISSING_CREDENTIALS",
                "message": "AWS authentication required: no authorized AWS connection found. Connect an AWS account to continue.",
            },
        )

    def _build_benchmark_resources(self, account_id: str, region: str) -> list[DiscoveredResource]:
        """Construct realistic verified reference benchmark resources for offline evaluation."""
        return [
            DiscoveredResource(
                provider=CloudProvider.AWS,
                resource_id=f"arn:aws:ec2:{region}:{account_id}:instance/i-0123456789abcdef0",
                resource_name="aws-prod-api-worker",
                native_resource_type="AWS::EC2::Instance",
                canonical_service_id="aws-ec2-api-worker",
                service_category=ServiceCategory.COMPUTE,
                region=region,
                sku_or_tier="t3.large",
                parent_scope_id=f"arn:aws:iam::{account_id}:root",
                account_id=account_id,  # type: ignore[call-arg]
                estimated_monthly_cost=Decimal("60.74"),
                origin="mock_fixture",
                pricing_status="verified",
                tags_or_labels={"env": "production", "app": "cloud-recommender"},
                configuration={
                    "state": "running",
                    "instance_type": "t3.large",
                    "telemetry": {"avg_cpu_percent": 24.5, "peak_cpu_percent": 68.2},
                    "telemetry_source": "Amazon CloudWatch Simulation",
                    "data_source": "mock_fixture",
                },
            ),
            DiscoveredResource(
                provider=CloudProvider.AWS,
                resource_id=f"arn:aws:rds:{region}:{account_id}:db:aws-prod-postgres",
                resource_name="aws-prod-postgres",
                native_resource_type="AWS::RDS::DBInstance",
                canonical_service_id="aws-rds-postgres",
                service_category=ServiceCategory.DATABASE,
                region=region,
                sku_or_tier="db.t3.medium",
                parent_scope_id=f"arn:aws:iam::{account_id}:root",
                account_id=account_id,  # type: ignore[call-arg]
                estimated_monthly_cost=Decimal("78.11"),
                origin="mock_fixture",
                pricing_status="verified",
                tags_or_labels={"env": "production", "tier": "database"},
                configuration={
                    "engine": "postgres",
                    "multi_az": True,
                    "BackupRetentionPeriod": 7,
                    "telemetry_source": "Amazon CloudWatch Simulation",
                    "data_source": "mock_fixture",
                },
            ),
            DiscoveredResource(
                provider=CloudProvider.AWS,
                resource_id=f"arn:aws:s3:::{account_id}-prod-artifacts",
                resource_name=f"{account_id}-prod-artifacts",
                native_resource_type="AWS::S3::Bucket",
                canonical_service_id="aws-s3-artifacts",
                service_category=ServiceCategory.STORAGE,
                region=region,
                sku_or_tier="Standard",
                parent_scope_id=f"arn:aws:iam::{account_id}:root",
                account_id=account_id,  # type: ignore[call-arg]
                estimated_monthly_cost=Decimal("12.50"),
                origin="mock_fixture",
                pricing_status="verified",
                tags_or_labels={"env": "production"},
                configuration={
                    "public_access_block": {
                        "BlockPublicAcls": True,
                        "BlockPublicPolicy": True,
                        "IgnorePublicAcls": True,
                        "RestrictPublicBuckets": True,
                    },
                    "telemetry_source": "Amazon CloudWatch Simulation",
                    "data_source": "mock_fixture",
                },
            ),
            DiscoveredResource(
                provider=CloudProvider.AWS,
                resource_id=f"arn:aws:ec2:{region}:{account_id}:volume/vol-0987654321fedcba0",
                resource_name="vol-unattached-legacy",
                native_resource_type="AWS::EC2::Volume",
                canonical_service_id="aws-ebs-unattached",
                service_category=ServiceCategory.STORAGE,
                region=region,
                sku_or_tier="gp3",
                parent_scope_id=f"arn:aws:iam::{account_id}:root",
                account_id=account_id,  # type: ignore[call-arg]
                estimated_monthly_cost=Decimal("8.00"),
                origin="mock_fixture",
                pricing_status="verified",
                tags_or_labels={"status": "orphaned"},
                configuration={
                    "state": "available",
                    "size_gb": 100,
                    "attachment_state": "available",
                    "telemetry_source": "Amazon CloudWatch Simulation",
                    "data_source": "mock_fixture",
                },
            ),
        ]

    async def analyze_account(
        self,
        account_id: str,
        default_region: str = "eu-north-1",
        assumptions: WorkloadAssumptions | None = None,
        metric_window_days: int = 30,
        *,
        connection_id: str | None = None,
        owner_key: str | None = None,
        user: AuthenticatedUser | None = None,
        manager: ConnectionManager | None = None,
    ) -> SubscriptionOrProjectAnalysis:
        """Analyze AWS account inventory, price resources, and evaluate waste findings."""
        clean_account = account_id.strip()
        if not clean_account and not connection_id and manager is None:
            clean_account = "smart-expense-aws-prod"
        clean_region = default_region.strip() or "eu-north-1"
        assumptions = assumptions or WorkloadAssumptions(target_region=clean_region)

        # 1. Reference benchmark simulation handling (Isolated strictly to test/demo scopes)
        if clean_account in ("smart-expense-aws-prod", "benchmark-simulation-aws"):
            if not self.settings.allow_demo_fixtures:
                raise HTTPException(
                    status_code=403,
                    detail=f"Reference benchmark simulation for scope '{clean_account}' is disabled in production runtime.",
                )
            discovered_resources = self._build_benchmark_resources(clean_account, clean_region)
            is_live = False
            data_source: Literal["live_authenticated", "mock_fixture"] = "mock_fixture"
        else:
            # 2. Genuine discovery for real AWS accounts
            creds: AwsCredentials | None = None
            if manager is not None and (owner_key is not None or user is not None):
                eff_owner = owner_key or (owner_key_for(user) if user is not None else "")
                creds, record = await resolve_authorized_aws_connection_and_credentials(
                    manager=manager,
                    owner_key=eff_owner,
                    connection_id=connection_id,
                    account_id=clean_account or None,
                    user=user,
                    auth_service=self.connectivity_service.auth_service,
                )
                if record is not None:
                    if not clean_account and getattr(record, "scope_id", None):
                        clean_account = str(record.scope_id).strip()
                    if (
                        getattr(record, "credential_tenant_id", None)
                        and default_region == "eu-north-1"
                    ):
                        clean_region = str(record.credential_tenant_id).strip() or clean_region
                elif creds is not None and not clean_account and creds.account_id:
                    clean_account = creds.account_id

            try:
                discovery = await self.connectivity_service.discover_resources(
                    account_id=clean_account,
                    default_region=clean_region,
                    creds=creds,
                )
                raw_resources = discovery.resources
                is_live = True
                data_source = "live_authenticated"
            except AwsAuthenticationError as auth_err:
                if auth_err.error_code in (
                    "ACCESS_DENIED",
                    "FORBIDDEN",
                    "PERMISSION_DENIED",
                    "AWS_ACCESS_DENIED",
                ):
                    raise HTTPException(
                        status_code=403,
                        detail={
                            "error_code": "INSUFFICIENT_PERMISSIONS",
                            "message": f"AWS permission denied for account '{clean_account}'. Required read-only IAM permissions: ec2:Describe*, s3:List*, rds:Describe*.",
                        },
                    ) from auth_err
                if auth_err.error_code in (
                    "AUTHENTICATION_EXPIRED",
                    "AWS_SESSION_EXPIRED",
                    "AWS_STATIC_STS_EXPIRED",
                    "CREDENTIALS_EXPIRED",
                ):
                    raise HTTPException(
                        status_code=401,
                        detail={
                            "error_code": "CREDENTIALS_EXPIRED",
                            "message": f"AWS credentials for account '{clean_account}' have expired. Renew your connection credentials to continue.",
                        },
                    ) from auth_err
                if auth_err.error_code in (
                    "MISSING_CREDENTIALS",
                    "AWS_INVALID_CREDENTIALS",
                    "AWS_SIGNATURE_INVALID",
                    "AWS_SESSION_TOKEN_MISSING",
                ):
                    raise HTTPException(
                        status_code=401,
                        detail={
                            "error_code": auth_err.error_code,
                            "message": f"AWS credentials for account '{clean_account}' are missing or invalid. Update your saved connection credentials.",
                        },
                    ) from auth_err
                raise HTTPException(
                    status_code=401,
                    detail={
                        "error_code": auth_err.error_code,
                        "message": f"AWS authentication failed for account '{clean_account}'. Verify your saved connection credentials or IAM role trust.",
                    },
                ) from auth_err
            except Exception as exc:
                logger.warning(
                    "aws_inventory_discovery_failed",
                    account_id=clean_account,
                    error=str(exc),
                )
                raw_resources = []
                is_live = False
                data_source = (
                    "mock_fixture" if self.settings.allow_demo_fixtures else "live_authenticated"
                )

            # Map genuine resources without injecting synthetic ones
            discovered_resources = [
                self._to_discovered_resource(r, clean_account, clean_region, is_live)
                for r in raw_resources
            ]

        # 3. Group by Region / Domain
        region_groups: dict[str, list[DiscoveredResource]] = {}
        for r in discovered_resources:
            reg = r.region or clean_region
            region_groups.setdefault(reg, []).append(r)

        if not region_groups:
            region_groups[clean_region] = []

        cost_groups: list[ScopeCostGroup] = []
        for reg_name, reg_res in region_groups.items():
            # Priced resources only; unpriced resources are not zero-cost (see cost_evidence).
            subtotal = sum(
                (r.estimated_monthly_cost for r in reg_res if is_priced(r)), Decimal("0.00")
            )
            cost_groups.append(
                ScopeCostGroup(
                    group_id=f"arn:aws::::account/{clean_account}/region/{reg_name}",
                    group_name=reg_name,
                    group_type="aws_region_group",
                    location=reg_name,
                    resource_count=len(reg_res),
                    verified_monthly_subtotal=subtotal,
                    total_monthly=subtotal,
                    total_five_month=Decimal(str(round(float(subtotal) * 5.0, 2))),
                    total_annual=Decimal(str(round(float(subtotal) * 12.0, 2))),
                    resources=reg_res,
                )
            )

        # 4. Evaluate Waste and Technical Debt via WasteAndTechnicalDebtEngine
        waste_engine = WasteAndTechnicalDebtEngine(metric_window_days=metric_window_days)
        (
            waste_findings,
            tech_debt_items,
            tot_monthly_savings,
            tot_annual_savings,
            coverage_summary,
        ) = waste_engine.evaluate_scope(
            provider=CloudProvider.AWS,
            scope_id=clean_account,
            resources=discovered_resources,
            groups=cost_groups,
        )

        # 5. Build Hierarchy Nodes
        hierarchy_nodes = [
            HierarchyNode(
                node_id=f"arn:aws:iam::{clean_account}:root",
                name=f"AWS Account {clean_account}",
                node_type="aws_account",
                parent_id=None,
                state_or_status="ACTIVE",
                location=clean_region,
            )
        ]
        for g in cost_groups:
            hierarchy_nodes.append(
                HierarchyNode(
                    node_id=g.group_id,
                    name=g.group_name,
                    node_type="aws_region",
                    parent_id=f"arn:aws:iam::{clean_account}:root",
                    state_or_status="ACTIVE",
                    location=g.location,
                )
            )

        # 6. Mermaid Diagram
        mermaid_diag = self._build_mermaid_diagram(
            account_name=f"AWS Account {clean_account}",
            groups=cost_groups,
        )

        # 7. Recommendations
        recommendations: list[SubscriptionRecommendation] = []
        if any(w.category == "unattached_storage" for w in waste_findings):
            unattached_vols = [
                w.resource_id for w in waste_findings if w.category == "unattached_storage"
            ]
            recommendations.append(
                SubscriptionRecommendation(
                    id="rec-aws-unattached-ebs",
                    category="cost_optimization",
                    title="Decommission Unattached EBS Volumes",
                    target_resource_ids=unattached_vols,
                    target_resource_names=[r.split("/")[-1] for r in unattached_vols],
                    evidence=f"Discovered {len(unattached_vols)} unattached EBS volumes incurring unutilized storage fees.",
                    rationale="Unattached EBS volumes accrue persistent block storage costs without compute attachment. Taking a snapshot and deleting frees budget safely.",
                    estimated_monthly_impact=Decimal(
                        str(round(-1 * len(unattached_vols) * 8.00, 2))
                    ),
                    impact_type="monthly_savings",
                )
            )

        cost_evidence = build_cost_evidence(
            discovered_resources,
            pricing_sources=(
                ["AWS: no-charge resource types", "AWS EBS regional unit rates (offline reference)"]
                if data_source == "live_authenticated"
                else ["Labelled benchmark fixture"]
            ),
            notes=[
                "Actual AWS account spend comes from Cost Explorer, not from this inventory estimate.",
                "AWS AI (Bedrock) billing in Token Economics is a subset of account spend, not the account total.",
            ],
        )
        # Numeric compatibility field: the priced subtotal only. The complete total is cost_evidence.estimated_total.
        total_cost = cost_evidence.priced_subtotal or Decimal("0.00")
        cost_breakdown = CostBreakdown(
            subtotal=total_cost,
            total_monthly=total_cost,
            total_annual=Decimal(str(round(float(total_cost) * 12.0, 2))),
        )

        return SubscriptionOrProjectAnalysis(
            provider=CloudProvider.AWS,
            scope_id=clean_account,
            scope_name=f"AWS Account {clean_account}",
            scope_type="aws_account",
            tenant_or_org_id="aws-global",
            hierarchy_nodes=hierarchy_nodes,
            data_source=data_source,
            spend_label="estimated_public_list_pricing",
            actual_billed_monthly_spend=None,
            resource_count=len(discovered_resources),
            group_count=len(cost_groups),
            groups=cost_groups,
            resources=discovered_resources,
            cost_breakdown=cost_breakdown,
            cost_evidence=cost_evidence,
            pricing_provenance=[],
            architecture_mermaid=mermaid_diag,
            recommendations=recommendations,
            total_potential_monthly_savings=tot_monthly_savings,
            total_potential_annual_savings=tot_annual_savings,
            waste_findings=waste_findings,
            technical_debt_items=tech_debt_items,
            telemetry_coverage=coverage_summary,
            access_limitations=[
                "Read-only AWS connectivity enforced via SigV4 / local profile.",
                "CloudWatch Metrics and Cost Explorer data reflect observed IAM reader permissions.",
            ],
            assumptions=[
                "Only resources with AWS pricing evidence are priced; resources without it are unpriced (unknown), never zero.",
                f"EBS storage pricing evaluated with volume-type and region-specific rates ({clean_region}); empty inventory does not imply zero historical spend when billing evidence is unavailable.",
            ],
        )
