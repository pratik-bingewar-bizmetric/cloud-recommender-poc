"""Phase 05.8-H.2: historical tenant migration tool and forward tenant stamping.

- Pure ownership-resolution rules of ``scripts/tenant_migration/migrate_default_tenant.py``.
- Forward stamping: billing persistence, rollups and the ingestion adapter never write the legacy
  ``default`` tenant when the owning tenant is known, and refuse legacy/mismatched jobs.
- Isolated PostgreSQL lifecycle (plan -> dry-run -> apply -> no-op -> rollback -> re-apply, drift
  refusal, runtime-identity refusal) with exact full-precision Decimal reconciliation. The
  isolated database and roles are created and dropped by this module; skips without a local admin.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import secrets
import subprocess
import sys
import threading
import uuid
from collections.abc import Generator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from cloud_recommender.db.models import (
    Base,
    BillingPriceRecordModel,
    BillingUsageRecordModel,
    CloudConnectionModel,
    FinopsDailyCostRollupModel,
)
from cloud_recommender.schemas.billing_ingestion import BillingPriceRecord, BillingUsageRecord
from cloud_recommender.services.databricks.billing_ingestion_service import (
    BillingIngestionService,
)
from cloud_recommender.services.databricks.databricks_ingestion_adapter import (
    TenantOwnershipError,
    verify_claimed_job_tenant,
)
from cloud_recommender.services.databricks.sql_client import DatabricksSqlService, LedgerHandle
from cloud_recommender.services.databricks.sql_rollup_service import (
    SqlRollupService,
    owners_from_connection_rows,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
TOOL_PATH = BACKEND_DIR / "scripts" / "tenant_migration" / "migrate_default_tenant.py"
ADMIN_URL = os.environ.get(
    "RLS_ISOLATION_ADMIN_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/postgres"
)


def _load_tool() -> Any:
    spec = importlib.util.spec_from_file_location("h2_migrate_default_tenant", TOOL_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


mdt = _load_tool()


def _claimant(
    row_id: str, tenant: str, ws: set[str], keys: set[str] | None = None, **kw: Any
) -> None:
    return mdt.Claimant(  # type: ignore[no-any-return]
        row_id=row_id,
        owner_tid=tenant,
        owner_oid_prefix="x",
        name=row_id,
        status="connected",
        archived=kw.get("archived", False),
        disabled=False,
        created_at="2026-12-01",
        workspaces=ws,
        keys=keys or {row_id},
        cloud=None,
    )


# ------------------------------------------------------------------------- ownership rules


def test_workspace_ownership_rules_mapped_ambiguous_unmapped_and_resolution() -> None:
    own = mdt.Ownership(
        claimants=[
            _claimant("c1", "tenant-a", {"ws-a", "ws-shared"}, {"c1", "conn-a"}),  # type: ignore[func-returns-value]
            _claimant("c2", "tenant-b", {"ws-b", "ws-shared"}),  # type: ignore[func-returns-value]
            _claimant("c3", "tenant-z", {"ws-a"}, archived=True),  # type: ignore[func-returns-value]
        ]
    )
    assert own.resolve_workspace("ws-a")[:2] == ("mapped", "tenant-a")
    assert own.resolve_workspace("ws-shared")[:2] == ("ambiguous", None)
    assert own.resolve_workspace("ws-orphan")[:2] == ("unmapped", None)
    assert own.resolve_workspace(None)[:2] == ("unmapped", None)
    # A resolution only applies when it names one of the claimants.
    own.resolutions = {"ws-shared": "tenant-q"}
    assert own.resolve_workspace("ws-shared")[:2] == ("ambiguous", None)
    own.resolutions = {"ws-shared": "tenant-b"}
    assert own.resolve_workspace("ws-shared")[:2] == ("mapped", "tenant-b")
    # Connection-id evidence wins over workspace claims, but must be workspace-consistent.
    own.resolutions = {}
    assert own.resolve_connection("conn-a", "ws-shared")[:2] == ("mapped", "tenant-a")
    assert own.resolve_connection("conn-a", "ws-b")[:2] == ("ambiguous", None)
    assert own.resolve_connection("unknown-conn", "ws-b")[:2] == ("mapped", "tenant-b")


def test_dsn_is_sanitized_everywhere() -> None:
    dsn = "postgresql+asyncpg://migrator:S3cr3t%21pw@db.example:5433/finops"
    assert mdt.sanitize_dsn(dsn) == "migrator@db.example:5433/finops"
    msg = mdt.redact(f"failed to connect {dsn} pw=S3cr3t%21pw", dsn)
    assert "S3cr3t" not in msg


def test_owner_lookup_helper_prefers_connection_and_can_disable_workspace_fallback() -> None:
    rows = [
        (uuid.uuid4(), "tenant-a", "111", {"connection_id": "conn-a"}),
        (
            uuid.uuid4(),
            "tenant-b",
            "222",
            {"workspace_url": "https://adb-333.1.azuredatabricks.net"},
        ),
        (uuid.uuid4(), "tenant-c", "222", {}),
    ]
    assert owners_from_connection_rows(rows, workspace_id="111", connection_id="conn-a") == {
        "tenant-a"
    }
    assert owners_from_connection_rows(rows, workspace_id="333") == {"tenant-b"}
    assert owners_from_connection_rows(rows, workspace_id="222") == {"tenant-b", "tenant-c"}
    assert (
        owners_from_connection_rows(
            rows, workspace_id="111", connection_id="other", fallback_to_workspace=False
        )
        == set()
    )


# ------------------------------------------------------------------------- forward stamping


class _FakeAsyncSession:
    def __init__(self, sync: Session) -> None:
        self.sync = sync

    async def run_sync(self, fn: Any) -> Any:
        return fn(self.sync)


@pytest.fixture
def ledger() -> Generator[tuple[LedgerHandle, Session], None, None]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    sync = sessionmaker(bind=engine)()
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    yield LedgerHandle(session=_FakeAsyncSession(sync), loop=loop), sync  # type: ignore[arg-type]
    loop.call_soon_threadsafe(loop.stop)
    thread.join(timeout=3)
    sync.close()


def _add_connection(sync: Session, tenant: str, ws: str, cfg: dict[str, Any] | None = None) -> None:
    sync.add(
        CloudConnectionModel(
            owner_tid=tenant,
            owner_oid="owner-1",
            provider="databricks",
            auth_method="pat",
            name=f"dbx {tenant}",
            scope_id=ws,
            integration_config=cfg or {},
        )
    )
    sync.commit()


def _usage(ws: str, rid: str, cost: str = "1.25") -> BillingUsageRecord:
    return BillingUsageRecord(
        record_id=rid,
        workspace_id=ws,
        sku_name="JOBS_COMPUTE",
        usage_start_time="2026-12-01T00:00:00Z",
        usage_end_time="2026-12-01T01:00:00Z",
        usage_date="2026-12-01",
        usage_unit="DBU",
        usage_quantity=Decimal("3.5"),
        effective_cost=Decimal(cost),
        source_row_hash=f"h-{rid}",
    )


def test_billing_persistence_stamps_owning_tenant(ledger: tuple[LedgerHandle, Session]) -> None:
    handle, sync = ledger
    _add_connection(sync, "tenant-owner", "ws-owned")
    _add_connection(sync, "tenant-x", "ws-shared")
    _add_connection(sync, "tenant-y", "ws-shared")
    svc = BillingIngestionService(sql_service=DatabricksSqlService(auth_type="mock"))
    svc.persist_usage_records_to_db(
        [_usage("ws-owned", "r1"), _usage("ws-shared", "r2"), _usage("ws-none", "r3")], handle
    )
    svc.persist_price_records_to_db(
        [
            BillingPriceRecord(
                sku_name="JOBS_COMPUTE",
                cloud="aws",
                currency_code="USD",
                usage_unit="DBU",
                price_default=Decimal("0.15"),
                price_start_time="2026-01-01T00:00:00Z",
            )
        ],
        handle,
        workspace_id="ws-owned",
    )
    sync.expire_all()
    got = {
        r.record_id: (r.tenant_id, r.effective_cost)
        for r in sync.execute(select(BillingUsageRecordModel)).scalars()
    }
    assert got["r1"][0] == "tenant-owner"
    # Ambiguous or unknown ownership is never guessed: legacy placeholder, logged.
    assert got["r2"][0] == "default" and got["r3"][0] == "default"
    assert Decimal(str(got["r1"][1])) == Decimal("1.25")
    assert sync.execute(select(BillingPriceRecordModel.tenant_id)).scalar_one() == "tenant-owner"

    explicit = BillingIngestionService(
        sql_service=DatabricksSqlService(auth_type="mock"), tenant_id="tenant-explicit"
    )
    explicit.persist_usage_records_to_db([_usage("ws-none", "r4")], handle)
    sync.expire_all()
    r4 = sync.execute(
        select(BillingUsageRecordModel).where(BillingUsageRecordModel.record_id == "r4")
    ).scalar_one()
    assert r4.tenant_id == "tenant-explicit"


async def test_rollups_resolve_owner_instead_of_default(
    ledger: tuple[LedgerHandle, Session],
) -> None:
    _handle, sync = ledger
    _add_connection(sync, "tenant-owner", "ws-roll")
    for i, cost in enumerate(("0.25", "0.5")):  # SQLite SUM is binary float
        sync.add(
            BillingUsageRecordModel(
                id=uuid.uuid4(),
                tenant_id="tenant-owner",
                record_id=f"rr{i}",
                source_row_hash=f"hh{i}",
                workspace_id="ws-roll",
                sku_name="JOBS_COMPUTE",
                cloud="aws",
                usage_start_time=datetime(2026, 12, 1, tzinfo=UTC),
                usage_end_time=datetime(2026, 12, 1, 1, tzinfo=UTC),
                usage_date="2026-12-01",
                usage_unit="DBU",
                usage_quantity=Decimal("1"),
                effective_cost=Decimal(cost),
                pricing_matched=True,
                currency="USD",
                cost_basis="LIST_PRICE_ESTIMATE",
                match_status="MATCHED",
            )
        )
    sync.commit()
    for legacy in (None, "default"):
        n = await SqlRollupService().refresh_rollups_for_workspace(sync, legacy, "ws-roll")
        assert n == 1
        rows = sync.execute(select(FinopsDailyCostRollupModel)).scalars().all()
        assert {r.tenant_id for r in rows} == {"tenant-owner"}
        total = sum((Decimal(str(r.total_effective_cost)) for r in rows), Decimal(0))
        assert total == Decimal("0.75")


class _RowsSession:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self.rows = rows

    async def execute(self, _stmt: Any) -> Any:
        return SimpleNamespace(all=lambda: self.rows)


async def test_adapter_refuses_legacy_default_and_mismatched_connection_jobs() -> None:
    rows = [(uuid.uuid4(), "tenant-a", "ws-1", {"connection_id": "conn-a"})]

    def claimed(tenant: str, conn: str = "conn-a", ws: str = "ws-1") -> Any:
        return SimpleNamespace(tenant_id=tenant, connection_id=conn, workspace_id=ws)

    with pytest.raises(TenantOwnershipError) as exc:
        await verify_claimed_job_tenant(_RowsSession(rows), claimed("default"))  # type: ignore[arg-type]
    assert exc.value.code == "LEGACY_DEFAULT_TENANT_JOB"
    with pytest.raises(TenantOwnershipError) as exc:
        await verify_claimed_job_tenant(_RowsSession(rows), claimed("tenant-b"))  # type: ignore[arg-type]
    assert exc.value.code == "CONNECTION_TENANT_MISMATCH"
    assert await verify_claimed_job_tenant(_RowsSession(rows), claimed("tenant-a")) == "tenant-a"  # type: ignore[arg-type]
    # A workspace claim by another tenant alone is not a mismatch (shared workspaces are legal).
    assert (
        await verify_claimed_job_tenant(_RowsSession(rows), claimed("tenant-b", "conn-b"))  # type: ignore[arg-type]
        == "tenant-b"
    )


# ------------------------------------------------------------------------- isolated lifecycle


def _url(db: str, user: str | None = None, pw: str | None = None) -> str:
    from sqlalchemy.engine import make_url

    u = make_url(ADMIN_URL).set(database=db)
    if user:
        u = u.set(username=user, password=pw)
    return u.render_as_string(hide_password=False)


def _admin(sql: str, db: str = "postgres") -> Any:
    import asyncpg  # type: ignore[import-untyped]

    async def _go() -> Any:
        conn = await asyncpg.connect(_url(db).replace("+asyncpg", ""))
        try:
            return await conn.fetch(sql)
        finally:
            await conn.close()

    return asyncio.run(_go())


WS_A, WS_B, WS_SHARED, WS_ORPHAN = "910000000000001", "910000000000002", "910000000000003", "9199"
COSTS = {
    WS_A: ["0.123456789012345678", "10.000000000000000001", "2.5"],
    WS_B: ["7.777777777777777777", "0.000000000000000001"],
    WS_SHARED: ["3.333333333333333333"],
    WS_ORPHAN: ["4.444444444444444444"],
}


@pytest.fixture(scope="module")
def iso_db() -> Generator[dict[str, str], None, None]:
    try:
        _admin("SELECT 1")
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"Local PostgreSQL administrator not reachable: {exc!r}")
    suffix = secrets.token_hex(4)
    db = f"finops_h2_migr_test_{suffix}"
    login, pw = f"h2_test_login_{suffix}", secrets.token_urlsafe(16)
    _admin(f'CREATE DATABASE "{db}"')
    try:
        _admin(
            "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='finops_app_runtime') "
            "THEN CREATE ROLE finops_app_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS; END IF; END $$;"
        )
        _admin(
            f"CREATE ROLE {login} LOGIN PASSWORD '{pw}' NOSUPERUSER NOBYPASSRLS NOCREATEROLE "
            f"NOCREATEDB INHERIT IN ROLE finops_app_runtime"
        )
        _admin(f'GRANT CONNECT ON DATABASE "{db}" TO {login}')
        env = {
            **os.environ,
            "APP_ENV": "testing",
            "DATABASE_URL": _url(db),
            "MIGRATION_DATABASE_URL": _url(db),
        }
        mig = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=BACKEND_DIR,
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert mig.returncode == 0, mig.stderr[-2000:]
        stmts = [
            "INSERT INTO cloud_connections (owner_tid, owner_oid, provider, auth_method, name, "
            f"scope_id, integration_config) VALUES ('tenant-a','u','databricks','pat','a','{WS_A}',"
            "'{\"connection_id\":\"conn-a\"}'::jsonb), ('tenant-b','u','databricks','pat','b',"
            f"'{WS_B}','{{}}'::jsonb), ('tenant-a','u','databricks','pat','a2','{WS_SHARED}',"
            f"'{{}}'::jsonb), ('tenant-b','u','databricks','pat','b2','{WS_SHARED}','{{}}'::jsonb)"
        ]
        for ws, costs in COSTS.items():
            for i, c in enumerate(costs):
                stmts.append(
                    "INSERT INTO billing_usage_records (id, record_id, workspace_id, sku_name, cloud,"
                    " usage_start_time, usage_end_time, usage_date, usage_unit, usage_quantity,"
                    " source_row_hash, effective_cost, currency, tenant_id) VALUES "
                    f"(gen_random_uuid(), 'r-{ws}-{i}', '{ws}', 'JOBS', 'aws', now(), now(),"
                    f" '2026-12-01', 'DBU', 1.5, 'h-{ws}-{i}', {c}, 'USD', 'default')"
                )
            stmts.append(
                "INSERT INTO finops_daily_cost_rollups (id, tenant_id, workspace_id, usage_date,"
                " cloud, sku_name, usage_unit, cost_basis, match_status, total_effective_cost,"
                f" row_count) VALUES (gen_random_uuid(), 'default', '{ws}', '2026-12-01', 'aws',"
                f" 'JOBS', 'DBU', 'LIST', 'MATCHED', {sum(Decimal(x) for x in costs)}, {len(costs)})"
            )
        for s in stmts:
            _admin(s, db)
        yield {"db": db, "admin": _url(db), "login": _url(db, login, pw)}
    finally:
        _admin(f'DROP DATABASE IF EXISTS "{db}" WITH (FORCE)')
        _admin(f"DROP ROLE IF EXISTS {login}")


def _run(args: list[str], dsn: str) -> int:
    return mdt.main([*args[:1], "--dsn", dsn, *args[1:]])  # type: ignore[no-any-return]


def _billing(db: str) -> dict[str, tuple[int, Decimal]]:
    rows = _admin(
        "SELECT tenant_id, count(*) n, sum(effective_cost) c FROM billing_usage_records GROUP BY 1",
        db,
    )
    return {r["tenant_id"]: (r["n"], r["c"]) for r in rows}


def test_isolated_plan_apply_idempotent_rollback_reapply_and_reconcile(
    iso_db: dict[str, str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db, admin = iso_db["db"], iso_db["admin"]
    plan = tmp_path / "plan.json"
    before = _billing(db)
    total = sum(Decimal(c) for cs in COSTS.values() for c in cs)
    assert before == {"default": (7, total)}

    # The restricted runtime login is refused outright.
    with pytest.raises(SystemExit, match="Refusing"):
        _run(["analyze"], iso_db["login"])

    assert _run(["plan", "--out", str(plan)], admin) == 0
    sha = json.loads(capsys.readouterr().out)["plan_sha256"]
    body = json.loads(plan.read_text())
    assert body["ownership"]["workspaces"][WS_SHARED]["status"] == "ambiguous"
    assert body["ownership"]["workspaces"][WS_ORPHAN]["status"] == "unmapped"
    moves = {m["target_tenant"]: m for m in body["tables"]["billing_usage_records"]["moves"]}
    assert {t: m["row_count"] for t, m in moves.items()} == {"tenant-a": 3, "tenant-b": 2}
    assert Decimal(moves["tenant-a"]["sums"]["effective_cost"]) == sum(
        Decimal(c) for c in COSTS[WS_A]
    )

    with pytest.raises(SystemExit, match="--confirm"):
        _run(["apply", "--plan", str(plan), "--confirm", "0" * 64], admin)
    assert _run(["dry-run", "--plan", str(plan)], admin) == 0
    assert _billing(db) == before  # rolled back

    assert _run(["apply", "--plan", str(plan), "--confirm", sha], admin) == 0
    after = _billing(db)
    a_sum = sum(Decimal(c) for c in COSTS[WS_A])
    b_sum = sum(Decimal(c) for c in COSTS[WS_B])
    assert after == {
        "tenant-a": (3, a_sum),
        "tenant-b": (2, b_sum),
        "default": (2, total - a_sum - b_sum),  # ambiguous + unmapped stay 'default'
    }
    assert sum(v[1] for v in after.values()) == total  # exact Decimal reconciliation
    rollups = _admin(
        "SELECT tenant_id, sum(total_effective_cost) c FROM finops_daily_cost_rollups GROUP BY 1",
        db,
    )
    assert {r["tenant_id"]: r["c"] for r in rollups}["tenant-a"] == a_sum

    capsys.readouterr()
    assert _run(["apply", "--plan", str(plan), "--confirm", sha], admin) == 0
    assert "NO-OP" in capsys.readouterr().out
    assert _run(["verify", "--plan", str(plan), "--expect", "applied"], admin) == 0

    assert _run(["rollback", "--plan", str(plan), "--confirm", sha], admin) == 0
    assert _billing(db) == before
    capsys.readouterr()
    assert _run(["rollback", "--plan", str(plan), "--confirm", sha], admin) == 0
    assert "NO-OP" in capsys.readouterr().out

    # Drift since planning is refused; once removed, re-apply succeeds.
    _admin(
        "INSERT INTO billing_usage_records (id, record_id, workspace_id, sku_name, cloud,"
        " usage_start_time, usage_end_time, usage_date, usage_unit, usage_quantity,"
        f" source_row_hash, tenant_id) VALUES ('00000000-0000-0000-0000-0000000000d1', 'drift',"
        f" '{WS_A}', 'JOBS', 'aws', now(), now(), '2026-12-02', 'DBU', 1, 'drift', 'default')",
        db,
    )
    with pytest.raises(SystemExit, match="no longer matches"):
        _run(["apply", "--plan", str(plan), "--confirm", sha], admin)
    _admin("DELETE FROM billing_usage_records WHERE record_id='drift'", db)
    assert _run(["apply", "--plan", str(plan), "--confirm", sha], admin) == 0
    assert _billing(db) == after
    audits = list(tmp_path.glob("audit_*.json"))
    assert audits and all("postgres:" not in a.read_text() for a in audits)
