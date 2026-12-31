"""Phase T1.1 — Historical AI Billing, Unit Normalization, Mantle & Recovery Tests."""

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
from cloud_recommender.services.aws.token_finops_service import (
    MANTLE_METRIC_SPECS,
    RUNTIME_METRIC_SPECS,
    AwsAiTokenFinOpsService,
    build_approval_plans,
    calculate_cache_hit_ratio,
    normalize_billing_usage_quantity,
    reconcile_model_alias,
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


def test_token_unit_normalization_and_model_alias_reconciliation() -> None:
    assert normalize_billing_usage_quantity(Decimal("1500"), "tokens") == 1500
    assert normalize_billing_usage_quantity(Decimal("2.5"), "1k-tokens") == 2500
    assert normalize_billing_usage_quantity(Decimal("1.2"), "1m-tokens") == 1200000
    # Non-token units must return None (never mixed with token quantities)
    assert normalize_billing_usage_quantity(Decimal("50"), "Requests") is None
    assert normalize_billing_usage_quantity(Decimal("10"), "Images") is None
    assert normalize_billing_usage_quantity(Decimal("120"), "GB-Mo") is None

    assert reconcile_model_alias("USE1-ClaudeOpus5-Input-Tokens", "Amazon Bedrock") == "Claude Opus"
    assert (
        reconcile_model_alias("USE1-GPT6Astra-Input", "Bedrock Mantle")
        == "OpenAI on Bedrock Mantle"
    )
    assert reconcile_model_alias("EUN1-NovaMicro-Output", "Amazon Bedrock") == "Amazon Nova Micro"
    assert reconcile_model_alias("Unrelated-Storage", "Amazon S3") is None


def test_cache_efficiency_runtime_mantle_and_controlled_inference_plan() -> None:
    assert calculate_cache_hit_ratio(600, 400) == 0.4
    assert calculate_cache_hit_ratio(0, 0) is None

    assert "InputTokenCount" in RUNTIME_METRIC_SPECS
    assert "TotalInputTokens" in MANTLE_METRIC_SPECS
    assert "InputTokenCount" not in MANTLE_METRIC_SPECS

    plans = build_approval_plans("435305479688", ["us-east-1", "eu-north-1"])
    assert len(plans) == 3
    assert all(p.requires_explicit_approval for p in plans)

    inf_plan = AwsControlledInferenceAcceptancePlan()
    assert inf_plan.model_id == "eu.amazon.nova-micro-v1:0"
    assert inf_plan.region == "eu-north-1"
    assert inf_plan.api_operation == "bedrock-runtime:Converse"
    assert inf_plan.max_output_tokens == 8
    assert inf_plan.request_limit == 1
    assert inf_plan.finops_identity_remains_read_only is True


@pytest.mark.asyncio
async def test_billing_only_intelligence_and_tenant_isolation(
    db_session: AsyncSession,
) -> None:
    svc = AwsAiTokenFinOpsService(get_settings())
    conn_a = str(uuid.uuid4())
    owner_a = f"tenant-a:user-{uuid.uuid4().hex[:6]}"
    owner_b = f"tenant-b:user-{uuid.uuid4().hex[:6]}"
    p_start = datetime(2026, 9, 1, 0, 0, tzinfo=UTC)
    p_end = datetime(2026, 9, 30, 23, 59, tzinfo=UTC)

    row = AwsAiBillingSnapshotModel(
        id=uuid.uuid4(),
        tenant_id="tenant-a",
        owner_key=owner_a,
        connection_id=conn_a,
        account_id="435305479688",
        billing_period_start=p_start,
        billing_period_end=p_end,
        service_name="Amazon Bedrock",
        usage_type="USE1-Opus-Input-Tokens",
        model_alias="Claude Opus",
        region="us-east-1",
        unit="1K-Tokens",
        usage_quantity=Decimal("1000.000000"),
        normalized_tokens=1000000,
        unblended_cost_usd=Decimal("48.420000"),
        blended_cost_usd=Decimal("48.420000"),
        currency="USD",
        is_estimated=False,
        cost_category="token_compute",
    )
    await set_tenant_context(db_session, "tenant-a")
    db_session.add(row)
    await db_session.commit()

    try:
        res_a = await svc.get_token_economics(
            db_session,
            creds=None,
            owner_key=owner_a,
            tenant_id="tenant-a",
            connection_id=conn_a,
            account_id="435305479688",
            regions=["us-east-1", "eu-north-1"],
            date_range_preset="auto",  # latest available complete period (custom now requires explicit dates)
            refresh=False,
        )
        assert res_a.billing_summary.has_billing_data is True
        assert res_a.billing_coverage is not None and res_a.billing_coverage.auto_selected is True
        assert res_a.observed_billed_spend_usd == Decimal("48.420000")
        assert (
            res_a.billing_telemetry_banner
            == "Billing data available; operational token telemetry unavailable"
        )
        assert res_a.total_requests == 0

        res_b = await svc._load_persisted(
            db_session,
            owner_key=owner_b,
            tenant_id="tenant-b",
            connection_id=conn_a,
            account_id="435305479688",
            regions=["us-east-1", "eu-north-1"],
        )
        assert res_b is None
    finally:
        await set_tenant_context(db_session, "tenant-a")
        await db_session.execute(
            delete(AwsAiBillingSnapshotModel).where(
                AwsAiBillingSnapshotModel.connection_id == conn_a
            )
        )
        await db_session.commit()
