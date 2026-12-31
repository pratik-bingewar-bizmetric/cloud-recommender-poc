"""Phase D9.6.2B — AWS Database & Redshift Serverless Intelligence Tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from cloud_recommender.core.config import get_settings
from cloud_recommender.db.models import (
    AwsDatabaseRecoveryPointModel,
    AwsDatabaseResourceModel,
)
from cloud_recommender.db.session import RlsSession, set_tenant_context
from cloud_recommender.schemas.aws_databases import (
    AwsDatabaseRecoveryPointItem,
    AwsRedshiftMetricSeries,
    AwsRedshiftServerlessNamespaceItem,
    AwsRedshiftServerlessWorkgroupItem,
)
from cloud_recommender.services.aws.database_service import (
    AwsDatabaseIntelligenceService,
    _classify_aws_error,
)
from cloud_recommender.services.aws.operation_validator import validate_outbound_aws_request


@pytest.fixture
async def db_session() -> AsyncSession:  # type: ignore[misc]
    settings = get_settings()
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    session_factory = async_sessionmaker(
        engine, expire_on_commit=False, sync_session_class=RlsSession
    )
    async with session_factory() as session:
        await set_tenant_context(session, "tenant-a")
        yield session
    await engine.dispose()


def test_operation_validator_allows_read_only_database_and_redshift_serverless_ops() -> None:
    validate_outbound_aws_request(
        method="POST",
        url="https://redshift-serverless.us-east-1.amazonaws.com/",
        service="redshift-serverless",
        region="us-east-1",
        headers={"X-Amz-Target": "RedshiftServerless.ListWorkgroups"},
        body="{}",
    )
    validate_outbound_aws_request(
        method="POST",
        url="https://redshift-serverless.us-east-1.amazonaws.com/",
        service="redshift-serverless",
        region="us-east-1",
        headers={"X-Amz-Target": "RedshiftServerless.ListRecoveryPoints"},
        body="{}",
    )
    validate_outbound_aws_request(
        method="POST",
        url="https://dynamodb.eu-north-1.amazonaws.com/",
        service="dynamodb",
        region="eu-north-1",
        headers={"X-Amz-Target": "DynamoDB_20120810.ListTables"},
        body="{}",
    )
    validate_outbound_aws_request(
        method="POST",
        url="https://rds.us-east-1.amazonaws.com/",
        service="rds",
        region="us-east-1",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        body="Action=DescribeDBInstances&Version=2014-10-31",
    )


def test_error_classification_distinguishes_access_region_and_api_errors() -> None:
    assert _classify_aws_error(RuntimeError("AccessDeniedException: 403")) == "ACCESS_RESTRICTED"
    assert (
        _classify_aws_error(RuntimeError("InvalidAction: not supported in region"))
        == "UNSUPPORTED_REGION"
    )
    assert _classify_aws_error(RuntimeError("ThrottlingException")) == "API_ERROR"


def test_governance_findings_and_cost_guardrails() -> None:
    svc = AwsDatabaseIntelligenceService(get_settings())
    wg = AwsRedshiftServerlessWorkgroupItem(
        workgroup_id="wg-1",
        workgroup_name="default-workgroup",
        namespace_name="default-namespace",
        region="us-east-1",
        status="AVAILABLE",
        base_capacity_rpu=4,
        publicly_accessible=True,
        enhanced_vpc_routing=False,
        tags=[],
    )
    ns = AwsRedshiftServerlessNamespaceItem(
        namespace_id="ns-1",
        namespace_name="default-namespace",
        region="us-east-1",
        status="AVAILABLE",
        db_name="dev",
        log_exports=[],
        tags=[],
    )
    findings = svc._build_governance_findings(
        workgroups=[wg],
        namespaces=[ns],
        usage_limits=[],
        metric_series=[
            AwsRedshiftMetricSeries(
                resource_id="default-workgroup",
                region="us-east-1",
                metric_name="ComputeSeconds",
                dimensions={"Workgroup": "default-workgroup"},
                dimension_scope="workgroup",
                statistic="Sum",
                collection_status="APPROVAL_REQUIRED",
            )
        ],
        include_metrics=False,
    )
    ids = {f.finding_id for f in findings}
    assert "db-tags-wg-default-workgroup" in ids
    assert "db-sec-public-default-workgroup" in ids
    assert "db-tags-ns-default-namespace" in ids
    assert "db-audit-logs-default-namespace" in ids
    assert "db-usage-limits-missing" in ids
    assert "db-telemetry-pending" in ids
    assert all(f.advisory_only for f in findings)

    cost = svc._build_cost_summary("435305479688")
    assert cost.billed_attribution_available is False
    assert cost.actual_billed_spend_usd is None
    assert any("baseCapacity * 24h" in n for n in cost.attribution_notes)


@pytest.mark.asyncio
async def test_database_persistence_dedup_and_tenant_isolation(
    db_session: AsyncSession,
) -> None:
    svc = AwsDatabaseIntelligenceService(get_settings())
    conn_a = str(uuid.uuid4())
    owner_a = f"tenant-a:user-{uuid.uuid4().hex[:6]}"
    owner_b = f"tenant-b:user-{uuid.uuid4().hex[:6]}"
    now = datetime(2026, 12, 3, 18, 0, tzinfo=UTC)

    wg = AwsRedshiftServerlessWorkgroupItem(
        workgroup_id="b9779835",
        workgroup_name="default-workgroup",
        namespace_name="default-namespace",
        region="us-east-1",
        status="AVAILABLE",
        base_capacity_rpu=4,
        publicly_accessible=True,
        tags=[],
    )
    ns = AwsRedshiftServerlessNamespaceItem(
        namespace_id="fe343c00",
        namespace_name="default-namespace",
        region="us-east-1",
        status="AVAILABLE",
        db_name="dev",
        log_exports=[],
        tags=[],
    )
    rp = AwsDatabaseRecoveryPointItem(
        service="redshift-serverless",
        region="us-east-1",
        namespace_name="default-namespace",
        item_type="recovery_point",
        item_id="rp-001",
        created_time=now,
        total_size_mb=16790.0,
    )

    try:
        # Persist twice -> idempotent dedup
        for _ in range(2):
            await svc._persist_intelligence(
                db_session,
                owner_key=owner_a,
                tenant_id="tenant-a",
                connection_id=conn_a,
                account_id="435305479688",
                other_resources=[],
                workgroups=[wg],
                namespaces=[ns],
                usage_limits=[],
                recovery_points=[rp],
                snapshots=[],
                metric_series=[],
                synced_at=now,
            )

        res_cnt = await db_session.scalar(
            select(func.count())
            .select_from(AwsDatabaseResourceModel)
            .where(AwsDatabaseResourceModel.connection_id == conn_a)
        )
        rp_cnt = await db_session.scalar(
            select(func.count())
            .select_from(AwsDatabaseRecoveryPointModel)
            .where(AwsDatabaseRecoveryPointModel.connection_id == conn_a)
        )
        assert res_cnt == 2
        assert rp_cnt == 1

        cached_a = await svc._load_persisted_intelligence(
            db_session,
            owner_key=owner_a,
            connection_id=conn_a,
            account_id="435305479688",
            regions=["us-east-1", "eu-north-1"],
        )
        assert cached_a is not None
        assert cached_a.data_source == "persisted_cache"
        assert len(cached_a.redshift_workgroups) == 1
        assert cached_a.redshift_workgroups[0].namespace_name == "default-namespace"
        assert len(cached_a.redshift_namespaces) == 1
        assert len(cached_a.recovery_points) == 1

        cached_b = await svc._load_persisted_intelligence(
            db_session,
            owner_key=owner_b,
            connection_id=conn_a,
            account_id="435305479688",
            regions=["us-east-1", "eu-north-1"],
        )
        assert cached_b is None
    finally:
        await db_session.execute(
            delete(AwsDatabaseRecoveryPointModel).where(
                AwsDatabaseRecoveryPointModel.connection_id == conn_a
            )
        )
        await db_session.execute(
            delete(AwsDatabaseResourceModel).where(AwsDatabaseResourceModel.connection_id == conn_a)
        )
        await db_session.commit()
