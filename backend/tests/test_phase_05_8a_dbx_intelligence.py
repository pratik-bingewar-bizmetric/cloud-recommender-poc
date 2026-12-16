"""Phase 05.8a Databricks Intelligence, Confirmed-Free SKU & Connector Tests.

Controlled fixture tests covering:
1. Explicit CONFIRMED_FREE classification for GENIE_FREE_USAGE & LAKEFLOW_CONNECT_FREE_USAGE.
2. Unknown SKUs never classified as free (NO_PRICE, effective_cost=None).
3. Separate tracking of total_dbu, confirmed_free_dbu, priced_dbu, estimated_list_cost,
   provider_reported_cost, and invoice_reconciled_cost.
4. 53-record historical AI token ingestion joining endpoint_usage with served_entities
   without duplicate amplification, plus empty recent 30-day window + View Last Active Period.
5. Strict isolation of unrelated AI DBU spend (Genie / AI Functions) from token unit economics.
6. SQL query intelligence aggregation (rates, P50/P95/P99, wait, spill, cache, repeated failures)
   without storing raw SQL text or query parameters.
7. Serverless / Genie / AI Functions / SQL Warehouse optimization hooks without CPU/memory
   rightsizing fabrication when node_timeline is absent.
8. 11 mandatory Databricks tables + optional permission-blocked attributed_cost & unavailable
   billing_by_principal.attributed_cost capability isolation.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from cloud_recommender.schemas.billing_ingestion import BillingPriceRecord, BillingUsageRecord
from cloud_recommender.services.databricks.databricks_ingestion_adapter import (
    MANDATORY_DATABRICKS_TABLES,
    DatabricksIngestionAdapter,
    IngestionHttpError,
    TableCapabilityStatus,
    generate_serverless_optimization_hooks,
    ingest_historical_ai_tokens,
    summarize_query_history,
)
from cloud_recommender.services.databricks.financial_calculations import (
    aggregate_billing_rows,
    is_confirmed_free_sku,
    reconcile_scope_totals,
    resolve_effective_sku_price,
)


def _usage(
    record_id: str,
    *,
    sku_name: str,
    qty: Decimal,
    effective_cost: Decimal | None = None,
    pricing_matched: bool = False,
    cost_basis: str = "METERED_USAGE",
    match_status: str = "NO_PRICE",
    billing_origin_product: str | None = None,
    usage_unit: str = "DBU",
) -> BillingUsageRecord:
    rec = BillingUsageRecord(
        record_id=record_id,
        workspace_id="642006393507276",
        account_id="acct-az-1",
        cloud="azure",
        usage_date="2026-12-10",
        usage_start_time="2026-12-10T00:00:00Z",
        usage_end_time="2026-12-10T01:00:00Z",
        sku_name=sku_name,
        usage_unit=usage_unit,
        usage_quantity=qty,
        effective_cost=effective_cost,
        pricing_matched=pricing_matched,
        currency="USD" if pricing_matched else None,
        billing_origin_product=billing_origin_product,
    )
    return rec.model_copy(
        update={
            "cost_basis": cost_basis,
            "match_status": match_status,
        }
    )


def test_confirmed_free_genie_and_lakeflow_classification_and_separation() -> None:
    assert is_confirmed_free_sku("GENIE_FREE_USAGE") is True
    assert is_confirmed_free_sku("LAKEFLOW_CONNECT_FREE_USAGE") is True

    genie_price = resolve_effective_sku_price(Decimal("42.5"), "GENIE_FREE_USAGE")
    assert genie_price.match_status == "CONFIRMED_FREE"
    assert genie_price.pricing_status == "CONFIRMED_FREE"
    assert genie_price.effective_cost == Decimal("0")
    assert genie_price.pricing_matched is True
    assert genie_price.cost_basis == "CONFIRMED_FREE"

    lakeflow_price = resolve_effective_sku_price(Decimal("12.5"), "LAKEFLOW_CONNECT_FREE_USAGE")
    assert lakeflow_price.match_status == "CONFIRMED_FREE"
    assert lakeflow_price.effective_cost == Decimal("0")
    assert lakeflow_price.pricing_matched is True
    assert lakeflow_price.cost_basis == "CONFIRMED_FREE"

    rows = [
        _usage(
            "r-genie-free",
            sku_name="GENIE_FREE_USAGE",
            qty=Decimal("40"),
            effective_cost=Decimal("0"),
            pricing_matched=True,
            cost_basis="CONFIRMED_FREE",
            match_status="CONFIRMED_FREE",
            billing_origin_product="GENIE",
        ),
        _usage(
            "r-paid-list",
            sku_name="STANDARD_ALL_PURPOSE_COMPUTE",
            qty=Decimal("100"),
            effective_cost=Decimal("55.00"),
            pricing_matched=True,
            cost_basis="LIST_PRICE_ESTIMATE",
            match_status="MATCHED",
        ),
        _usage(
            "r-paid-provider",
            sku_name="STANDARD_JOBS_COMPUTE",
            qty=Decimal("20"),
            effective_cost=Decimal("6.00"),
            pricing_matched=True,
            cost_basis="PROVIDER_REPORTED",
            match_status="MATCHED",
        ),
        _usage(
            "r-paid-invoice",
            sku_name="STANDARD_SQL_COMPUTE",
            qty=Decimal("10"),
            effective_cost=Decimal("2.20"),
            pricing_matched=True,
            cost_basis="INVOICE_RECONCILED",
            match_status="MATCHED",
        ),
    ]

    agg = aggregate_billing_rows(rows)
    assert agg.total_dbu == Decimal("170")
    assert agg.confirmed_free_dbu == Decimal("40")
    assert agg.priced_dbu == Decimal("130")
    assert agg.unpriced_row_count == 0
    assert agg.confirmed_free_row_count == 1
    assert agg.pricing_coverage_ratio == 1.0
    assert agg.estimated_list_cost == Decimal("55.00")
    assert agg.provider_reported_cost == Decimal("6.00")
    assert agg.invoice_reconciled_cost == Decimal("2.20")

    recon = reconcile_scope_totals(rows)
    assert recon["total_dbu"] == 170.0
    assert recon["confirmed_free_dbu"] == 40.0
    assert recon["priced_dbu"] == 130.0
    assert recon["unpriced_row_count"] == 0
    assert recon["estimated_list_cost"] == 55.0
    assert recon["provider_reported_cost"] == 6.0
    assert recon["invoice_reconciled_cost"] == 2.2


def test_unknown_sku_never_classified_as_free() -> None:
    assert is_confirmed_free_sku("UNKNOWN_SERVERLESS_SKU") is False

    unknown = resolve_effective_sku_price(Decimal("15"), "UNKNOWN_SERVERLESS_SKU")
    assert unknown.match_status == "NO_PRICE"
    assert unknown.pricing_status == "NO_PRICE"
    assert unknown.effective_cost is None
    assert unknown.pricing_matched is False
    assert unknown.cost_basis == "METERED_USAGE"

    # Paid SKU with explicit positive price must also remain MATCHED, not CONFIRMED_FREE.
    price_rec = BillingPriceRecord(
        cloud="azure",
        sku_name="UNKNOWN_PAID_SKU",
        usage_unit="DBU",
        currency_code="USD",
        price_default=Decimal("0.45"),
        price_start_time="2026-01-01T00:00:00Z",
    )
    matched = resolve_effective_sku_price(Decimal("10"), "UNKNOWN_PAID_SKU", price_rec)
    assert matched.match_status == "MATCHED"
    assert matched.effective_cost == Decimal("4.50")

    agg = aggregate_billing_rows(
        [
            _usage(
                "r-unknown",
                sku_name="UNKNOWN_SERVERLESS_SKU",
                qty=Decimal("15"),
                effective_cost=None,
                pricing_matched=False,
            )
        ]
    )
    assert agg.unpriced_row_count == 1
    assert agg.confirmed_free_dbu == Decimal("0")
    assert agg.total_dbu == Decimal("15")
    assert agg.total_cost is None


def test_historical_ai_token_ingestion_53_records_and_empty_recent_30d() -> None:
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    historical_base = datetime(2026, 9, 1, 10, 0, tzinfo=UTC)

    # Two historical versions for the same served_entity_id to verify no duplicate amplification.
    served_entities: list[dict[str, Any]] = [
        {
            "account_id": "acct-az-1",
            "workspace_id": "642006393507276",
            "served_entity_id": "se-llama-1",
            "endpoint_name": "llama-endpoint",
            "entity_name": "databricks-meta-llama-3-1-70b",
            "entity_version": "1",
            "foundation_model": "llama-3.1-70b",
            "change_time": "2026-08-01T00:00:00Z",
            "valid_to": "2026-09-01T10:30:00Z",
        },
        {
            "account_id": "acct-az-1",
            "workspace_id": "642006393507276",
            "served_entity_id": "se-llama-1",
            "endpoint_name": "llama-endpoint",
            "entity_name": "databricks-meta-llama-3-1-70b",
            "entity_version": "2",
            "foundation_model": "llama-3.1-70b",
            "change_time": "2026-09-01T10:30:00Z",
            "valid_to": None,
        },
    ]

    endpoint_usage = [
        {
            "account_id": "acct-az-1",
            "workspace_id": "642006393507276",
            "served_entity_id": "se-llama-1",
            "databricks_request_id": f"req-{i:03d}",
            "request_time": (historical_base + timedelta(minutes=i)).isoformat(),
            "input_token_count": 100,
            "output_token_count": 50,
        }
        for i in range(53)
    ]

    result = ingest_historical_ai_tokens(
        endpoint_usage_rows=endpoint_usage,
        served_entities_rows=served_entities,
        window_start=now - timedelta(days=30),
        window_end=now,
        now=now,
    )

    assert result.total_historical_records == 53
    assert len(result.records) == 53
    assert result.recent_window_records == 0
    assert result.is_recent_window_empty is True
    assert result.total_input_tokens == 53 * 100
    assert result.total_output_tokens == 53 * 50
    assert result.total_tokens == 53 * 150
    expected_latest = (historical_base + timedelta(minutes=52)).isoformat()
    assert result.latest_activity_at == expected_latest
    assert result.view_last_active_period["available"] is True
    assert result.view_last_active_period["label"] == "View Last Active Period"
    assert result.view_last_active_period["latest_activity_at"] == expected_latest

    # Verify version transitions without duplicate amplification:
    # i=0..29 fall before 10:30Z -> version "1"; i=30..52 fall at/after 10:30Z -> version "2".
    assert result.records[0]["entity_version"] == "1"
    assert result.records[30]["entity_version"] == "2"


def test_ai_cost_vs_token_isolation_never_divides_genie_or_ai_functions_by_tokens() -> None:
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    endpoint_usage = [
        {
            "account_id": "acct-az-1",
            "workspace_id": "642006393507276",
            "served_entity_id": "se-1",
            "databricks_request_id": "req-1",
            "request_time": (now - timedelta(days=2)).isoformat(),
            "input_token_count": 500_000,
            "output_token_count": 500_000,
        }
    ]
    served_entities = [
        {
            "account_id": "acct-az-1",
            "workspace_id": "642006393507276",
            "served_entity_id": "se-1",
            "endpoint_name": "ep-1",
            "change_time": (now - timedelta(days=10)).isoformat(),
        }
    ]

    # Case 1: Only unrelated Genie & AI Functions DBU spend exists -> cost_per_1m_tokens MUST be None.
    unrelated_only = [
        _usage(
            "genie-1",
            sku_name="GENIE_PAID_COMPUTE",
            qty=Decimal("100"),
            effective_cost=Decimal("40.00"),
            pricing_matched=True,
            cost_basis="LIST_PRICE_ESTIMATE",
            match_status="MATCHED",
            billing_origin_product="GENIE",
        ),
        _usage(
            "aifn-1",
            sku_name="AI_FUNCTIONS_COMPUTE",
            qty=Decimal("50"),
            effective_cost=Decimal("25.00"),
            pricing_matched=True,
            cost_basis="LIST_PRICE_ESTIMATE",
            match_status="MATCHED",
            billing_origin_product="AI_FUNCTIONS",
        ),
    ]
    isolated = ingest_historical_ai_tokens(
        endpoint_usage_rows=endpoint_usage,
        served_entities_rows=served_entities,
        ai_dbu_rows=unrelated_only,
        now=now,
    )
    assert isolated.serving_dbu_cost is None
    assert isolated.unrelated_ai_dbu_cost == Decimal("65.00")
    assert isolated.cost_per_1m_tokens is None

    # Case 2: Model Serving spend + Genie spend -> cost_per_1m_tokens uses ONLY Model Serving spend.
    mixed = [
        *unrelated_only,
        _usage(
            "serving-1",
            sku_name="SERVERLESS_REAL_TIME_INFERENCE",
            qty=Decimal("20"),
            effective_cost=Decimal("14.00"),
            pricing_matched=True,
            cost_basis="LIST_PRICE_ESTIMATE",
            match_status="MATCHED",
            billing_origin_product="MODEL_SERVING",
        ),
    ]
    with_serving = ingest_historical_ai_tokens(
        endpoint_usage_rows=endpoint_usage,
        served_entities_rows=served_entities,
        ai_dbu_rows=mixed,
        now=now,
    )
    assert with_serving.serving_dbu_cost == Decimal("14.00")
    assert with_serving.unrelated_ai_dbu_cost == Decimal("65.00")
    assert with_serving.cost_per_1m_tokens == Decimal("14.00")


def test_sql_query_history_aggregation_percentiles_and_no_raw_sql_text() -> None:
    secret_sql = "SELECT secret_ssn, api_key FROM prod.customers WHERE tenant = 'acme'"
    secret_params = {"tenant": "acme", "token": "sk-live-secret"}
    rows = [
        {
            "warehouse_id": "wh-1",
            "execution_status": "FINISHED",
            "statement_type": "SELECT",
            "statement_text": secret_sql,
            "parameters": secret_params,
            "total_duration_ms": 100.0,
            "waiting_at_capacity_duration_ms": 0.0,
            "spilled_local_bytes": 0,
            "read_cache_bytes": 800,
            "read_remote_bytes": 200,
        },
        {
            "warehouse_id": "wh-1",
            "execution_status": "FINISHED",
            "statement_type": "SELECT",
            "statement_text": secret_sql,
            "parameters": secret_params,
            "total_duration_ms": 200.0,
            "waiting_at_capacity_duration_ms": 50.0,
            "spilled_local_bytes": 1024,
            "read_cache_bytes": 400,
            "read_remote_bytes": 600,
        },
        {
            "warehouse_id": "wh-1",
            "execution_status": "FAILED",
            "statement_type": "SELECT",
            "error_code": "SYNTAX_ERROR",
            "statement_text": secret_sql,
            "total_duration_ms": 300.0,
            "waiting_at_capacity_duration_ms": 100.0,
            "spilled_local_bytes": 0,
        },
        {
            "warehouse_id": "wh-1",
            "execution_status": "FAILED",
            "statement_type": "SELECT",
            "error_code": "SYNTAX_ERROR",
            "statement_text": secret_sql,
            "total_duration_ms": 400.0,
            "waiting_at_capacity_duration_ms": 0.0,
            "spilled_local_bytes": 2048,
        },
        {
            "warehouse_id": "wh-1",
            "execution_status": "CANCELED",
            "statement_type": "INSERT",
            "statement_text": secret_sql,
            "total_duration_ms": 500.0,
            "waiting_at_capacity_duration_ms": 0.0,
            "spilled_local_bytes": 0,
        },
    ]

    summary = summarize_query_history(rows)
    assert summary.total_queries == 5
    assert summary.succeeded_count == 2
    assert summary.failed_count == 2
    assert summary.canceled_count == 1
    assert summary.success_rate == 0.4
    assert summary.failure_rate == 0.4
    assert summary.cancellation_rate == 0.2
    assert summary.duration_p50_ms == 300.0
    assert summary.duration_p95_ms == 480.0
    assert summary.duration_p99_ms == 496.0
    assert summary.total_waiting_at_capacity_ms == 150.0
    assert summary.avg_waiting_at_capacity_ms == 30.0
    assert summary.queries_with_compute_wait == 2
    assert summary.total_spilled_bytes == 3072
    assert summary.queries_with_spill == 2
    assert summary.cache_hit_ratio == 0.6
    assert len(summary.repeated_failures) == 1
    assert summary.repeated_failures[0]["failure_count"] == 2
    assert summary.raw_sql_stored is False

    serialized = json.dumps(asdict(summary))
    assert "secret_ssn" not in serialized
    assert "sk-live-secret" not in serialized
    assert "statement_text" not in serialized


def test_serverless_optimization_without_cpu_memory_fabrication() -> None:
    usage_rows = [
        _usage(
            "u-sql",
            sku_name="SERVERLESS_SQL_COMPUTE",
            qty=Decimal("50"),
            effective_cost=Decimal("35.00"),
            pricing_matched=True,
            cost_basis="LIST_PRICE_ESTIMATE",
            match_status="MATCHED",
        ),
        _usage(
            "u-genie",
            sku_name="GENIE_FREE_USAGE",
            qty=Decimal("20"),
            effective_cost=Decimal("0"),
            pricing_matched=True,
            cost_basis="CONFIRMED_FREE",
            match_status="CONFIRMED_FREE",
            billing_origin_product="GENIE",
        ),
        _usage(
            "u-aifn",
            sku_name="AI_FUNCTIONS_COMPUTE",
            qty=Decimal("10"),
            effective_cost=Decimal("5.00"),
            pricing_matched=True,
            cost_basis="LIST_PRICE_ESTIMATE",
            match_status="MATCHED",
            billing_origin_product="AI_FUNCTIONS",
        ),
        _usage(
            "u-classic",
            sku_name="STANDARD_ALL_PURPOSE_COMPUTE",
            qty=Decimal("100"),
            effective_cost=Decimal("55.00"),
            pricing_matched=True,
            cost_basis="LIST_PRICE_ESTIMATE",
            match_status="MATCHED",
        ),
    ]

    # Absent node_timeline_rows -> NEVER emit CPU/memory rightsizing.
    hooks_no_timeline = generate_serverless_optimization_hooks(
        usage_rows,
        node_timeline_rows=[],
        warehouse_events_rows=[{"warehouse_id": "wh-1", "event_type": "SCALED_UP"}],
        query_summary={"queries_with_spill": 2, "queries_with_compute_wait": 1},
    )
    assert len(hooks_no_timeline) == 3
    assert all(h["cpu_memory_rightsizing"] is False for h in hooks_no_timeline)
    assert all(
        h["recommendation_type"] != "CLASSIC_CPU_MEMORY_RIGHTSIZING" for h in hooks_no_timeline
    )


@pytest.mark.asyncio
async def test_system_table_registry_and_permission_blocked_attributed_cost_isolation() -> None:
    assert len(MANDATORY_DATABRICKS_TABLES) == 11
    adapter = DatabricksIngestionAdapter()

    async def _ok() -> None:
        return None

    async def _forbidden() -> None:
        raise IngestionHttpError("403 PERMISSION_DENIED on attributed_cost", status_code=403)

    async def _not_found() -> None:
        raise IngestionHttpError("404 TABLE_OR_VIEW_NOT_FOUND", status_code=404)

    probes: dict[str, Callable[[], Awaitable[None]]] = dict.fromkeys(
        MANDATORY_DATABRICKS_TABLES, _ok
    )
    probes["system.billing.attributed_cost"] = _forbidden
    probes["system.billing_by_principal.attributed_cost"] = _not_found

    discovery = await adapter.discover_system_table_capabilities(
        tenant_id="tenant-1",
        connection_id="conn-az-1",
        workspace_id="642006393507276",
        table_probes=probes,
    )

    for table in MANDATORY_DATABRICKS_TABLES:
        assert discovery.is_table_available(table) is True
        assert discovery.tables[table].status == TableCapabilityStatus.AVAILABLE

    assert discovery.tables["system.billing.attributed_cost"].status == (
        TableCapabilityStatus.PERMISSION_BLOCKED
    )
    assert discovery.tables["system.billing_by_principal.attributed_cost"].status == (
        TableCapabilityStatus.UNAVAILABLE
    )
    assert discovery.blocked_tables() == ["system.billing.attributed_cost"]
    assert discovery.unavailable_tables() == ["system.billing_by_principal.attributed_cost"]
    assert len(discovery.available_tables()) == 11
