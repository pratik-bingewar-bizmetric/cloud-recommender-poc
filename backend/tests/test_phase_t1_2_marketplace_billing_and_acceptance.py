"""Phase T1.2 tests: Marketplace AI billing discovery, data quality, normalization, reconciliation & security."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from cloud_recommender.core.config import get_settings
from cloud_recommender.db.models import AwsAiBillingSnapshotModel
from cloud_recommender.db.session import RlsSession, set_tenant_context
from cloud_recommender.schemas.ai_token_finops import AwsControlledInferenceAcceptancePlan
from cloud_recommender.services.aws.operation_validator import (
    APPROVED_AWS_READ_ONLY_ACTIONS,
    validate_outbound_aws_request,
)
from cloud_recommender.services.aws.token_finops_service import (
    AwsAiTokenFinOpsService,
    classify_ai_billing_service,
    classify_usage_type_category,
    extract_model_alias_from_service_name,
    is_placeholder_value,
    is_streaming_usage_type,
    normalize_billing_usage_quantity,
    parse_billing_decimal,
    verify_billing_unit,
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


def test_dynamic_marketplace_ai_service_discovery_and_exclusion() -> None:
    bedrock_editions = [
        "Claude Opus 5 (Amazon Bedrock Edition)",
        "OpenAI GPT-6 Astra (Amazon Bedrock Edition)",
        "Claude Sonnet 4.5 (Amazon Bedrock Edition)",
        "Claude Haiku 4.5 (Amazon Bedrock Edition)",
        "Claude Sonnet 4 (Amazon Bedrock Edition)",
        "Claude Sonnet 4.6 (Amazon Bedrock Edition)",
        "Claude Sonnet 5 (Amazon Bedrock Edition)",
        "Future Model X (Amazon Bedrock Edition)",
        "Amazon Bedrock",
        "Amazon Bedrock Mantle",
    ]
    for svc in bedrock_editions:
        assert classify_ai_billing_service(svc) is True

    assert (
        extract_model_alias_from_service_name("Claude Opus 5 (Amazon Bedrock Edition)")
        == "Claude Opus 5"
    )
    assert (
        extract_model_alias_from_service_name("OpenAI GPT-6 Astra (Amazon Bedrock Edition)")
        == "OpenAI GPT-6 Astra"
    )

    unrelated = [
        "Snowflake (AWS Marketplace)",
        "Databricks Lakehouse Platform",
        "Palo Alto Networks VM-Series",
        "Amazon EC2",
        "Amazon S3",
    ]
    for svc in unrelated:
        assert classify_ai_billing_service(svc) is False


def test_placeholder_rejection_unit_verification_and_category_mapping() -> None:
    for raw in ("TBD", "see_usage_type_table", "<placeholder>", "N/A", "--", "", None):
        assert is_placeholder_value(raw) is True
        assert parse_billing_decimal(raw) is None

    assert parse_billing_decimal("48.4163") == Decimal("48.4163")

    # Generic 'Units' must NEVER be assumed to be million-tokens
    assert verify_billing_unit("Units") == "UNVERIFIED_UNIT"
    assert normalize_billing_usage_quantity(Decimal("55.619377"), "Units") is None

    # Verified million-token unit converts deterministically
    assert verify_billing_unit("1m-tokens") == "VERIFIED"
    assert normalize_billing_usage_quantity(Decimal("52.934811"), "1m-tokens") == 52934811

    assert classify_usage_type_category("USE1-CacheRead-Input-Tokens") == "cache_read"
    assert classify_usage_type_category("USE1-CacheWrite-1h-TTL-Tokens") == "ttl_cache_write"
    assert classify_usage_type_category("USE1-CacheWrite-Input-Tokens") == "cache_write"
    assert classify_usage_type_category("USE1-Output-Tokens") == "output"
    assert classify_usage_type_category("USE1-Input-Tokens") == "uncached_input"
    assert classify_usage_type_category("Requests-Count") == "non_token"

    assert is_streaming_usage_type("USE1-InvokeModelStreamingInference") is True
    assert is_streaming_usage_type("USE1-InvokeModelInference") is False


@pytest.mark.asyncio
async def test_september_reference_reconciliation_and_unpriced_newer_models(
    db_session: AsyncSession,
) -> None:
    conn_id = f"conn-t12-{uuid.uuid4().hex[:8]}"
    owner_key = f"t1:u1-{uuid.uuid4().hex[:6]}"
    p_start = datetime(2026, 9, 1, tzinfo=UTC)
    p_end = datetime(2026, 10, 1, tzinfo=UTC)

    rows = [
        AwsAiBillingSnapshotModel(
            id=uuid.uuid4(),
            owner_key=owner_key,
            tenant_id="t1",
            connection_id=conn_id,
            account_id="435305479688",
            service_name="Claude Opus 5 (Amazon Bedrock Edition)",
            usage_type="USE1-InvokeModelStreamingInference-CacheRead-Tokens",
            model_alias="Claude Opus 5",
            region="us-east-1",
            billing_period_start=p_start,
            billing_period_end=p_end,
            unit="1m-tokens",
            usage_quantity=Decimal("52.934811"),
            normalized_tokens=52934811,
            unblended_cost_usd=Decimal("32.5091"),
            blended_cost_usd=Decimal("32.5091"),
            currency="USD",
            is_estimated=False,
            cost_category="cache_read",
        ),
        AwsAiBillingSnapshotModel(
            id=uuid.uuid4(),
            owner_key=owner_key,
            tenant_id="t1",
            connection_id=conn_id,
            account_id="435305479688",
            service_name="Claude Opus 5 (Amazon Bedrock Edition)",
            usage_type="USE1-InvokeModelStreamingInference-Output-Tokens",
            model_alias="Claude Opus 5",
            region="us-east-1",
            billing_period_start=p_start,
            billing_period_end=p_end,
            unit="1m-tokens",
            usage_quantity=Decimal("1.000000"),
            normalized_tokens=1000000,
            unblended_cost_usd=Decimal("15.9072"),
            blended_cost_usd=Decimal("15.9072"),
            currency="USD",
            is_estimated=False,
            cost_category="token_compute",
        ),
        AwsAiBillingSnapshotModel(
            id=uuid.uuid4(),
            owner_key=owner_key,
            tenant_id="t1",
            connection_id=conn_id,
            account_id="435305479688",
            service_name="OpenAI GPT-6 Astra (Amazon Bedrock Edition)",
            usage_type="USE1-InvokeModelStreamingInference-CacheWrite-Tokens",
            model_alias="OpenAI GPT-6 Astra",
            region="us-east-1",
            billing_period_start=p_start,
            billing_period_end=p_end,
            unit="Units",
            usage_quantity=Decimal("1.684566"),
            normalized_tokens=None,
            unblended_cost_usd=Decimal("19.5390"),
            blended_cost_usd=Decimal("19.5390"),
            currency="USD",
            is_estimated=False,
            cost_category="cache_write",
        ),
        AwsAiBillingSnapshotModel(
            id=uuid.uuid4(),
            owner_key=owner_key,
            tenant_id="t1",
            connection_id=conn_id,
            account_id="435305479688",
            service_name="Claude Sonnet 4.5 (Amazon Bedrock Edition)",
            usage_type="USE1-InvokeModelInference-Input-Tokens",
            model_alias="Claude Sonnet 4.5",
            region="us-east-1",
            billing_period_start=p_start,
            billing_period_end=p_end,
            unit="1m-tokens",
            usage_quantity=Decimal("0.000442"),
            normalized_tokens=442,
            unblended_cost_usd=Decimal("0.0015"),
            blended_cost_usd=Decimal("0.0015"),
            currency="USD",
            is_estimated=False,
            cost_category="token_compute",
        ),
    ]
    await set_tenant_context(db_session, "t1")
    for r in rows:
        db_session.add(r)
    await db_session.commit()

    try:
        svc = AwsAiTokenFinOpsService()
        summary = await svc._load_billing_summary(
            db_session,
            owner_key=owner_key,
            connection_id=conn_id,
            date_range_preset="custom",
            start_date="2026-09-01",
            end_date="2026-10-01",
        )
        assert summary.has_billing_data is True
        assert summary.reconciled_total_unblended_usd == Decimal("67.9568")
        # Raw provider amounts are not stored for these fixtures: reconciliation is unavailable, never a fabricated zero.
        assert summary.reconciliation_difference_usd is None
        assert summary.reconciliation_status == "unavailable"
        assert summary.by_model["Claude Opus 5"] == Decimal("48.4163")
        assert summary.by_model["OpenAI GPT-6 Astra"] == Decimal("19.5390")
        assert summary.by_token_category["cache_read"] == Decimal("32.5091")
        assert summary.by_streaming_mode["Streaming"] == Decimal("67.9553")
        assert summary.by_streaming_mode["Non-Streaming"] == Decimal("0.0015")
        assert summary.total_billed_tokens == 53935253
        assert "kept unpriced" in summary.pricing_coverage_status
    finally:
        await set_tenant_context(db_session, "t1")
        await db_session.execute(
            delete(AwsAiBillingSnapshotModel).where(
                AwsAiBillingSnapshotModel.connection_id == conn_id
            )
        )
        await db_session.commit()


def test_security_audit_and_single_controlled_inference_plan() -> None:
    assert "bedrock:ListAgents" in APPROVED_AWS_READ_ONLY_ACTIONS
    assert "bedrock-agent:ListAgents" in APPROVED_AWS_READ_ONLY_ACTIONS
    assert "bedrock:ListKnowledgeBases" in APPROVED_AWS_READ_ONLY_ACTIONS
    assert "bedrock-agent:ListKnowledgeBases" in APPROVED_AWS_READ_ONLY_ACTIONS

    assert (
        validate_outbound_aws_request(
            "GET",
            "https://bedrock-agent.us-east-1.amazonaws.com/agents",
            service="bedrock-agent",
            region="us-east-1",
        )
        == "bedrock-agent:ListAgents"
    )

    with pytest.raises(PermissionError):
        validate_outbound_aws_request(
            "POST",
            "https://bedrock-runtime.eu-north-1.amazonaws.com/model/eu.amazon.nova-micro-v1:0/converse",
            service="bedrock-runtime",
            region="eu-north-1",
        )

    plan = AwsControlledInferenceAcceptancePlan()
    assert plan.region == "eu-north-1"
    assert plan.model_id == "eu.amazon.nova-micro-v1:0"
    assert plan.max_output_tokens == 8
    assert plan.request_limit == 1
    assert plan.finops_identity_remains_read_only is True
