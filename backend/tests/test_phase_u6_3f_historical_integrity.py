"""U6.3F — Historical Evidence Recovery, Data Integrity & Non-Simulated Production Tests."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from cloud_recommender.core.config import get_settings
from cloud_recommender.db.models import AwsAiBillingSnapshotModel
from cloud_recommender.db.session import RlsSession, set_tenant_context
from cloud_recommender.schemas.aws import AwsResourceItem
from cloud_recommender.schemas.monitoring import CloudProvider, DiscoveredResource  # type: ignore[attr-defined]
from cloud_recommender.services.aws.auth_service import AwsCredentials
from cloud_recommender.services.aws.pricing_service import AwsPricingService
from cloud_recommender.services.azure_live.lifecycle import classify_subscription_state
from cloud_recommender.services.billing.azure_csv_importer import AzureBillingCsvImporter
from cloud_recommender.services.monitoring.monitoring_service import CentralizedMonitoringService


@pytest.fixture
async def db_session() -> AsyncSession:  # type: ignore[misc]
    settings = get_settings()
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    session_factory = async_sessionmaker(
        engine, expire_on_commit=False, sync_session_class=RlsSession
    )
    async with session_factory() as session:
        yield session
    await engine.dispose()


def test_azure_csv_import_idempotency_quarantine_and_null_tokens() -> None:
    importer = AzureBillingCsvImporter()
    sub_id = "9636348b-8445-4441-94d2-f6191f131721"
    csv_data = (
        "SubscriptionId,BillingPeriodStartDate,BillingPeriodEndDate,ResourceId,ServiceName,MeterId,MeterName,Quantity,UnitOfMeasure,CostInBillingCurrency,BillingCurrency,ChargeType\n"
        f"{sub_id},2026-09-01,2026-10-01,/subscriptions/{sub_id}/rg/ai1,Azure OpenAI,m1,GPT-4o Input,10.5,1M Tokens,26.25,USD,Usage\n"
        f"{sub_id},2026-09-01,2026-10-01,/subscriptions/{sub_id}/rg/vm1,Virtual Machines,m2,D2s v3,730,Hours,70.08,USD,Usage\n"
        f"other-sub-id,2026-09-01,2026-10-01,/subscriptions/other/rg/vm2,Virtual Machines,m3,D2s v3,10,Hours,1.00,USD,Usage\n"
        f"{sub_id},bad-date,2026-10-01,/subscriptions/{sub_id}/rg/vm3,Virtual Machines,m4,D2s v3,10,Hours,1.00,USD,Usage\n"
    )
    res1 = importer.import_csv(
        csv_data, owner_key="t1:u1", connection_id="conn-az", expected_subscription_id=sub_id
    )
    assert res1.imported_count == 2
    assert res1.quarantined_count == 2
    assert res1.total_actual_cost == Decimal("96.33")
    assert res1.total_ai_cost == Decimal("26.25")
    assert res1.total_verified_tokens == 10_500_000
    assert res1.source_provenance == "file_import"

    # Re-importing the exact same file skips duplicates
    res2 = importer.import_csv(
        csv_data, owner_key="t1:u1", connection_id="conn-az", expected_subscription_id=sub_id
    )
    assert res2.imported_count == 0
    assert res2.duplicate_skipped_count == 2

    # Unverified token unit keeps actual expenditure while leaving tokens NULL
    csv_unverified = (
        "SubscriptionId,BillingPeriodStartDate,BillingPeriodEndDate,ResourceId,ServiceName,MeterId,MeterName,Quantity,UnitOfMeasure,CostInBillingCurrency,BillingCurrency,ChargeType\n"
        f"{sub_id},2026-09-01,2026-10-01,/subscriptions/{sub_id}/rg/ai2,Azure OpenAI,m9,Custom Units,50,Units,12.00,USD,Usage\n"
    )
    res3 = importer.import_csv(
        csv_unverified, owner_key="t1:u2", connection_id="conn-az2", expected_subscription_id=sub_id
    )
    assert res3.imported_count == 1
    assert res3.total_ai_cost == Decimal("12.00")
    assert res3.total_verified_tokens is None


def test_disabled_subscription_and_no_synthetic_waveforms() -> None:
    lc = classify_subscription_state("Disabled")
    assert lc.supports_live_discovery is False
    assert lc.supports_financial_sync is False
    assert lc.historical_evidence_available is True

    svc = CentralizedMonitoringService()
    res = DiscoveredResource(
        resource_id="/subscriptions/sub1/rg/app1",
        resource_name="prod-app-1",
        native_resource_type="Microsoft.Web/serverfarms",
        canonical_service_id="app_service",
        service_category="compute",  # type: ignore[arg-type]
        parent_scope_id="sub1",
        provider=CloudProvider.AZURE,
        region="centralindia",
    )
    now = datetime.now(UTC)
    assert (
        svc._generate_metric_timeseries(
            [res],
            now - timedelta(hours=24),  # type: ignore[arg-type]
            now,
            "1h",  # type: ignore[arg-type]
            "cpu",
            CloudProvider.AZURE,
        )
        == []
    )
    assert (
        svc._generate_resource_deep_dive_metrics(
            res, now - timedelta(hours=24), now, "1h", CloudProvider.AZURE
        )
        == []
    )

    # Config has databricks_aws_cli_profile defined cleanly
    assert hasattr(get_settings(), "databricks_aws_cli_profile")


@pytest.mark.asyncio
async def test_aws_pricing_rejects_ambiguous_multi_product_response() -> None:
    class _AmbiguousTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            _ = request
            return httpx.Response(
                200,
                json={
                    "PriceList": [
                        json.dumps({"product": {"sku": "SKU1"}, "terms": {"OnDemand": {}}}),
                        json.dumps({"product": {"sku": "SKU2"}, "terms": {"OnDemand": {}}}),
                    ]
                },
            )

    svc = AwsPricingService()
    creds = AwsCredentials(access_key_id="AKIA_TEST", secret_access_key="SECRET_TEST")
    res = AwsResourceItem(
        resource_id="i-123",
        resource_name="test-ec2",
        resource_type="EC2 Instance",
        category="compute",
        account_id="435305479688",
        region="us-east-1",
    )
    async with httpx.AsyncClient(transport=_AmbiguousTransport()) as client:
        est = await svc._fetch_live_pricing(client, creds, res, "US East (N. Virginia)")
    assert est is None


@pytest.mark.asyncio
async def test_aws_offline_historical_billing_and_tenant_isolation(
    db_session: AsyncSession,
) -> None:
    from cloud_recommender.services.aws.token_finops_service import AwsAiTokenFinOpsService

    conn_id = f"conn-u63f-{uuid.uuid4().hex[:8]}"
    owner_a = f"u63f-a:{uuid.uuid4().hex[:6]}"
    owner_b = f"u63f-b:{uuid.uuid4().hex[:6]}"
    p_start = datetime(2026, 9, 1, tzinfo=UTC)
    p_end = datetime(2026, 10, 1, tzinfo=UTC)

    await set_tenant_context(db_session, "tenant-a")
    db_session.add(
        AwsAiBillingSnapshotModel(
            id=uuid.uuid4(),
            owner_key=owner_a,
            tenant_id="tenant-a",
            connection_id=conn_id,
            account_id="435305479688",
            service_name="Claude Opus 5 (Amazon Bedrock Edition)",
            usage_type="cache_read_tokens_standard",
            model_alias="Claude Opus 5",
            region="us-east-1",
            billing_period_start=p_start,
            billing_period_end=p_end,
            unit="1M tokens",
            usage_quantity=Decimal("10.0"),
            normalized_tokens=10_000_000,
            unblended_cost_usd=Decimal("6.14"),
            blended_cost_usd=Decimal("6.14"),
            currency="USD",
            is_estimated=False,
            cost_category="cache_read",
        )
    )
    await db_session.commit()

    try:
        svc = AwsAiTokenFinOpsService(get_settings())
        # Expired AWS credentials (creds=None) still serve authorized persisted data for owner_a
        res_a = await svc.get_token_economics(
            db_session,
            creds=None,
            owner_key=owner_a,
            tenant_id="tenant-a",
            connection_id=conn_id,
            account_id="435305479688",
            date_range_preset="auto",
            refresh=False,
        )
        assert res_a.billing_summary.has_billing_data is True
        assert res_a.observed_billed_spend_usd == Decimal("6.14")

        # Tenant B cannot access Tenant A historical records
        res_b = await svc.get_token_economics(
            db_session,
            creds=None,
            owner_key=owner_b,
            tenant_id="tenant-b",
            connection_id=conn_id,
            account_id="435305479688",
            date_range_preset="auto",
            refresh=False,
        )
        assert res_b.billing_summary.has_billing_data is False
    finally:
        await set_tenant_context(db_session, "tenant-a")
        await db_session.execute(
            delete(AwsAiBillingSnapshotModel).where(
                AwsAiBillingSnapshotModel.connection_id == conn_id
            )
        )
        await db_session.commit()
