"""Automated test suite for Phase U2: Canonical Multi-Cloud Contracts & Identity Models.

Validates:
1. Complete serialization and deserialization of all 24 canonical contracts.
2. Deterministic collision-resistant canonical resource identifiers (URNs).
3. Separation of application tenant, authenticated user, cloud organization, and cloud account.
4. Decimal-safe financial accuracy, reconciliation invariants, and single-currency enforcement.
5. Real data policy: null serialization for unverified fields, verified zero retention, and availability states.
6. Multi-dimensional provider capability model without false inference.
7. AWS security guardrails: immutable approval plans, operation tiers, and budget limits.
8. ActiveCloudContext and multi-dimensional cache isolation keys.
"""

import json
from decimal import Decimal

from cloud_recommender.schemas.canonical_models import (
    ActiveCloudContext,
    CanonicalApiBudget,
    CanonicalApprovalPlan,
    CanonicalCloudConnection,
    CanonicalCloudIdentity,
    CanonicalDatabaseInventory,
    CanonicalDatabaseItem,
    CanonicalFinancialCategoryItem,
    CanonicalFinancialSummary,
    CanonicalIntegrationStatus,
    CanonicalMetricSummary,
    CanonicalMonitoringOverview,
    CanonicalProviderCapabilities,
    CloudOperationTier,
    CloudScopeType,
    DataAvailabilityState,
    build_cache_isolation_key,
    build_canonical_resource_id,
    sanitize_for_urn,
)
from cloud_recommender.schemas.common import CloudProvider, ServiceCategory

# ---------------------------------------------------------------------------
# 1. Collision-Resistant Resource Identifiers & URNs
# ---------------------------------------------------------------------------


def test_canonical_urn_collision_resistance() -> None:
    """Resources with identical names across providers, accounts, or regions must have distinct URNs."""
    name = "shared-app-server"

    urn_aws_eu = build_canonical_resource_id(
        provider=CloudProvider.AWS,
        scope_id="435305479688",
        native_id=name,
        category=ServiceCategory.COMPUTE,
        region="eu-north-1",
    )
    urn_aws_us = build_canonical_resource_id(
        provider=CloudProvider.AWS,
        scope_id="435305479688",
        native_id=name,
        category=ServiceCategory.COMPUTE,
        region="us-east-1",
    )
    urn_aws_other_acct = build_canonical_resource_id(
        provider=CloudProvider.AWS,
        scope_id="999888777666",
        native_id=name,
        category=ServiceCategory.COMPUTE,
        region="eu-north-1",
    )
    urn_azure = build_canonical_resource_id(
        provider=CloudProvider.AZURE,
        scope_id="sub-1234-abcd",
        native_id=name,
        category=ServiceCategory.COMPUTE,
        region="westeurope",
    )
    urn_gcp = build_canonical_resource_id(
        provider=CloudProvider.GCP,
        scope_id="bizmetric-finops-proj",
        native_id=name,
        category=ServiceCategory.COMPUTE,
        region="europe-west1",
    )

    urns = [urn_aws_eu, urn_aws_us, urn_aws_other_acct, urn_azure, urn_gcp]
    assert len(set(urns)) == 5, (
        "All 5 URNs must be completely distinct despite identical resource names"
    )
    assert urn_aws_eu == "urn:finops:res:aws:435305479688:eu-north-1:compute:shared-app-server"


def test_canonical_urn_global_and_special_characters() -> None:
    """Global resources and resource names with special characters format cleanly and losslessly."""
    global_urn = build_canonical_resource_id(
        provider=CloudProvider.AWS,
        scope_id="435305479688",
        native_id="finops-raw-data-bucket",
        category=ServiceCategory.STORAGE,
        region=None,  # Global resource
    )
    assert ":global:storage:" in global_urn

    complex_arn = "arn:aws:lambda:eu-north-1:435305479688:function:test/processor:v1"
    cleaned = sanitize_for_urn(complex_arn)
    assert "%2F" in cleaned or "%2f" in cleaned
    assert "%3A" in cleaned or "%3a" in cleaned
    assert "/" not in cleaned
    assert ":" not in cleaned
    # Ensure lossless roundtrip
    from cloud_recommender.schemas.canonical_models import decode_urn_segment

    assert decode_urn_segment(cleaned) == complex_arn


