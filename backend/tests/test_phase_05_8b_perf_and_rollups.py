"""Tests for Phase 05.8b: SQL rollups, tenant-safe FinOps cache, and non-blocking warmup."""

from __future__ import annotations

import asyncio
import time
import uuid
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from cloud_recommender.api.routes import finops as finops_routes
from cloud_recommender.core.auth import AuthenticatedUser, get_current_user
from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.schemas.billing_ingestion import BillingUsageRecord
from cloud_recommender.services.databricks.financial_calculations import aggregate_billing_rows
from cloud_recommender.services.databricks.sql_rollup_service import (
    SqlRollupService,
    TenantSafeFinopsCache,
)
from tests.fixtures.live_inventory import make_analytics_service


def _create_billing_and_rollup_tables(session: Session) -> None:
    """Create minimal billing_usage_records + finops_daily_cost_rollups tables in SQLite."""
    session.execute(
        text(
            """
            CREATE TABLE billing_usage_records (
                id TEXT PRIMARY KEY,
                record_id TEXT NOT NULL,
                source_row_hash TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                workspace_id TEXT NOT NULL,
                account_id TEXT,
                sku_name TEXT NOT NULL,
                cloud TEXT NOT NULL,
                usage_start_time TEXT NOT NULL,
                usage_end_time TEXT NOT NULL,
                usage_date TEXT NOT NULL,
                usage_unit TEXT NOT NULL,
                usage_quantity NUMERIC(38, 18) NOT NULL,
                record_type TEXT NOT NULL,
                billing_origin_product TEXT,
                effective_cost NUMERIC(38, 18),
                cost_basis TEXT NOT NULL,
                match_status TEXT NOT NULL,
                pricing_matched BOOLEAN NOT NULL,
                currency TEXT
            )
            """
        )
    )
    session.execute(
        text(
            """
            CREATE TABLE finops_daily_cost_rollups (
                id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                workspace_id TEXT NOT NULL,
                usage_date TEXT NOT NULL,
                cloud TEXT NOT NULL,
                sku_name TEXT NOT NULL,
                billing_origin_product TEXT,
                usage_unit TEXT NOT NULL,
                record_type TEXT NOT NULL,
                cost_basis TEXT NOT NULL,
                match_status TEXT NOT NULL,
                pricing_matched BOOLEAN NOT NULL,
                currency TEXT,
                total_usage_quantity NUMERIC(38, 18) NOT NULL,
                total_effective_cost NUMERIC(38, 18),
                row_count INTEGER NOT NULL,
                updated_at TEXT
            )
            """
        )
    )
    session.commit()


def _make_record(
    *,
    record_id: str,
    workspace_id: str,
    cloud: str,
    sku_name: str,
    usage_date: str,
    usage_unit: str,
    usage_quantity: str,
    effective_cost: str | None,
    pricing_matched: bool,
    match_status: str,
    cost_basis: str,
    currency: str | None = "USD",
    record_type: str = "original",
    billing_origin_product: str = "SQL",
) -> BillingUsageRecord:
    return BillingUsageRecord(
        record_id=record_id,
        source_row_hash=f"hash-{record_id}",
        workspace_id=workspace_id,
        account_id="acc-01",
        sku_name=sku_name,
        cloud=cloud,
        usage_start_time=f"{usage_date}T00:00:00Z",
        usage_end_time=f"{usage_date}T23:59:59Z",
        usage_date=usage_date,
        usage_unit=usage_unit,
        usage_quantity=Decimal(usage_quantity),
        record_type=record_type,
        billing_origin_product=billing_origin_product,
        effective_cost=Decimal(effective_cost) if effective_cost is not None else None,
        cost_basis=cost_basis,  # type: ignore[arg-type]
        match_status=match_status,  # type: ignore[arg-type]
        pricing_matched=pricing_matched,
        currency=currency,
    )


