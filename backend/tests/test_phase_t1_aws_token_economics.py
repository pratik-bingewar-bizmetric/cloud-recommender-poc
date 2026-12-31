"""Phase T1 — AWS AI Token Economics, Bedrock Pricing & Optimization Tests."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from cloud_recommender.core.config import get_settings
from cloud_recommender.db.models import AwsBedrockInvocationRecordModel
from cloud_recommender.db.session import RlsSession, set_tenant_context
from cloud_recommender.schemas.ai_token_finops import AwsAiCatalogSummary
from cloud_recommender.services.aws.operation_validator import validate_outbound_aws_request
from cloud_recommender.services.aws.token_finops_service import (
    AwsAiTokenFinOpsService,
    calculate_bedrock_cost,
    extract_bedrock_invocation_metadata,
)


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


def test_bedrock_decimal_pricing_cache_accounting_and_unpriced_null() -> None:
    # Nova Micro in eu-north-1 (including 'eu.' inference profile prefix)
    cost, st = calculate_bedrock_cost(
        model_id="eu.amazon.nova-micro-v1:0",
        region="eu-north-1",
        input_tokens=1000,
        output_tokens=500,
        cache_read_tokens=2000,
    )
    assert st == "PRICED"
    # (1000*0.035 + 500*0.14 + 2000*0.00875) / 1_000_000 = (35 + 70 + 17.5)/1e6 = 0.0001225 -> 0.000123
    assert cost == Decimal("0.000123")

    # Unpriced model returns None (never zero!)
    cost_unknown, st_unknown = calculate_bedrock_cost(
        model_id="custom.unknown-model-v9",
        region="eu-north-1",
        input_tokens=5000,
        output_tokens=1000,
    )
    assert st_unknown == "PRICING_UNAVAILABLE"
    assert cost_unknown is None


def test_invocation_log_extraction_excludes_validation_and_prompts() -> None:
    validation_ev = json.dumps(
        {
            "schemaType": "ModelInvocationLogTest",
            "eventType": "LoggingValidation",
            "modelId": "amazon.nova-micro-v1:0",
        }
    )
    assert extract_bedrock_invocation_metadata(validation_ev, 1733270000000, "eu-north-1") is None

    genuine_ev = json.dumps(
        {
            "requestId": "req-t1-001",
            "modelId": "eu.amazon.nova-micro-v1:0",
            "operation": "Converse",
            "accountId": "435305479688",
            "input": {
                "inputTokenCount": 1200,
                "cacheReadInputTokenCount": 400,
                "inputBodyJson": {"messages": [{"content": "CONFIDENTIAL_PROMPT_TEXT"}]},
            },
            "output": {
                "outputTokenCount": 300,
                "outputBodyJson": {"content": "CONFIDENTIAL_RESPONSE_TEXT"},
            },
        }
    )
    item = extract_bedrock_invocation_metadata(genuine_ev, 1733270000000, "eu-north-1")
    assert item is not None
    assert item.request_id == "req-t1-001"
    assert item.input_tokens == 1200
    assert item.output_tokens == 300
    assert item.cache_read_input_tokens == 400
    assert item.pricing_status == "PRICED"
    dumped = item.model_dump_json()
    assert "CONFIDENTIAL_PROMPT_TEXT" not in dumped
    assert "CONFIDENTIAL_RESPONSE_TEXT" not in dumped


def test_allowlist_blocks_invoke_model_and_permits_read_only_catalog() -> None:
    validate_outbound_aws_request(
        method="GET",
        url="https://bedrock.eu-north-1.amazonaws.com/foundation-models",
        service="bedrock",
        region="eu-north-1",
    )
    validate_outbound_aws_request(
        method="GET",
        url="https://bedrock.eu-north-1.amazonaws.com/inference-profiles?maxResults=50",
        service="bedrock",
        region="eu-north-1",
    )
    with pytest.raises(PermissionError):
        validate_outbound_aws_request(
            method="POST",
            url="https://bedrock-runtime.eu-north-1.amazonaws.com/model/amazon.nova-micro-v1:0/invoke",
            service="bedrock",
            region="eu-north-1",
            body="{}",
        )


def test_token_optimization_never_fabricates_savings() -> None:
    recs = AwsAiTokenFinOpsService.build_token_optimizations(
        invocations=[],
        catalog=[
            AwsAiCatalogSummary(
                region="eu-north-1",
                logging_configured=True,
                log_group_name="/aws/bedrock/finops-telemetry",
            )
        ],
    )
    assert len(recs) == 1
    assert recs[0].estimated_savings_usd is None
    assert recs[0].analysis_source == "deterministic_rules_v1"


@pytest.mark.asyncio
async def test_invocation_persistence_dedup_and_tenant_isolation(
    db_session: AsyncSession,
) -> None:
    svc = AwsAiTokenFinOpsService(get_settings())
    conn_a = str(uuid.uuid4())
    owner_a = f"tenant-a:user-{uuid.uuid4().hex[:6]}"
    owner_b = f"tenant-b:user-{uuid.uuid4().hex[:6]}"
    now = datetime(2026, 12, 4, 1, 0, tzinfo=UTC)

    ev = json.dumps(
        {
            "requestId": "req-dedup-001",
            "modelId": "eu.amazon.nova-micro-v1:0",
            "operation": "Converse",
            "input": {"inputTokenCount": 500},
            "output": {"outputTokenCount": 100},
        }
    )
    item = extract_bedrock_invocation_metadata(ev, int(now.timestamp() * 1000), "eu-north-1")
    assert item is not None

    try:
        await set_tenant_context(db_session, "tenant-a")
        for _ in range(2):
            await svc._persist_invocations(
                db_session,
                owner_key=owner_a,
                tenant_id="tenant-a",
                connection_id=conn_a,
                account_id="435305479688",
                invocations=[item],
                synced_at=now,
            )

        cnt = await db_session.scalar(
            select(func.count())
            .select_from(AwsBedrockInvocationRecordModel)
            .where(AwsBedrockInvocationRecordModel.connection_id == conn_a)
        )
        assert cnt == 1

        cached_a = await svc._load_persisted(
            db_session,
            owner_key=owner_a,
            tenant_id="tenant-a",
            connection_id=conn_a,
            account_id="435305479688",
            regions=["eu-north-1", "us-east-1"],
        )
        assert cached_a is not None
        assert cached_a.availability_state == "PERSISTED_DATA_AVAILABLE"
        assert cached_a.total_input_tokens == 500
        assert cached_a.reconciliation.double_counting_prevented is True

        cached_b = await svc._load_persisted(
            db_session,
            owner_key=owner_b,
            tenant_id="tenant-b",
            connection_id=conn_a,
            account_id="435305479688",
            regions=["eu-north-1", "us-east-1"],
        )
        assert cached_b is None
    finally:
        await set_tenant_context(db_session, "tenant-a")
        await db_session.execute(
            delete(AwsBedrockInvocationRecordModel).where(
                AwsBedrockInvocationRecordModel.connection_id == conn_a
            )
        )
        await db_session.commit()