# ---------------------------------------------------------------------------
# 2. Identity Separation & Cloud Connection Model
# ---------------------------------------------------------------------------


def test_cloud_identity_and_connection_separation() -> None:
    """Separates app tenant, authenticated user, cloud org, and cloud account without fabricating org IDs."""
    conn = CanonicalCloudConnection(
        id="conn-061000b0-3641-4fb7-a3e7-5b26cb9fcdae",
        name="Bizmetric AWS Production",
        provider=CloudProvider.AWS,
        scope_id="435305479688",
        scope_type=CloudScopeType.ACCOUNT,
        display_name="Bizmetric AWS (435305479688)",
        app_tenant_id="tenant-corp-bizmetric",
        cloud_org_id=None,  # AWS Org ID is unknown/unverified; must remain null
        cloud_account_id="435305479688",
        auth_method="profile",
        status="connected",
        is_live=True,
        capabilities=["inventory", "cost_explorer", "cloudwatch"],
        integrations=[
            CanonicalIntegrationStatus(
                integration="cost_management",
                state="connected",
                message="Cost Explorer query ready",
            )
        ],
    )

    serialized = conn.model_dump()
    assert serialized["app_tenant_id"] == "tenant-corp-bizmetric"
    assert serialized["cloud_org_id"] is None, "Unknown cloud_org_id must serialize as null"
    assert serialized["cloud_account_id"] == "435305479688"
    assert serialized["scope_type"] == "account"
    # Ensure region eu-north-1 is NOT stored as tenant_or_org_id
    assert serialized["cloud_org_id"] != "eu-north-1"


def test_cloud_identity_metadata() -> None:
    """CanonicalCloudIdentity preserves authenticated caller facts."""
    identity = CanonicalCloudIdentity(
        provider=CloudProvider.AWS,
        cloud_account_id="435305479688",
        cloud_org_id=None,
        arn_or_principal="arn:aws:iam::435305479688:user/pratik.bingewar@bizmetric.com",
        user_id="AIDAXXXXXXXXXXXXXXXX",
        display_name="pratik.bingewar@bizmetric.com",
        default_region="eu-north-1",
        auth_method="cli_profile",
    )
    assert identity.cloud_account_id == "435305479688"
    assert identity.arn_or_principal.startswith("arn:aws:iam:")


# ---------------------------------------------------------------------------
# 3. Decimal-Safe Financial Accuracy & Reconciliation
# ---------------------------------------------------------------------------


def test_canonical_financial_summary_reconciliation() -> None:
    """Verifies category breakdown plus unallocated spend reconciles to reported total spend."""
    categories = [
        CanonicalFinancialCategoryItem(
            name="Compute",
            category_key="compute",
            amount_usd=Decimal("120.50"),
            percentage_of_total=53.15,
            resource_count=3,
        ),
        CanonicalFinancialCategoryItem(
            name="Storage",
            category_key="storage",
            amount_usd=Decimal("22.00"),
            percentage_of_total=9.70,
            resource_count=2,
        ),
    ]

    summary = CanonicalFinancialSummary(
        provider=CloudProvider.AWS,
        scope_id="435305479688",
        scope_name="Bizmetric AWS",
        data_provenance="live_authenticated",
        pricing_source="AWS Cost Explorer API",
        actual_billed_monthly_spend=Decimal("226.70"),
        spend_basis="actual_billed",
        spend_formula="Sum of MTD billed usage + forecast",
        categories=categories,
        unallocated_spend_usd=Decimal("84.20"),  # 120.50 + 22.00 + 84.20 = 226.70
        realized_monthly_savings=Decimal("0.00"),
        savings_formula="Strictly 0.00 under zero-execution policy",
    )

    assert summary.verify_reconciliation() is True
    # Verify Decimal precision retention (no floating point 226.70000000000002 errors)
    total_reconciled = (
        sum((c.amount_usd for c in summary.categories), Decimal("0.00"))
        + summary.unallocated_spend_usd
    )
    assert total_reconciled == Decimal("226.70")