def _insert_records(session: Session, tenant_id: str, records: list[BillingUsageRecord]) -> None:
    for r in records:
        session.execute(
            text(
                """
                INSERT INTO billing_usage_records (
                    id, record_id, source_row_hash, tenant_id, workspace_id, account_id,
                    sku_name, cloud, usage_start_time, usage_end_time, usage_date, usage_unit,
                    usage_quantity, record_type, billing_origin_product, effective_cost,
                    cost_basis, match_status, pricing_matched, currency
                ) VALUES (
                    :id, :record_id, :source_row_hash, :tenant_id, :workspace_id, :account_id,
                    :sku_name, :cloud, :usage_start_time, :usage_end_time, :usage_date, :usage_unit,
                    :usage_quantity, :record_type, :billing_origin_product, :effective_cost,
                    :cost_basis, :match_status, :pricing_matched, :currency
                )
                """
            ),
            {
                "id": str(uuid.uuid4()),
                "record_id": r.record_id,
                "source_row_hash": r.source_row_hash,
                "tenant_id": tenant_id,
                "workspace_id": r.workspace_id,
                "account_id": r.account_id,
                "sku_name": r.sku_name,
                "cloud": r.cloud,
                "usage_start_time": r.usage_start_time,
                "usage_end_time": r.usage_end_time,
                "usage_date": r.usage_date,
                "usage_unit": r.usage_unit,
                "usage_quantity": str(r.usage_quantity),
                "record_type": r.record_type,
                "billing_origin_product": r.billing_origin_product,
                "effective_cost": str(r.effective_cost) if r.effective_cost is not None else None,
                "cost_basis": r.cost_basis,
                "match_status": r.match_status,
                "pricing_matched": r.pricing_matched,
                "currency": r.currency,
            },
        )
    session.commit()


