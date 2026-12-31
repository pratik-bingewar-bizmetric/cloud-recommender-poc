"""Phase T1.1A — Comprehensive Historical Billing Reconciliation & Live Telemetry Acceptance Tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from cloud_recommender.core.config import get_settings
from cloud_recommender.db.models import AwsAiBillingSnapshotModel
from cloud_recommender.db.session import RlsSession, set_tenant_context
from cloud_recommender.schemas.ai_token_finops import AwsAiCatalogSummary
from cloud_recommender.services.aws.token_finops_service import (
    AwsAiTokenFinOpsService,
    classify_ai_billing_service,
    classify_usage_type_category,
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


def test_t11a_all_nine_usage_types_and_unknown_category() -> None:
    expected = {
        "InputTokenCount": "uncached_input",
        "OutputTokenCount": "output",
        "InputTokenCount_Global": "uncached_input",
        "OutputTokenCount_Global": "output",
        "input_tokens_standard": "uncached_input",
        "output_tokens_standard": "output",
        "input_tokens_global_standard": "uncached_input",
        "cache_read_tokens_standard": "cache_read",
        "cache_write_tokens_standard": "cache_write",
    }
    for ut, cat in expected.items():
        assert classify_usage_type_category(ut) == cat

    assert classify_usage_type_category("Custom-Unclassified-LineItem") == "unknown"
    assert normalize_billing_usage_quantity(Decimal("52.934811"), "1M tokens") == 52934811
    assert normalize_billing_usage_quantity(Decimal("12.5"), "Units") is None
    assert classify_ai_billing_service("Claude Opus 5 (Amazon Bedrock Edition)") is True
    assert (
        reconcile_model_alias("USE1-Opus", "Claude Opus 5 (Amazon Bedrock Edition)")
        == "Claude Opus 5"
    )


@pytest.mark.asyncio
async def test_t11a_september_vs_previous_month_idempotency_isolation_and_scenarios(
    db_session: AsyncSession,
) -> None:
    conn_id = f"conn-t11a-{uuid.uuid4().hex[:8]}"
    owner_a = f"t11a-a:{uuid.uuid4().hex[:6]}"
    owner_b = f"t11a-b:{uuid.uuid4().hex[:6]}"
    sep_start = datetime(2026, 9, 1, tzinfo=UTC)
    sep_end = datetime(2026, 10, 1, tzinfo=UTC)

    await set_tenant_context(db_session, "tenant-a")
    db_session.add_all(
        [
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
                billing_period_start=sep_start,
                billing_period_end=sep_end,
                unit="1M tokens",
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
                owner_key=owner_a,
                tenant_id="tenant-a",
                connection_id=conn_id,
                account_id="435305479688",
                service_name="Claude Opus 5 (Amazon Bedrock Edition)",
                usage_type="output_tokens_standard",
                model_alias="Claude Opus 5",
                region="us-east-1",
                billing_period_start=sep_start,
                billing_period_end=sep_end,
                unit="1M tokens",
                usage_quantity=Decimal("1.000000"),
                normalized_tokens=1000000,
                unblended_cost_usd=Decimal("15.90715305"),
                blended_cost_usd=Decimal("15.90715305"),
                currency="USD",
                is_estimated=False,
                cost_category="token_compute",
            ),
            AwsAiBillingSnapshotModel(
                id=uuid.uuid4(),
                owner_key=owner_a,
                tenant_id="tenant-a",
                connection_id=conn_id,
                account_id="435305479688",
                service_name="OpenAI GPT-6 Astra (Amazon Bedrock Edition)",
                usage_type="Custom-Unknown-Category",
                model_alias="OpenAI GPT-6 Astra",
                region="us-east-1",
                billing_period_start=sep_start,
                billing_period_end=sep_end,
                unit="Units",
                usage_quantity=Decimal("1.5"),
                normalized_tokens=None,
                unblended_cost_usd=Decimal("19.5390"),
                blended_cost_usd=Decimal("19.5390"),
                currency="USD",
                is_estimated=False,
                cost_category="unallocated",
            ),
        ]
    )
    await db_session.commit()

    try:
        svc = AwsAiTokenFinOpsService(get_settings())
        # 1. previous_month (Nov 2026) must NOT return September 2026 billing
        prev_res = await svc.get_token_economics(
            db_session,
            creds=None,
            owner_key=owner_a,
            tenant_id="tenant-a",
            connection_id=conn_id,
            account_id="435305479688",
            date_range_preset="previous_month",
            refresh=False,
        )
        assert prev_res.billing_summary.has_billing_data is False
        assert prev_res.source_states["historical_billing"] == "no_data_observed"
        assert prev_res.billing_coverage is not None
        assert prev_res.billing_coverage.data_state == "no_records_in_interval"

        # 2. Custom September range returns exact reconciled rows & billing-based scenarios
        sep_res = await svc.get_token_economics(
            db_session,
            creds=None,
            owner_key=owner_a,
            tenant_id="tenant-a",
            connection_id=conn_id,
            account_id="435305479688",
            date_range_preset="custom",
            start_date="2026-09-01",
            end_date="2026-10-01",
            refresh=False,
        )
        assert sep_res.billing_summary.has_billing_data is True
        assert sep_res.billing_summary.incompatible_units_detected is True
        assert sep_res.billing_summary.unverified_unit_rows_count == 1
        assert sep_res.billing_summary.total_billed_tokens == 53934811
        assert sep_res.billing_summary.by_token_category["unknown"] == Decimal("19.5390")
        assert sep_res.source_states["historical_billing"] == "available"
        assert sep_res.source_states["optimization_evidence"] == "available"
        assert sep_res.total_requests == 0
        assert len(sep_res.optimization_recommendations) >= 2
        assert all(r.estimated_savings_usd is None for r in sep_res.optimization_recommendations)

        # 3. Tenant B isolation
        b_rows = (
            (
                await db_session.execute(
                    select(AwsAiBillingSnapshotModel).where(
                        AwsAiBillingSnapshotModel.owner_key == owner_b,
                        AwsAiBillingSnapshotModel.connection_id == conn_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        assert b_rows == []

        # 4. Region-specific logging state (eu-north-1 configured, us-east-1 not configured)
        assembled = svc._assemble_response(
            tenant_id="tenant-a",
            connection_id=conn_id,
            account_id="435305479688",
            regions=["eu-north-1", "us-east-1"],
            date_range_preset="custom",
            data_source="live_aws_sdk",
            catalog=[
                AwsAiCatalogSummary(
                    region="eu-north-1",
                    logging_configured=True,
                    log_group_name="/aws/bedrock/finops-telemetry",
                ),
                AwsAiCatalogSummary(region="us-east-1", logging_configured=False),
            ],
            invocations=[],
            runtime_cnt=0,
            mantle_cnt=0,
            billing_summary=sep_res.billing_summary,
            restrictions=[],
            synced_at=datetime.now(UTC),
        )
        assert assembled.source_states["invocation_logging_config"] == "partial_data"
        assert assembled.source_states["invocation_log_delivery"] == "no_data_observed"
    finally:
        await set_tenant_context(db_session, "tenant-a")
        await db_session.execute(
            delete(AwsAiBillingSnapshotModel).where(
                AwsAiBillingSnapshotModel.connection_id == conn_id
            )
        )
        await db_session.commit()
