"""Targeted tests for Azure Historical Billing CSV, Cost Management API 2026-06-01, and Groq AI."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.db.models import AzureBillingSnapshotModel, AzureBillingSyncStateModel
from cloud_recommender.db.session import RlsSession, set_tenant_context
from cloud_recommender.services.azure_live.credentials import AzureToken
from cloud_recommender.services.azure_live.data_service import API_COST, AzureLiveDataService
from cloud_recommender.services.azure_live.session_store import AzureSession
from cloud_recommender.services.billing.azure_csv_importer import AzureBillingCsvImporter
from cloud_recommender.services.billing.azure_historical_service import (
    analyze_azure_spending_with_ai,
    ensure_azure_billing_tables,
    get_azure_historical_summary,
    import_csv_to_db,
    record_live_sync_failure,
)

SAMPLE_CSV = """"UsageDate","CostUSD","Cost","ForecastCost","Currency"
"2026-01-01","52.3571303740234","52.3571303740234","","USD"
"2026-02-01","285.7121762888059","285.7121762888059","","USD"
"2026-03-01","683.926868387478","683.926868387478","","USD"
"2026-04-01","629.928191575653","629.928191575653","","USD"
"2026-05-01","872.5134466119843","872.5134466119843","","USD"
"2026-06-01","1440.933161336648","1440.933161336648","","USD"
"2026-07-01","1433.237772210382","1433.237772210382","","USD"
"2026-08-01","579.8682829992879","579.8682829992879","","USD"
"2026-09-01","263.55709030984","263.55709030984","","USD"
"2026-10-01","98.5024122847542","98.5024122847542","","USD"
"2026-11-01","313.3925628237309","313.3925628237309","","USD"
"2026-12-01","117.702916623906","117.702916623906","","USD"
"2026-12-31","","","333.26601501257755","USD"
"""

SUB_A = "9636348b-8445-4441-94d2-f6191f131721"
SUB_B = "11111111-2222-3333-4444-555555555555"


def test_csv_importer_classifies_13_records_and_requires_subscription() -> None:
    importer = AzureBillingCsvImporter()
    missing_sub = importer.import_csv(
        SAMPLE_CSV,
        owner_key="owner-1",
        connection_id="conn-1",
        expected_subscription_id="",
    )
    assert missing_sub.imported_count == 0
    assert missing_sub.quarantined_count == 1

    res = importer.import_csv(
        SAMPLE_CSV,
        owner_key="owner-1",
        connection_id="conn-1",
        expected_subscription_id=SUB_A,
    )
    assert res.imported_count == 13
    assert res.quarantined_count == 0
    assert res.total_actual_cost == Decimal("6771.6320118264936")
    assert res.forecast_cost_usd == Decimal("333.26601501257755")
    assert res.forecast_date == "2026-12-31"
    dec_actual = [
        r
        for r in res.records
        if r.billing_period_start == "2026-12-01" and r.record_type == "actual"
    ]
    assert len(dec_actual) == 1
    assert dec_actual[0].is_partial_period is True
    assert all(r.verified_tokens is None for r in res.records)

    # Reimport is idempotent
    dup = importer.import_csv(
        SAMPLE_CSV,
        owner_key="owner-1",
        connection_id="conn-1",
        expected_subscription_id=SUB_A,
    )
    assert dup.imported_count == 0
    assert dup.duplicate_skipped_count == 13


@pytest.mark.asyncio
async def test_db_persistence_date_filters_isolation_and_sync_failure_preservation() -> None:
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    db = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=RlsSession)()
    await ensure_azure_billing_tables(db)
    test_owner = "test-owner-c-azure-billing"
    await set_tenant_context(db, "test-owner-c-azure-billing")
    try:
        await db.execute(
            delete(AzureBillingSnapshotModel).where(
                AzureBillingSnapshotModel.owner_key == test_owner
            )
        )
        await db.execute(
            delete(AzureBillingSyncStateModel).where(
                AzureBillingSyncStateModel.owner_key == test_owner
            )
        )
        await db.commit()

        imp1 = await import_csv_to_db(
            db,
            csv_text=SAMPLE_CSV,
            owner_key=test_owner,
            connection_id="conn-a",
            subscription_id=SUB_A,
        )
        assert imp1["imported_count"] == 13
        assert imp1["total_actual_cost_exact"] == "6771.6320118264936"

        # Idempotent reimport
        imp2 = await import_csv_to_db(
            db,
            csv_text=SAMPLE_CSV,
            owner_key=test_owner,
            connection_id="conn-a",
            subscription_id=SUB_A,
        )
        assert imp2["duplicate_skipped_count"] == 13

        # Default last_3_completed (Sep-Nov)
        s3 = await get_azure_historical_summary(
            db,
            owner_key=test_owner,
            connection_id="conn-a",
            subscription_id=SUB_A,
            date_preset="last_3_completed",
        )
        assert s3.total_actual_cost == pytest.approx(675.4520654183251, rel=1e-9)
        assert [m.billing_month for m in s3.monthly_series] == ["2026-09", "2026-10", "2026-11"]
        assert s3.forecast_metric is not None
        assert s3.forecast_metric.amount == pytest.approx(333.26601501257755, rel=1e-9)
        assert s3.breakdown_coverage["token_economics"] is False

        # All historical
        s_all = await get_azure_historical_summary(
            db,
            owner_key=test_owner,
            connection_id="conn-a",
            subscription_id=SUB_A,
            date_preset="all",
        )
        assert s_all.total_actual_cost == pytest.approx(6771.6320118264936, rel=1e-9)

        # Current month (Dec partial)
        s_cur = await get_azure_historical_summary(
            db,
            owner_key=test_owner,
            connection_id="conn-a",
            subscription_id=SUB_A,
            date_preset="current_month",
        )
        assert s_cur.total_actual_cost == pytest.approx(117.702916623906, rel=1e-9)
        assert s_cur.current_month_is_partial is True

        # Cross-subscription / cross-owner isolation
        s_other = await get_azure_historical_summary(
            db,
            owner_key="owner-b",
            connection_id="conn-a",
            subscription_id=SUB_A,
            date_preset="all",
        )
        assert s_other.record_count == 0
        s_sub_b = await get_azure_historical_summary(
            db,
            owner_key=test_owner,
            connection_id="conn-a",
            subscription_id=SUB_B,
            date_preset="all",
        )
        assert s_sub_b.record_count == 0

        # Live API failure does NOT overwrite historical snapshot
        await record_live_sync_failure(
            db,
            owner_key=test_owner,
            connection_id="conn-a",
            subscription_id=SUB_A,
            status_str="permission_denied",
            http_status=403,
            error_message="Cost Management Reader required",
        )
        s_after_fail = await get_azure_historical_summary(
            db,
            owner_key=test_owner,
            connection_id="conn-a",
            subscription_id=SUB_A,
            date_preset="all",
        )
        assert s_after_fail.total_actual_cost == pytest.approx(6771.6320118264936, rel=1e-9)
        assert s_after_fail.sync_state["last_http_status"] == 403

        # Groq AI requires explicit approval
        ai_gate = await analyze_azure_spending_with_ai(
            db, owner_key=test_owner, connection_id="conn-a", subscription_id=SUB_A, approved=False
        )
        assert ai_gate.status == "APPROVAL_REQUIRED"
    finally:
        await db.execute(
            delete(AzureBillingSnapshotModel).where(
                AzureBillingSnapshotModel.owner_key == test_owner
            )
        )
        await db.execute(
            delete(AzureBillingSyncStateModel).where(
                AzureBillingSyncStateModel.owner_key == test_owner
            )
        )
        await db.commit()
        await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_official_cost_management_api_2026_06_01_pagination_and_429() -> None:
    assert API_COST == "2026-06-01"
    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        if "skiptoken=page2" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "properties": {
                        "columns": [
                            {"name": "PreTaxCost"},
                            {"name": "BillingMonth"},
                            {"name": "Currency"},
                        ],
                        "rows": [[313.39, "20261101", "USD"]],
                    }
                },
            )
        return httpx.Response(
            200,
            json={
                "properties": {
                    "nextLink": f"https://management.azure.com/subscriptions/{SUB_A}/providers/Microsoft.CostManagement/query?api-version=2026-06-01&skiptoken=page2",
                    "columns": [
                        {"name": "PreTaxCost"},
                        {"name": "BillingMonth"},
                        {"name": "Currency"},
                    ],
                    "rows": [[263.56, "20260901", "USD"]],
                }
            },
        )

    session = AzureSession(
        connection_id="c-1",
        owner_key="owner-a",
        tenant_id="t-1",
        client_id="cl-1",
        token=AzureToken("fake-token", (datetime.now(UTC) + timedelta(hours=1)).timestamp()),
        created_at=datetime.now(UTC).timestamp(),
        expires_at=(datetime.now(UTC) + timedelta(hours=1)).timestamp(),
    )
    svc = AzureLiveDataService(session, Settings(), transport=httpx.MockTransport(handler))
    res = await svc.cost_query(
        SUB_A, from_date="2026-09-01", to_date="2026-11-30", granularity="Monthly"
    )
    assert res.state.value == "accessible"
    assert len(res.items or []) == 2
    assert any("api-version=2026-06-01" in u for u in seen_urls)

    # Test 429 consumption-retry-after header
    def handler_429(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            headers={"x-ms-ratelimit-microsoft.consumption-retry-after": "42"},
            json={"error": {"code": "429", "message": "Too many requests"}},
        )

    svc_429 = AzureLiveDataService(session, Settings(), transport=httpx.MockTransport(handler_429))
    res_429 = await svc_429.cost_query(SUB_A, from_date="2026-09-01", to_date="2026-11-30")
    assert res_429.http_status == 429
    assert res_429.retry_after_seconds == 42


@pytest.mark.asyncio
async def test_june_to_november_reconciles_to_4129_49_and_token_csv_import() -> None:
    from cloud_recommender.db.models import AzureTokenTelemetryModel
    from cloud_recommender.services.billing.azure_token_service import (
        ensure_azure_token_table,
        get_azure_token_summary,
        import_cost_details_csv_for_tokens,
    )

    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    db = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=RlsSession)()
    await ensure_azure_billing_tables(db)
    await ensure_azure_token_table(db)
    test_owner = "test-owner-c-azure-token"
    await set_tenant_context(db, "test-owner-c-azure-token")
    token_csv = """Date,SubscriptionId,ResourceId,MeterCategory,MeterName,UnitOfMeasure,Quantity,CostInBillingCurrency,Currency,AdditionalInfo