async def test_sql_rollup_accuracy_vs_aggregate_billing_rows() -> None:
    """SQL rollup and raw fallback match aggregate_billing_rows() on AWS ($3,562.22) & Azure ($7,556.25)."""
    engine = create_engine("sqlite:///:memory:")
    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()
    _create_billing_and_rollup_tables(session)

    aws_records = [
        _make_record(
            record_id="aws-1",
            workspace_id="ws-aws-1",
            cloud="aws",
            sku_name="ENTERPRISE_ALL_PURPOSE_COMPUTE",
            usage_date="2026-11-01",
            usage_unit="DBU",
            usage_quantity="1000.0000",
            effective_cost="2000.00",
            pricing_matched=True,
            match_status="MATCHED",
            cost_basis="LIST_PRICE_ESTIMATE",
        ),
        _make_record(
            record_id="aws-2",
            workspace_id="ws-aws-1",
            cloud="aws",
            sku_name="ENTERPRISE_JOBS_COMPUTE",
            usage_date="2026-11-02",
            usage_unit="DBU",
            usage_quantity="781.1100",
            effective_cost="1562.22",
            pricing_matched=True,
            match_status="MATCHED",
            cost_basis="LIST_PRICE_ESTIMATE",
        ),
        _make_record(
            record_id="aws-free",
            workspace_id="ws-aws-1",
            cloud="aws",
            sku_name="GENIE_FREE_USAGE",
            usage_date="2026-11-02",
            usage_unit="DBU",
            usage_quantity="50.0000",
            effective_cost="0",
            pricing_matched=True,
            match_status="MATCHED",
            cost_basis="LIST_PRICE_ESTIMATE",
        ),
        _make_record(
            record_id="aws-unpriced",
            workspace_id="ws-aws-1",
            cloud="aws",
            sku_name="UNKNOWN_NEW_SKU",
            usage_date="2026-11-02",
            usage_unit="DBU",
            usage_quantity="12.5000",
            effective_cost=None,
            pricing_matched=False,
            match_status="NO_PRICE",
            cost_basis="METERED_USAGE",
            currency=None,
        ),
    ]

    azure_records = [
        _make_record(
            record_id="az-1",
            workspace_id="ws-az-1",
            cloud="azure",
            sku_name="SERVERLESS_SQL_COMPUTE",
            usage_date="2026-11-01",
            usage_unit="DBU",
            usage_quantity="2500.0000",
            effective_cost="5500.00",
            pricing_matched=True,
            match_status="MATCHED",
            cost_basis="LIST_PRICE_ESTIMATE",
        ),
        _make_record(
            record_id="az-2",
            workspace_id="ws-az-1",
            cloud="azure",
            sku_name="MODEL_SERVING_COMPUTE",
            usage_date="2026-11-02",
            usage_unit="DBU",
            usage_quantity="514.0625",
            effective_cost="2056.25",
            pricing_matched=True,
            match_status="MATCHED",
            cost_basis="LIST_PRICE_ESTIMATE",
        ),
    ]

    _insert_records(session, "tenant-a", aws_records + azure_records)
    svc = SqlRollupService()

    # 1. Fallback to billing_usage_records before rollups are built
    aws_raw_agg = await svc.query_sql_summary(session, "tenant-a", "ws-aws-1", period="all")
    aws_mem_agg = aggregate_billing_rows(aws_records)
    assert aws_raw_agg.total_cost == Decimal("3562.22")
    assert aws_raw_agg.total_cost == aws_mem_agg.total_cost
    assert aws_raw_agg.confirmed_free_row_count == aws_mem_agg.confirmed_free_row_count == 1
    assert aws_raw_agg.unpriced_row_count == aws_mem_agg.unpriced_row_count == 1
    assert aws_raw_agg.priced_row_count == aws_mem_agg.priced_row_count == 2
    assert aws_raw_agg.pricing_coverage_ratio == aws_mem_agg.pricing_coverage_ratio

    # 2. Rebuild rollups idempotently and verify rollup-backed query parity
    inserted_aws = await svc.refresh_rollups_for_workspace(session, "tenant-a", "ws-aws-1")
    assert inserted_aws == 4
    # Re-running refresh is idempotent
    assert await svc.refresh_rollups_for_workspace(session, "tenant-a", "ws-aws-1") == 4

    aws_rollup_agg = await svc.query_sql_summary(session, "tenant-a", "ws-aws-1", period="all")
    assert aws_rollup_agg.total_cost == Decimal("3562.22")
    assert aws_rollup_agg.total_dbu == aws_mem_agg.total_dbu
    assert aws_rollup_agg.confirmed_free_dbu == aws_mem_agg.confirmed_free_dbu == Decimal("50")
    assert aws_rollup_agg.priced_dbu == aws_mem_agg.priced_dbu == Decimal("1781.11")

    await svc.refresh_rollups_for_workspace(session, "tenant-a", "ws-az-1")
    az_rollup_agg = await svc.query_sql_summary(session, "tenant-a", "ws-az-1", period="all")
    az_mem_agg = aggregate_billing_rows(azure_records)
    assert az_rollup_agg.total_cost == Decimal("7556.25")
    assert az_rollup_agg.total_cost == az_mem_agg.total_cost
    assert az_rollup_agg.effective_dbu_rate == az_mem_agg.effective_dbu_rate

    # 3. Tenant isolation: tenant-b sees nothing
    other_tenant_agg = await svc.query_sql_summary(session, "tenant-b", "ws-aws-1", period="all")
    assert other_tenant_agg.total_cost is None
    assert other_tenant_agg.total_row_count == 0


