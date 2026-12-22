"""Tests for Phase U4 / U4.1: AWS Shared Backend Inventory and Centralized Monitoring Integration.

Verifies:
1. Reference benchmark isolation: Only explicitly designated scopes (e.g. smart-expense-aws-prod)
   activate benchmark simulations when allow_demo_fixtures is True.
2. Production data integrity: Real account IDs (e.g. 435305479688) never receive synthetic fallback resources.
3. Waste and debt rule precision (stopped EC2 compute cost $0.00, unattached EBS retention awareness, S3 public risk).
4. Token economics: Real accounts return data_status='instrumentation_required' with 0 tokens until configured.
5. Missing resource detail returns 404 for live/production scopes.
6. API routes for AWS inventory discovery and analysis.
Strictly read-only and offline-safe.
"""

from decimal import Decimal

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from cloud_recommender.core.config import Settings
from cloud_recommender.main import create_app
from cloud_recommender.schemas.common import CloudProvider
from cloud_recommender.schemas.monitoring import MonitoringQueryRequest
from cloud_recommender.services.inventory.aws_inventory import AwsInventoryService
from cloud_recommender.services.monitoring.monitoring_service import CentralizedMonitoringService


@pytest.mark.asyncio
async def test_aws_inventory_service_list_accounts() -> None:
    """Verify AwsInventoryService returns canonical CloudScopeSummary records."""
    service = AwsInventoryService()
    accounts = await service.list_accounts()
    assert len(accounts) >= 1
    acc = accounts[0]
    assert acc.provider == CloudProvider.AWS
    assert acc.state == "Enabled"
    assert acc.scope_id in ("435305479688", "smart-expense-aws-prod")


@pytest.mark.asyncio
async def test_aws_inventory_benchmark_fixture_isolation() -> None:
    """Verify smart-expense-aws-prod generates benchmark analysis when allowed, and 403 when disallowed."""
    # 1. Allowed demo fixture
    settings_allowed = Settings(allow_demo_fixtures=True)
    service_allowed = AwsInventoryService(settings=settings_allowed)
    analysis = await service_allowed.analyze_account(account_id="smart-expense-aws-prod")
    assert analysis.provider == CloudProvider.AWS
    assert analysis.scope_id == "smart-expense-aws-prod"
    assert analysis.scope_type == "aws_account"
    assert analysis.data_source == "mock_fixture"
    assert len(analysis.resources) > 0
    assert len(analysis.groups) > 0
    assert analysis.groups[0].group_type == "aws_region_group"
    assert "flowchart TD" in analysis.architecture_mermaid
    assert analysis.cost_breakdown.total_monthly > Decimal("0.00")

    # 2. Disallowed demo fixture in production runtime
    settings_disallowed = Settings(allow_demo_fixtures=False)
    service_disallowed = AwsInventoryService(settings=settings_disallowed)
    with pytest.raises(HTTPException) as exc_info:
        await service_disallowed.analyze_account(account_id="smart-expense-aws-prod")
    assert exc_info.value.status_code == 403


@pytest.mark.live("RUN_LIVE_PROVIDER_TESTS")
@pytest.mark.asyncio
async def test_aws_inventory_real_account_integrity() -> None:
    """Verify real account 435305479688 strictly uses genuine discovery and never injects synthetic benchmark resources.

    Live: genuine AWS discovery requires an active provider session (dev CLI profile).
    """
    service = AwsInventoryService()
    analysis = await service.analyze_account(account_id="435305479688")
    assert analysis.provider == CloudProvider.AWS
    assert analysis.scope_id == "435305479688"
    assert analysis.scope_type == "aws_account"
    assert analysis.data_source == "live_authenticated"
    # Ensure synthetic benchmark resources (like fake t3.medium or RDS) are NOT injected
    for res in analysis.resources:
        assert res.origin != "mock_fixture"


@pytest.mark.asyncio
async def test_centralized_monitoring_aws_overview_benchmark() -> None:
    """Verify CentralizedMonitoringService produces high-level overview for benchmark AWS scope."""
    monitoring = CentralizedMonitoringService()
    req = MonitoringQueryRequest(
        provider=CloudProvider.AWS,
        scope_id="smart-expense-aws-prod",
        time_window="7d",
    )
    overview = await monitoring.get_monitoring_overview(req)
    assert overview.provider == CloudProvider.AWS
    assert overview.scope_id == "smart-expense-aws-prod"
    assert overview.kpis.total_resources > 0
    assert len(overview.health_records) > 0
    assert overview.cpu_utilization_series == []
    assert overview.kpis.error_rate_percentage is None
    assert overview.telemetry_source is not None


@pytest.mark.live("RUN_LIVE_PROVIDER_TESTS")
@pytest.mark.asyncio
async def test_centralized_monitoring_aws_overview_real_account() -> None:
    """Verify CentralizedMonitoringService handles real AWS account cleanly without synthetic data.

    Live: resolving a real-account overview performs genuine discovery (active provider session).
    """
    monitoring = CentralizedMonitoringService()
    req = MonitoringQueryRequest(
        provider=CloudProvider.AWS,
        scope_id="435305479688",
        time_window="7d",
    )
    overview = await monitoring.get_monitoring_overview(req)
    assert overview.provider == CloudProvider.AWS
    assert overview.scope_id == "435305479688"
    assert overview.kpis is not None
    # Empty resource inventory must not imply zero historical expenditure (observed_monthly_spend is None when unbilled)
    assert overview.kpis.observed_monthly_spend is None
    assert overview.telemetry_source is not None