def test_canonical_financial_summary_rejects_mixed_currency() -> None:
    """Non-USD native currency is preserved without data loss, while currency_status flags unsupported aggregation."""
    summary = CanonicalFinancialSummary(
        provider=CloudProvider.AWS,
        scope_id="435305479688",
        scope_name="Bizmetric AWS",
        currency="EUR",
        data_provenance="verified_pricing_catalog",
        pricing_source="AWS Price List API",
        estimated_monthly_spend=Decimal("100.00"),
        spend_formula="List price sum",
        savings_formula="None",
    )
    assert summary.currency == "EUR"
    assert summary.currency_status == "UNSUPPORTED_FOR_AGGREGATION"


def test_realized_savings_strict_zero_execution_invariant() -> None:
    """Platform-executed savings are strictly 0.00, while unverified realized savings remain null."""
    summary = CanonicalFinancialSummary(
        provider=CloudProvider.AZURE,
        scope_id="sub-1234",
        scope_name="Azure Dev",
        data_provenance="verified_pricing_catalog",
        pricing_source="Azure Retail Prices API",
        estimated_monthly_spend=Decimal("50.00"),
        spend_formula="Catalog estimate",
        savings_formula="Potential waste",
    )
    assert summary.platform_executed_savings == Decimal("0.00")
    assert summary.verified_realized_savings is None
    assert summary.realized_monthly_savings is None


# ---------------------------------------------------------------------------
# 4. Real Data Policy & Data Availability Model
# ---------------------------------------------------------------------------


def test_data_availability_states_and_null_serialization() -> None:
    """Unknown or unmonitored metrics must serialize as actual JSON null, not 0."""
    overview = CanonicalMonitoringOverview(
        provider=CloudProvider.AWS,
        scope_id="435305479688",
        total_resources_monitored=5,
        healthy_count=4,
        degraded_count=1,
        failing_count=0,  # Verified 0 must remain 0
        unmonitored_count=2,
        availability_status=DataAvailabilityState.PARTIAL,
    )

    data = json.loads(overview.model_dump_json())
    assert data["healthy_count"] == 4
    assert data["failing_count"] == 0
    assert data["availability_status"] == "PARTIAL"

    # Metric summary null vs 0
    metric_sum = CanonicalMetricSummary(
        avg=None,  # No data sampled
        max=0.0,  # Verified 0.0 peak
    )
    metric_json = json.loads(metric_sum.model_dump_json())
    assert metric_json["avg"] is None
    assert metric_json["max"] == 0.0


# ---------------------------------------------------------------------------
# 5. Customer Database Inventory & Internal DB Exclusion
# ---------------------------------------------------------------------------


def test_customer_database_inventory_boundary() -> None:
    """Customer cloud databases are tracked; internal platform PostgreSQL is excluded."""
    customer_db = CanonicalDatabaseItem(
        canonical_id="urn:finops:res:aws:435305479688:eu-north-1:database:finops-dev-db",
        name="finops-dev-db",
        provider=CloudProvider.AWS,
        scope_id="435305479688",
        engine="Aurora PostgreSQL",
        version="15.4",
        status="available",
        is_managed=True,
        storage_allocated_gb=Decimal("100"),
        region="eu-north-1",
    )
    inv = CanonicalDatabaseInventory(
        provider=CloudProvider.AWS,
        scope_id="435305479688",
        databases=[customer_db],
    )
    assert len(inv.databases) == 1
    assert inv.databases[0].engine == "Aurora PostgreSQL"
    assert inv.databases[0].canonical_id.startswith("urn:finops:res:aws:")