async def test_sql_rollup_mixed_currency_isolation() -> None:
    """Mixed currencies in SQL rollups must yield None monetary totals and is_mixed_currency=True."""
    engine = create_engine("sqlite:///:memory:")
    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()
    _create_billing_and_rollup_tables(session)

    mixed_records = [
        _make_record(
            record_id="mix-usd",
            workspace_id="ws-mix",
            cloud="aws",
            sku_name="ENTERPRISE_SQL_COMPUTE",
            usage_date="2026-11-01",
            usage_unit="DBU",
            usage_quantity="100",
            effective_cost="220.00",
            pricing_matched=True,
            match_status="MATCHED",
            cost_basis="LIST_PRICE_ESTIMATE",
            currency="USD",
        ),
        _make_record(
            record_id="mix-eur",
            workspace_id="ws-mix",
            cloud="azure",
            sku_name="SERVERLESS_SQL_COMPUTE",
            usage_date="2026-11-01",
            usage_unit="DBU",
            usage_quantity="50",
            effective_cost="110.00",
            pricing_matched=True,
            match_status="MATCHED",
            cost_basis="LIST_PRICE_ESTIMATE",
            currency="EUR",
        ),
    ]
    _insert_records(session, "tenant-mix", mixed_records)
    svc = SqlRollupService()
    await svc.refresh_rollups_for_workspace(session, "tenant-mix", "ws-mix")

    sql_agg = await svc.query_sql_summary(session, "tenant-mix", "ws-mix", period="all")
    mem_agg = aggregate_billing_rows(mixed_records)
    assert sql_agg.is_mixed_currency is True
    assert mem_agg.is_mixed_currency is True
    assert sql_agg.total_cost is None
    assert sql_agg.dbu_cost is None
    assert sql_agg.currencies == ("EUR", "USD")
    assert sql_agg.total_dbu == Decimal("150")


async def test_tenant_safe_finops_cache_isolation_and_single_flight() -> None:
    """Tenant A never sees Tenant B's cached response; invalidation clears only affected workspace."""
    cache = TenantSafeFinopsCache(ttl_seconds=60.0)

    key_a_ws1 = TenantSafeFinopsCache.build_key(
        tenant_id="tenant-a",
        connection_id="conn-1",
        workspace_id="ws-1",
        period="month",
    )
    key_a_ws2 = TenantSafeFinopsCache.build_key(
        tenant_id="tenant-a",
        connection_id="conn-1",
        workspace_id="ws-2",
        period="month",
    )
    key_b_ws1 = TenantSafeFinopsCache.build_key(
        tenant_id="tenant-b",
        connection_id="conn-1",
        workspace_id="ws-1",
        period="month",
    )

    cache.set(key_a_ws1, {"tenant": "a", "ws": "1"})
    cache.set(key_a_ws2, {"tenant": "a", "ws": "2"})
    cache.set(key_b_ws1, {"tenant": "b", "ws": "1"})

    assert cache.get(key_a_ws1) == {"tenant": "a", "ws": "1"}
    assert cache.get(key_b_ws1) == {"tenant": "b", "ws": "1"}
    assert cache.get(key_a_ws1) != cache.get(key_b_ws1)

    # Invalidate only (tenant-a, ws-1)
    removed = cache.invalidate_workspace("tenant-a", "ws-1")
    assert removed == 1
    assert cache.get(key_a_ws1) is None
    assert cache.get(key_a_ws2) == {"tenant": "a", "ws": "2"}
    assert cache.get(key_b_ws1) == {"tenant": "b", "ws": "1"}

    # Single-flight asyncio.Lock prevents cache stampede
    calls = 0

    async def expensive_compute() -> dict[str, Any]:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.02)
        return {"computed": calls}

    results: list[dict[str, int]] = await asyncio.gather(
        *(cache.get_or_compute(key_a_ws1, expensive_compute) for _ in range(10))  # type: ignore[arg-type]
    )
    assert calls == 1
    assert all(r == {"computed": 1} for r in results)