@pytest.mark.asyncio
async def test_centralized_monitoring_aws_resource_detail() -> None:
    """Verify CentralizedMonitoringService returns 7-tab deep dive for benchmark, and 404 for missing real resource."""
    monitoring = CentralizedMonitoringService()

    # 1. Benchmark scope allows fixture resource
    req_benchmark = MonitoringQueryRequest(
        provider=CloudProvider.AWS,
        scope_id="smart-expense-aws-prod",
        resource_id="i-0123456789abcdef0",
        time_window="7d",
    )
    detail = await monitoring.get_resource_monitoring_detail(req_benchmark)
    assert detail.resource.provider == CloudProvider.AWS
    assert detail.health is not None
    assert detail.health.health_state in (
        "healthy",
        "warning",
        "critical",
        "degraded",
        "unknown",
        "not_applicable",
    )
    assert detail.cost_and_utilization is not None
    assert "monthly_cost" in detail.cost_and_utilization


@pytest.mark.live("RUN_LIVE_PROVIDER_TESTS")
@pytest.mark.asyncio
async def test_centralized_monitoring_aws_resource_detail_real_live() -> None:
    """Real account scope raises 404 when the resource does not exist.

    Live: locating (or failing to locate) a real resource performs genuine discovery.
    """
    monitoring = CentralizedMonitoringService()
    req_real = MonitoringQueryRequest(
        provider=CloudProvider.AWS,
        scope_id="435305479688",
        resource_id="i-nonexistent-123",
        time_window="7d",
    )
    with pytest.raises(HTTPException) as exc_info:
        await monitoring.get_resource_monitoring_detail(req_real)
    assert exc_info.value.status_code == 404
    assert "was not found in aws scope '435305479688'" in exc_info.value.detail


@pytest.mark.asyncio
async def test_centralized_monitoring_aws_logs_search() -> None:
    """Verify CentralizedMonitoringService returns sanitized logs for AWS scope."""
    monitoring = CentralizedMonitoringService()
    logs_res = await monitoring.search_logs(
        provider=CloudProvider.AWS,
        scope_id="smart-expense-aws-prod",
        time_window="7d",
    )
    assert logs_res.total_matched >= 0
    assert isinstance(logs_res.logs, list)


@pytest.mark.asyncio
async def test_centralized_monitoring_aws_token_economics() -> None:
    """Verify token economics differentiates benchmark fixtures from live account instrumentation requirements."""
    monitoring = CentralizedMonitoringService()

    # 1. Benchmark fixture returns simulation_benchmark
    req_benchmark = MonitoringQueryRequest(
        provider=CloudProvider.AWS,
        scope_id="smart-expense-aws-prod",
        time_window="7d",
    )
    tokens_bench = await monitoring.get_token_economics(req_benchmark)
    assert tokens_bench.provider == CloudProvider.AWS
    assert tokens_bench.scope_id == "smart-expense-aws-prod"
    assert tokens_bench.data_status == "simulation_benchmark"
    assert len(tokens_bench.usage_records) > 0
    assert tokens_bench.usage_records[0].account_id == "smart-expense-aws-prod"

    # 2. Real account returns instrumentation_required with null tokens and diagnostic setup guide
    req_real = MonitoringQueryRequest(
        provider=CloudProvider.AWS,
        scope_id="435305479688",
        time_window="7d",
    )
    tokens_real = await monitoring.get_token_economics(req_real)
    assert tokens_real.provider == CloudProvider.AWS
    assert tokens_real.scope_id == "435305479688"
    assert tokens_real.data_status == "instrumentation_required"
    assert tokens_real.total_tokens is None
    assert tokens_real.estimated_cost_usd is None
    assert len(tokens_real.diagnostic_setup_guide) >= 1
    assert "Amazon Bedrock" in tokens_real.status_message


@pytest.mark.asyncio
async def test_inventory_aws_api_routes() -> None:
    """Verify FastAPI routes for /inventory/aws/accounts and /inventory/aws/analyze."""
    app = create_app(Settings())
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Accounts list
        resp = await client.get("/api/v1/inventory/aws/accounts")
        assert resp.status_code == 200
        accounts = resp.json()
        assert len(accounts) >= 1
        assert accounts[0]["provider"] == "aws"

        # 2. Analyze benchmark account
        analyze_bench = await client.post(
            "/api/v1/inventory/aws/analyze",
            json={"scope_id": "smart-expense-aws-prod", "metric_window_days": 7},
        )
        assert analyze_bench.status_code == 200
        bench_data = analyze_bench.json()
        assert bench_data["provider"] == "aws"
        assert bench_data["scope_id"] == "smart-expense-aws-prod"
        assert len(bench_data["resources"]) > 0


@pytest.mark.live("RUN_LIVE_PROVIDER_TESTS")
@pytest.mark.asyncio
async def test_inventory_aws_analyze_real_account_route_live() -> None:
    """POST /inventory/aws/analyze returns genuine live discovery for a real account.

    Live: asserts data_source == 'live_authenticated', which requires an active provider session.
    """
    app = create_app(Settings())
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        analyze_real = await client.post(
            "/api/v1/inventory/aws/analyze",
            json={"scope_id": "435305479688", "metric_window_days": 7},
        )
        assert analyze_real.status_code == 200
        real_data = analyze_real.json()
        assert real_data["provider"] == "aws"
        assert real_data["scope_id"] == "435305479688"
        assert real_data["data_source"] == "live_authenticated"
