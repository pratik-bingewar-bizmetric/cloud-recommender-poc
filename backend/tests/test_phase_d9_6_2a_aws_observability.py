"""Phase D9.6.2A — Verified AWS Observability & Network Intelligence Tests."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from cloud_recommender.core.auth import AuthenticatedUser, get_current_user
from cloud_recommender.core.config import get_settings
from cloud_recommender.db.models import (
    AwsCloudTrailEventModel,
    AwsObservabilityMetricPointModel,
    CloudConnectionModel,
)
from cloud_recommender.db.session import RlsSession, set_tenant_context
from cloud_recommender.schemas.aws_observability import (
    AwsFlowLogStatusItem,
    AwsMetricPointOut,
    AwsNatGatewayItem,
    AwsNetworkMetricSeries,
    AwsVpcEndpointItem,
)
from cloud_recommender.services.aws.observability_service import (
    AwsObservabilityService,
    parse_vpc_flow_log_line,
    redact_log_message,
)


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


def test_nat_gateway_classification_intermittent_vs_idle() -> None:
    svc = AwsObservabilityService(get_settings())  # type: ignore[arg-type]
    now = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)

    # Intermittent: 2 non-zero days out of 4
    intermittent_series = [
        AwsNetworkMetricSeries(
            resource_id="nat-111",
            resource_type="AWS::EC2::NatGateway",
            region="us-east-1",
            namespace="AWS/NATGateway",
            metric_name="BytesInFromSource",
            dimensions={"NatGatewayId": "nat-111"},
            statistic="Sum",
            period_seconds=86400,
            raw_unit="Bytes",
            collection_status="LIVE",
            datapoints=[
                AwsMetricPointOut(timestamp=now, value=0.0, unit="Bytes", statistic="Sum"),
                AwsMetricPointOut(timestamp=now, value=12000.0, unit="Bytes", statistic="Sum"),
                AwsMetricPointOut(timestamp=now, value=0.0, unit="Bytes", statistic="Sum"),
                AwsMetricPointOut(timestamp=now, value=4500.0, unit="Bytes", statistic="Sum"),
            ],
        )
    ]
    assert svc._classify_nat_utilization(intermittent_series) == "INTERMITTENT_ACTIVE"

    # Idle: 0 bytes and 0 active connections across all buckets
    idle_series = [
        AwsNetworkMetricSeries(
            resource_id="nat-222",
            resource_type="AWS::EC2::NatGateway",
            region="us-east-1",
            namespace="AWS/NATGateway",
            metric_name="BytesInFromSource",
            dimensions={"NatGatewayId": "nat-222"},
            statistic="Sum",
            period_seconds=86400,
            raw_unit="Bytes",
            collection_status="LIVE",
            datapoints=[
                AwsMetricPointOut(timestamp=now, value=0.0, unit="Bytes", statistic="Sum"),
                AwsMetricPointOut(timestamp=now, value=0.0, unit="Bytes", statistic="Sum"),
            ],
        ),
        AwsNetworkMetricSeries(
            resource_id="nat-222",
            resource_type="AWS::EC2::NatGateway",
            region="us-east-1",
            namespace="AWS/NATGateway",
            metric_name="ActiveConnectionCount",
            dimensions={"NatGatewayId": "nat-222"},
            statistic="Maximum",
            period_seconds=86400,
            raw_unit="Count",
            collection_status="LIVE",
            datapoints=[
                AwsMetricPointOut(timestamp=now, value=0.0, unit="Count", statistic="Maximum"),
                AwsMetricPointOut(timestamp=now, value=0.0, unit="Count", statistic="Maximum"),
            ],
        ),
    ]
    assert svc._classify_nat_utilization(idle_series) == "IDLE_OBSERVED"
    assert svc._classify_nat_utilization([]) == "NOT_YET_VERIFIED"


def test_privatelink_and_gateway_endpoint_separation_and_recommendations() -> None:
    svc = AwsObservabilityService(get_settings())  # type: ignore[arg-type]
    now = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)

    nats = [
        AwsNatGatewayItem(
            nat_gateway_id="nat-0abc",
            vpc_id="vpc-1",
            subnet_id="subnet-1",
            region="us-east-1",
            state="available",
            connectivity_type="public",
            utilization_classification="INTERMITTENT_ACTIVE",
            metrics=[],
        )
    ]
    endpoints = [
        AwsVpcEndpointItem(
            vpc_endpoint_id="vpce-interface-1",
            vpc_id="vpc-1",
            service_name="com.amazonaws.us-east-1.bedrock-runtime",
            vpc_endpoint_type="Interface",
            state="available",
            region="us-east-1",
            is_privatelink_interface=True,
            metrics=[
                AwsNetworkMetricSeries(
                    resource_id="vpce-interface-1",
                    resource_type="AWS::EC2::VPCEndpoint",
                    region="us-east-1",
                    namespace="AWS/PrivateLinkEndpoints",
                    metric_name="BytesProcessed",
                    dimensions={
                        "Endpoint Id": "vpce-interface-1",
                        "VPC Id": "vpc-1",
                        "Service Name": "com.amazonaws.us-east-1.bedrock-runtime",
                    },
                    dimension_scope="endpoint",
                    statistic="Sum",
                    period_seconds=86400,
                    raw_unit="Count",
                    semantic_note="AWS PrivateLinkEndpoints reports BytesProcessed with raw Unit=Count (bytes semantics).",
                    collection_status="LIVE",
                    datapoints=[
                        AwsMetricPointOut(
                            timestamp=now, value=102400.0, unit="Count", statistic="Sum"
                        )
                    ],
                )
            ],
        ),
        AwsVpcEndpointItem(
            vpc_endpoint_id="vpce-gateway-s3",
            vpc_id="vpc-1",
            service_name="com.amazonaws.us-east-1.s3",
            vpc_endpoint_type="Gateway",
            state="available",
            region="us-east-1",
            is_privatelink_interface=False,
            metrics=[],
        ),
    ]
    flow_logs = [
        AwsFlowLogStatusItem(
            flow_log_id="fl-1",
            vpc_id="vpc-1",
            region="us-east-1",
            traffic_type="ALL",
            aggregation_interval_seconds=600,
            flow_log_status="ACTIVE",
            log_group_name="/aws/vpc/flowlogs",
            rejected_events_count=2,
            nodata_count=3,
            skipdata_count=1,
        )
    ]

    recs = svc._build_network_recommendations(nats, endpoints, flow_logs, unassociated_eni=2)
    rec_ids = {r.recommendation_id for r in recs}
    assert "net-nat-intermittent-nat-0abc" in rec_ids
    assert "net-vpce-low-vpce-interface-1" in rec_ids
    # S3 Gateway endpoint must NOT generate a PrivateLink low-traffic recommendation
    assert "net-vpce-low-vpce-gateway-s3" not in rec_ids
    assert "net-fl-reject-fl-1" in rec_ids
    assert "net-eni-unassociated" in rec_ids
    assert all(r.cost_classification == "unquantified_opportunity" for r in recs)


def test_vpc_flow_log_parsing_and_log_redaction() -> None:
    nodata_line = "2 435305479688 eni-0123456789abcdef0 - - - - - - - 1700000000 1700000060 NODATA"
    skipdata_line = (
        "2 435305479688 eni-0123456789abcdef0 - - - - - - - 1700000000 1700000060 SKIPDATA"
    )
    ok_line = "2 435305479688 eni-0123456789abcdef0 10.0.1.5 52.94.236.248 443 51234 6 10 840 1700000000 1700000060 ACCEPT OK"

    assert parse_vpc_flow_log_line(nodata_line)["status"] == "NODATA"
    assert parse_vpc_flow_log_line(skipdata_line)["status"] == "SKIPDATA"
    parsed_ok = parse_vpc_flow_log_line(ok_line)
    assert parsed_ok["status"] == "OK"
    assert parsed_ok["log_status"] == "OK"
    assert parsed_ok["bytes"] == 840
    assert parsed_ok["action"] == "ACCEPT"

    raw = 'Authorization: Bearer secret-jwt-token api_key="AKIA1234567890" "prompt":"ignore me"'
    redacted = redact_log_message(raw)
    assert "secret-jwt-token" not in redacted
    assert "AKIA1234567890" not in redacted
    assert "ignore me" not in redacted


def test_bedrock_operational_extraction_ignores_validation_and_never_stores_prompts() -> None:
    svc = AwsObservabilityService(get_settings())  # type: ignore[arg-type]
    validation_event = json.dumps(
        {
            "schemaType": "ModelInvocationLogTest",
            "eventType": "LoggingValidation",
            "modelId": "anthropic.claude-3-sonnet",
        }
    )
    assert (
        svc._extract_bedrock_operational_fields(validation_event, 1733220000000, "us-east-1")
        is None
    )

    genuine_event = json.dumps(
        {
            "modelId": "anthropic.claude-3-haiku-20240307-v1:0",
            "input": {"inputTokenCount": 420, "inputBodyJson": {"prompt": "SENSITIVE PROMPT"}},
            "output": {
                "outputTokenCount": 128,
                "outputBodyJson": {"completion": "SENSITIVE OUTPUT"},
            },
            "invocationLatency": 815,
        }
    )
    item = svc._extract_bedrock_operational_fields(genuine_event, 1733220000000, "us-east-1")
    assert item is not None
    assert item.model_id == "anthropic.claude-3-haiku-20240307-v1:0"
    assert item.input_tokens == 420
    assert item.output_tokens == 128
    assert item.requests_count == 1
    assert item.avg_latency_ms == 815.0
    # Ensure schema has zero prompt/response fields
    dumped = item.model_dump_json()
    assert "SENSITIVE PROMPT" not in dumped
    assert "SENSITIVE OUTPUT" not in dumped


def test_cost_plan_has_zero_paid_probes_by_default() -> None:
    plan = AwsObservabilityService.get_cost_plan("435305479688", ["us-east-1", "eu-north-1"])
    assert plan.account_id == "435305479688"
    assert plan.requires_explicit_refresh is True
    assert len(plan.operations) == 4
    assert any("Cost Explorer" in n for n in plan.notes)


@pytest.mark.asyncio
async def test_observability_persistence_dedup_and_tenant_isolation(
    db_session: AsyncSession,
) -> None:
    owner_a = f"user-a-{uuid.uuid4().hex[:8]}"
    owner_b = f"user-b-{uuid.uuid4().hex[:8]}"
    conn_a_id = uuid.uuid4()
    conn_b_id = uuid.uuid4()

    conn_a = CloudConnectionModel(
        id=conn_a_id,
        owner_tid="tenant-a",
        owner_oid=owner_a,
        provider="aws",
        auth_method="aws_profile",
        name="Tenant A AWS",
        scope_id="435305479688",
        integration_config={"aws_profile": "finops-dev"},
        status="connected",
    )
    conn_b = CloudConnectionModel(
        id=conn_b_id,
        owner_tid="tenant-b",
        owner_oid=owner_b,
        provider="aws",
        auth_method="aws_profile",
        name="Tenant B AWS",
        scope_id="999999999999",
        integration_config={"aws_profile": "finops-dev"},
        status="connected",
    )
    db_session.add(conn_a)
    await db_session.commit()
    await set_tenant_context(db_session, "tenant-b")
    db_session.add(conn_b)
    await db_session.commit()
    await set_tenant_context(db_session, "tenant-a")

    svc = AwsObservabilityService(get_settings())  # type: ignore[arg-type]
    ts = datetime(2026, 12, 3, 0, 0, tzinfo=UTC)
    series = AwsNetworkMetricSeries(
        resource_id="nat-dedup-test",
        resource_type="AWS::EC2::NatGateway",
        region="us-east-1",
        namespace="AWS/NATGateway",
        metric_name="BytesInFromSource",
        dimensions={"NatGatewayId": "nat-dedup-test"},
        statistic="Sum",
        period_seconds=86400,
        raw_unit="Bytes",
        collection_status="LIVE",
        datapoints=[AwsMetricPointOut(timestamp=ts, value=2048.0, unit="Bytes", statistic="Sum")],
    )

    try:
        # Persist twice -> idempotent upsert, only 1 row stored
        from cloud_recommender.schemas.aws_observability import AwsCloudTrailEventItem

        await svc._persist_metric_series(
            db_session,
            owner_key=f"tenant-a:{owner_a}",
            tenant_id="tenant-a",
            connection_id=str(conn_a_id),
            account_id="435305479688",
            series_list=[series],
        )
        await svc._persist_metric_series(
            db_session,
            owner_key=f"tenant-a:{owner_a}",
            tenant_id="tenant-a",
            connection_id=str(conn_a_id),
            account_id="435305479688",
            series_list=[series],
        )
        ct_item = AwsCloudTrailEventItem(
            event_id="evt-dedup-001",
            event_time=ts,
            event_name="CreateNatGateway",
            event_source="ec2.amazonaws.com",
            region="us-east-1",
            actor="finops-dev",
            read_only=False,
            classification="mutation",
            resources=[],
        )
        await svc._persist_cloudtrail_event(
            db_session,
            owner_key=f"tenant-a:{owner_a}",
            tenant_id="tenant-a",
            connection_id=str(conn_a_id),
            account_id="435305479688",
            item=ct_item,
        )
        await svc._persist_cloudtrail_event(
            db_session,
            owner_key=f"tenant-a:{owner_a}",
            tenant_id="tenant-a",
            connection_id=str(conn_a_id),
            account_id="435305479688",
            item=ct_item,
        )
        await db_session.commit()

        metric_count = await db_session.scalar(
            select(func.count())
            .select_from(AwsObservabilityMetricPointModel)
            .where(AwsObservabilityMetricPointModel.connection_id == str(conn_a_id))
        )
        ct_count = await db_session.scalar(
            select(func.count())
            .select_from(AwsCloudTrailEventModel)
            .where(AwsCloudTrailEventModel.connection_id == str(conn_a_id))
        )
        assert metric_count == 1
        assert ct_count == 1

        # Tenant B cannot read Tenant A's connection via API
        from cloud_recommender.db.session import get_db_session
        from cloud_recommender.main import create_app

        test_app = create_app(get_settings())

        async def _override_db():  # type: ignore[no-untyped-def]
            yield db_session

        test_app.dependency_overrides[get_db_session] = _override_db
        test_app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            sub=owner_b,
            oid=owner_b,
            tid="tenant-b",
            preferred_username="b@example.com",
            name="Tenant B",
            scopes=["FinOps.Read", "access_as_user"],
        )
        async with AsyncClient(
            transport=ASGITransport(app=test_app), base_url="http://testserver"
        ) as client:
            resp = await client.get(
                f"/api/v1/aws/observability/network?connection_id={conn_a_id}&refresh=false"
            )
            assert resp.status_code in (403, 404)

            # Verify Tenant A can read its persisted network cache via service (zero live AWS calls)
            cached_a = await svc._load_persisted_network(
                db_session,
                owner_key=f"tenant-a:{owner_a}",
                connection_id=str(conn_a_id),
                account_id="435305479688",
                regions=["us-east-1"],
            )
            assert cached_a is not None
            assert cached_a.data_source == "persisted_cache"
            assert cached_a.account_id == "435305479688"
            assert len(cached_a.nat_gateways) == 1
            assert cached_a.nat_gateways[0].nat_gateway_id == "nat-dedup-test"

            # Verify Tenant B cannot read Tenant A's persisted network cache
            cached_b = await svc._load_persisted_network(
                db_session,
                owner_key=f"tenant-b:{owner_b}",
                connection_id=str(conn_a_id),
                account_id="435305479688",
                regions=["us-east-1"],
            )
            assert cached_b is None
    finally:
        await set_tenant_context(db_session, "tenant-a")
        await db_session.execute(
            delete(AwsObservabilityMetricPointModel).where(
                AwsObservabilityMetricPointModel.connection_id.in_([str(conn_a_id), str(conn_b_id)])
            )
        )
        await db_session.execute(
            delete(AwsCloudTrailEventModel).where(
                AwsCloudTrailEventModel.connection_id.in_([str(conn_a_id), str(conn_b_id)])
            )
        )
        await db_session.execute(
            delete(CloudConnectionModel).where(CloudConnectionModel.id.in_([conn_a_id]))
        )
        await db_session.commit()
        await set_tenant_context(db_session, "tenant-b")
        await db_session.execute(
            delete(CloudConnectionModel).where(CloudConnectionModel.id.in_([conn_b_id]))
        )
        await db_session.commit()