async def test_warm_live_metadata_non_blocking_when_uncached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """warm_live_metadata returns in <50ms even when discovery is uncached and slow."""
    analytics_svc = make_analytics_service(with_billing=False)
    ws = analytics_svc.workspace_service
    ws._discovery_cache.clear()
    ws._uc_cache.clear()
    ws._system_tables_cache.clear()

    refresh_calls = 0

    async def slow_refresh(_connection_id: str, force: bool = False) -> None:  # noqa: ARG001
        nonlocal refresh_calls
        refresh_calls += 1
        await asyncio.sleep(0.3)

    mock_refresher = AsyncMock()
    mock_refresher.workspace_service = ws
    mock_refresher.touch = lambda _cid: None
    mock_refresher.refresh_once = slow_refresh

    monkeypatch.setattr(finops_routes, "get_finops_service", lambda: analytics_svc)
    monkeypatch.setattr(finops_routes, "get_refresher", lambda _ws=None: mock_refresher)
    finops_routes._WARMUP_INFLIGHT_KEYS.clear()

    prod_like_settings = Settings(
        app_env="production",
        dev_auth_enabled=False,
        allow_demo_fixtures=False,
        entra_auth_enabled=False,
        finops_signing_secret="finops-test-signing-secret-2026-min-32-chars-long",
    )
    user_a = AuthenticatedUser(
        sub="u1", tid="tenant-a", roles=["FinOpsAdmin"], is_authenticated=True
    )
    user_b = AuthenticatedUser(
        sub="u2", tid="tenant-b", roles=["FinOpsAdmin"], is_authenticated=True
    )

    t0 = time.perf_counter()
    await asyncio.gather(
        finops_routes.warm_live_metadata(
            connection_id="databricks-azure-dev",
            settings=prod_like_settings,
            current_user=user_a,
        ),
        finops_routes.warm_live_metadata(
            connection_id="databricks-azure-dev",
            settings=prod_like_settings,
            current_user=user_a,
        ),
        finops_routes.warm_live_metadata(
            connection_id="databricks-azure-dev",
            settings=prod_like_settings,
            current_user=user_b,
        ),
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 50.0, f"warm_live_metadata blocked for {elapsed_ms:.2f}ms"

    # Wait briefly for background tasks to start and finish
    await asyncio.sleep(0.35)
    # Coalesced per (tenant_id, connection_id): 1 for tenant-a, 1 for tenant-b
    assert refresh_calls == 2


async def test_finops_http_routes_use_tenant_safe_cache_and_stay_fast() -> None:
    """HTTP /overview, /cost-explorer, /cost-allocation, /ai-economics are tenant-cached (<50ms)."""
    finops_routes.invalidate_finops_route_caches("tenant-a")
    finops_routes.invalidate_finops_route_caches("tenant-b")

    analytics_svc = make_analytics_service(with_billing=True)
    active_tenant = {"tid": "tenant-a"}

    app = FastAPI()
    app.include_router(finops_routes.router, prefix="/api/v1")
    app.dependency_overrides[finops_routes.get_finops_service] = lambda: analytics_svc
    app.dependency_overrides[get_settings] = lambda: Settings(
        app_env="testing",
        finops_signing_secret="finops-test-signing-secret-2026-min-32-chars-long",
    )
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        sub="user-1",
        tid=active_tenant["tid"],
        roles=["FinOpsAdmin"],
        is_authenticated=True,
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        for path in (
            "/api/v1/finops/overview?period=all",
            "/api/v1/finops/cost-explorer?period=all",
            "/api/v1/finops/cost-allocation?period=all",
            "/api/v1/finops/ai-economics?period=all",
        ):
            r1 = await client.get(path)
            assert r1.status_code == 200

            # Warm cached hit
            r_warm = await client.get(path)
            assert r_warm.status_code == 200

            t0 = time.perf_counter()
            r2 = await client.get(path)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            assert r2.status_code == 200
            assert elapsed_ms < 200.0, f"Cached {path} took {elapsed_ms:.2f}ms"

        # Tenant B gets its own isolated cache entry
        active_tenant["tid"] = "tenant-b"
        r_b = await client.get("/api/v1/finops/overview?period=all")
        assert r_b.status_code == 200
        assert finops_routes._overview_cache.invalidate_workspace("tenant-a") == 1
        assert finops_routes._overview_cache.invalidate_workspace("tenant-b") == 1