2026-10-01,9636348b-8445-4441-94d2-f6191f131721,/subscriptions/9636348b-8445-4441-94d2-f6191f131721/resourceGroups/rg-ai/providers/Microsoft.CognitiveServices/accounts/aoai-1,Cognitive Services,gpt-4o-mini Input Tokens,1K Tokens,150,0.0225,USD,gpt-4o-mini
2026-10-01,9636348b-8445-4441-94d2-f6191f131721,/subscriptions/9636348b-8445-4441-94d2-f6191f131721/resourceGroups/rg-ai/providers/Microsoft.CognitiveServices/accounts/aoai-1,Cognitive Services,gpt-4o-mini Output Tokens,1K Tokens,50,0.0300,USD,gpt-4o-mini
2026-10-01,9636348b-8445-4441-94d2-f6191f131721,/subscriptions/9636348b-8445-4441-94d2-f6191f131721/resourceGroups/rg-ai/providers/Microsoft.CognitiveServices/accounts/aoai-1,Cognitive Services,Provisioned Managed Throughput Unit,1 Hour,10,20.00,USD,PTU
"""
    try:
        await db.execute(
            delete(AzureBillingSnapshotModel).where(
                AzureBillingSnapshotModel.owner_key == test_owner
            )
        )
        await db.execute(
            delete(AzureTokenTelemetryModel).where(AzureTokenTelemetryModel.owner_key == test_owner)
        )
        await db.commit()

        await import_csv_to_db(
            db,
            csv_text=SAMPLE_CSV,
            owner_key=test_owner,
            connection_id="conn-a",
            subscription_id=SUB_A,
        )
        s6 = await get_azure_historical_summary(
            db,
            owner_key=test_owner,
            connection_id="conn-a",
            subscription_id=SUB_A,
            date_preset="last_6_completed",
        )
        assert s6.total_actual_cost == pytest.approx(4129.491281964643, rel=1e-9)

        imp_tok = await import_cost_details_csv_for_tokens(
            db,
            csv_text=token_csv,
            owner_key=test_owner,
            connection_id="conn-a",
            subscription_id=SUB_A,
        )
        assert imp_tok["imported_count"] == 3
        dup_tok = await import_cost_details_csv_for_tokens(
            db,
            csv_text=token_csv,
            owner_key=test_owner,
            connection_id="conn-a",
            subscription_id=SUB_A,
        )
        assert dup_tok["duplicate_skipped_count"] == 3

        tok_sum = await get_azure_token_summary(
            db,
            owner_key=test_owner,
            connection_id="conn-a",
            subscription_id=SUB_A,
            date_preset="last_3_completed",
        )
        assert tok_sum.total_observed_tokens is None
        assert tok_sum.billed_token_quantities == 200_000
        assert tok_sum.input_tokens == 150_000
        assert tok_sum.output_tokens == 50_000
        assert tok_sum.non_token_ai_expenditure == pytest.approx(20.0, rel=1e-6)
    finally:
        await db.execute(
            delete(AzureBillingSnapshotModel).where(
                AzureBillingSnapshotModel.owner_key == test_owner
            )
        )
        await db.execute(
            delete(AzureTokenTelemetryModel).where(AzureTokenTelemetryModel.owner_key == test_owner)
        )
        await db.commit()
        await db.close()
        await engine.dispose()
