"""U6.6 — Unified Multi-Cloud Resource Optimization & Rightsizing tests."""

from __future__ import annotations

from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient

from cloud_recommender.main import create_app
from cloud_recommender.services.workload_optimization.resource_optimization_service import (
    OptimizationThresholds,
    ResourceEvidenceInput,
    UnifiedResourceOptimizationService,
)


def test_multi_cloud_optimization_and_missing_telemetry_guardrail() -> None:
    svc = UnifiedResourceOptimizationService()
    resources = [
        # AWS EC2 underutilized with verified cost + recommended cost
        ResourceEvidenceInput(
            resource_id="i-0abc123",
            resource_name="api-worker-1",
            provider="aws",
            resource_type="ec2_instance",
            region="us-east-1",
            current_configuration={"instance_type": "m5.xlarge"},
            recommended_configuration={"instance_type": "m5.large"},
            tags={"owner": "platform"},
            cpu_avg_pct=12.0,
            telemetry_datapoints=48,
            verified_monthly_cost_usd=Decimal("140.00"),
            recommended_monthly_cost_usd=Decimal("70.00"),
        ),
        # Azure unattached disk (orphaned, no verified cost -> savings must be NULL)
        ResourceEvidenceInput(
            resource_id="disk-orphan-1",
            resource_name="old-data-disk",
            provider="azure",
            resource_type="managed_disk",
            region="centralindia",
            is_attached=False,
            tags={"owner": "data", "environment": "dev"},
            verified_monthly_cost_usd=None,
        ),
        # GCP VM overloaded
        ResourceEvidenceInput(
            resource_id="gcp-vm-1",
            resource_name="ml-scorer",
            provider="gcp",
            resource_type="compute_instance",
            region="us-central1",
            cpu_avg_pct=92.5,
            memory_avg_pct=88.0,
            telemetry_datapoints=72,
            tags={"owner": "ml", "environment": "prod"},
        ),
        # Resource with MISSING telemetry -> MUST NOT recommend deletion
        ResourceEvidenceInput(
            resource_id="i-no-telemetry",
            resource_name="silent-node",
            provider="aws",
            resource_type="ec2_instance",
            tags={"owner": "core", "environment": "prod"},
            cpu_avg_pct=None,
            telemetry_datapoints=0,
        ),
        # Databricks running warehouse with high auto_stop_mins
        ResourceEvidenceInput(
            resource_id="05ed10a52697a344",
            resource_name="Serverless Starter Warehouse",
            provider="databricks",
            resource_type="sql_warehouse",
            status="RUNNING",
            current_configuration={"auto_stop_mins": 30},
            tags={"owner": "bi", "environment": "dev"},
        ),
    ]

    report = svc.evaluate(resources, OptimizationThresholds(observation_days=14))
    assert report.total_resources_evaluated == 5
    cats = [f.category for f in report.findings]
    assert "resource_rightsizing" in cats
    assert "orphaned_resource" in cats
    assert "overloaded_resource" in cats
    assert "missing_tags_governance" in cats
    assert "idle_warehouse_cluster" in cats

    # Missing telemetry resource must never get deletion / unused_idle_resource
    no_tel_findings = [f for f in report.findings if f.resource_id == "i-no-telemetry"]
    assert no_tel_findings == []

    # Savings only from verified pricing (140 - 70 = 70.00); unpriced orphan stays None
    assert report.total_supported_monthly_savings_usd == Decimal("70.00")
    orphan = next(f for f in report.findings if f.resource_id == "disk-orphan-1")
    assert orphan.estimated_monthly_savings_usd is None
    assert all(f.advisory_only is True for f in report.findings)


@pytest.mark.asyncio
async def test_resource_rightsizing_api_endpoint() -> None:
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.post(
            "/api/v1/workload-optimization/resource-rightsizing",
            json={
                "resources": [
                    {
                        "resource_id": "vm-1",
                        "resource_name": "vm-1",
                        "provider": "azure",
                        "resource_type": "virtual_machine",
                        "cpu_avg_pct": 3.2,
                        "telemetry_datapoints": 30,
                        "tags": {},
                    }
                ]
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["total_resources_evaluated"] == 1
        assert body["findings_count"] == 2  # unused_idle_resource + missing_tags_governance
        assert body["total_supported_monthly_savings_usd"] is None