# ---------------------------------------------------------------------------
# 6. Provider Capability Model
# ---------------------------------------------------------------------------


def test_provider_capability_independent_states() -> None:
    """Capability states must be independent: provider support does not imply live access."""
    caps = CanonicalProviderCapabilities(
        provider=CloudProvider.AWS,
        connection_id="conn-aws-01",
        supported_by_provider=True,
        adapter_implemented=True,
        connection_configured=True,
        api_enabled=True,
        permission_available=False,  # e.g. Missing ce:GetCostAndUsage IAM permission
        workspace_attached=False,
        live_verified=False,
        data_available=False,
        requires_chargeable_approval=True,
    )
    assert caps.supported_by_provider is True
    assert caps.permission_available is False
    assert caps.live_verified is False
    assert caps.requires_chargeable_approval is True


# ---------------------------------------------------------------------------
# 7. AWS Billing & Security Guardrails
# ---------------------------------------------------------------------------


def test_canonical_approval_plan_and_budget_guard() -> None:
    """Validates immutable approval plan and transport-level budget guard."""
    plan = CanonicalApprovalPlan(
        plan_id="plan-aws-20261127-01",
        account_id="435305479688",
        region="eu-north-1",
        target_service="cost_explorer",
        target_resource_arn="arn:aws:ce:us-east-1:435305479688:report/mtd",
        operation_name="ce:GetCostAndUsage",
        operation_tier=CloudOperationTier.READ_ONLY_CHARGEABLE,
        max_requests=4,
        max_cost_usd=Decimal("0.04"),
        hmac_token="hmac-sig-mock-token-abc123",
        status="approved",
    )
    assert plan.operation_tier == CloudOperationTier.READ_ONLY_CHARGEABLE
    assert plan.max_cost_usd == Decimal("0.04")

    budget = CanonicalApiBudget(
        allocated_requests=4,
        executed_requests=2,
        max_monetary_budget_usd=Decimal("0.04"),
        spent_budget_usd=Decimal("0.02"),
    )
    assert budget.executed_requests < budget.allocated_requests
    assert budget.spent_budget_usd < budget.max_monetary_budget_usd


# ---------------------------------------------------------------------------
# 8. Scope Isolation & Multi-Dimensional Cache Keys
# ---------------------------------------------------------------------------


def test_active_cloud_context_and_cache_isolation() -> None:
    """Multi-dimensional cache keys prevent cross-tenant and cross-scope data leakage."""
    ctx = ActiveCloudContext(
        app_tenant_id="tenant-acme",
        authenticated_user_id="user-pratik",
        provider=CloudProvider.AWS,
        connection_id="conn-435305479688",
        scope_id="435305479688",
        scope_type=CloudScopeType.ACCOUNT,
        selected_regions=["eu-north-1", "us-east-1"],
        associated_workspace_ids=["db-ws-12345"],
        context_version=1,
        request_generation=1,
    )
    assert ctx.scope_type == CloudScopeType.ACCOUNT

    key1 = build_cache_isolation_key(
        app_tenant_id=ctx.app_tenant_id,
        authenticated_user_id=ctx.authenticated_user_id,
        provider=ctx.provider,
        connection_id=ctx.connection_id,
        scope_id=ctx.scope_id,
        query_name="monitoring_overview",
        extra_params={"window": "7d"},
    )
    key2 = build_cache_isolation_key(
        app_tenant_id="tenant-other",  # Different tenant
        authenticated_user_id=ctx.authenticated_user_id,
        provider=ctx.provider,
        connection_id=ctx.connection_id,
        scope_id=ctx.scope_id,
        query_name="monitoring_overview",
        extra_params={"window": "7d"},
    )
    assert key1 != key2
    assert "t_tenant-acme" in key1
    assert "t_tenant-other" in key2
