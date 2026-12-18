#!/usr/bin/env python3
"""Owner-applied historical tenant migration: legacy ``default`` Databricks data -> owning tenant.

Phase 05.8-H.2. This is an operational tool for the database owner, NOT an Alembic revision.

Subcommands
-----------
analyze   Read-only ownership analysis (workspace/connection -> tenant, ambiguities, unmapped).
plan      Read-only. Writes a JSON plan (per-table/per-tenant counts, full-precision Decimal sums,
          primary-key digests) plus a gzip keys file (primary key -> previous tenant). Prints the
          plan SHA-256 that ``apply``/``rollback`` must be confirmed with.
dry-run   Executes the plan inside a transaction and ROLLS BACK; prints the pre/post report.
apply     Requires ``--plan`` and ``--confirm <plan_sha256>``. One transaction. Idempotent (a second
          run is a no-op). Refuses if the database no longer matches the plan. Writes an audit file.
rollback  Restores the previous tenant from the plan's saved key mapping. Transactional, idempotent.
verify    Reconciliation: state of every planned move, table totals and per-tenant totals.

Identity: connects with ``--dsn`` or ``MIGRATION_DATABASE_URL`` only (never ``DATABASE_URL``) and
refuses to run as the application runtime role (or any login that is a member of it). The identity
must be SUPERUSER/BYPASSRLS, or own the affected tables (then forced RLS is suspended only inside
the migration transaction and restored before commit). DSN passwords are never printed.
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import hashlib
import json
import os
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

TOOL_VERSION = "05.8-H.2/1"
PLAN_FORMAT = "dbx-finops-tenant-migration-plan/1"
KEYS_FORMAT = "dbx-finops-tenant-migration-keys/1"
LEGACY_TENANT = "default"
DEFAULT_RUNTIME_ROLE = "finops_app_runtime"
_ADB_HOST_WS_RE = re.compile(r"adb-(\d+)\.", re.IGNORECASE)
_IDENT_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
_TENANT_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")

# Tenant-owned tables that carry Databricks FinOps data derived from a workspace/connection.
# rule "linked": connection_id (when the column exists) then workspace_id (when it exists).
# rule "price": account_id -> workspaces of that account, else cloud -> workspaces of that cloud.
IN_SCOPE: dict[str, str] = {
    "billing_usage_records": "linked",
    "finops_daily_cost_rollups": "linked",
    "billing_price_records": "price",
    "databricks_ai_invocation_records": "linked",
    "databricks_complexity_assessments": "linked",
    "databricks_compute_snapshots": "linked",
    "databricks_compute_utilization": "linked",
    "databricks_cost_attributions": "linked",
    "databricks_dbu_usage_records": "linked",
    "databricks_ingestion_checkpoints": "linked",
    "databricks_job_runs": "linked",
    "databricks_job_snapshots": "linked",
    "databricks_job_tasks": "linked",
    "databricks_optimization_recommendations": "linked",
    "databricks_optimization_runs": "linked",
    "databricks_source_findings": "linked",
    "databricks_source_records": "linked",
    "finops_alert_events": "linked",
    "finops_resource_history": "linked",
    "finops_ingestion_jobs": "linked",
    "finops_ingestion_batches": "linked",
    "finops_refresh_history": "linked",
    "workload_owner_mappings": "linked",
    "workload_permission_findings": "linked",
}

_AWS_NATIVE = (
    "Native AWS module (not Databricks). Owned via cloud_connections.id; the module already "
    "re-ingested current inventory under the owner tenant, so moving these legacy snapshots would "
    "duplicate inventory. Separate owner decision (archive/purge or migrate) - not in H.2 scope."
)
EXCLUDED: dict[str, str] = {
    "access_requests": "Email approval-link flow, not yet tenant-RLS protected (H.1 blocker 2); "
    "has cascading child tables. Changing tenant would break pending approval links.",
    "notification_events": "Cross-tenant outbox (H.1 blocker 2); delivery state, not financial data.",
    "notification_device_subscriptions": "Cross-tenant outbox (H.1 blocker 2).",
    "notification_preferences": "Cross-tenant outbox (H.1 blocker 2).",
    "customer_active_sessions": "Presence leases; already tenant-stamped by the session layer.",
    "customer_refresh_settings": "Per-tenant settings; already tenant-stamped.",
    "cloud_connection_audit_events": "Connection audit trail; already tenant-stamped.",
    "cloud_connection_capabilities": "Connection capability cache; already tenant-stamped.",
    **dict.fromkeys(
        (
            "aws_ai_billing_snapshots",
            "aws_ai_recommendation_sets",
            "aws_bedrock_invocation_records",
            "aws_cloudtrail_events",
            "aws_database_recovery_points",
            "aws_database_resources",
            "aws_glue_job_runs",
            "aws_glue_jobs",
            "aws_glue_workflows",
            "aws_historical_resource_signals",
            "aws_lambda_functions",
            "aws_observability_metric_points",
            "aws_s3_buckets",
        ),
        _AWS_NATIVE,
    ),
}
# Tables whose RLS must not hide rows from an owner-mode (non-bypass) migration identity.
VISIBILITY_TABLES = ("cloud_connections",)

_NUMERIC_TYPES = ("numeric", "integer", "bigint", "smallint", "double precision", "real")


# ---------------------------------------------------------------------------------- utilities


def sanitize_dsn(dsn: str) -> str:
    """``user@host:port/db`` without the password (safe to print)."""
    parts = urlsplit(dsn.replace("+asyncpg", ""))
    user = parts.username or "?"
    host = parts.hostname or "?"
    port = parts.port or 5432
    db = (parts.path or "/").lstrip("/") or "?"
    return f"{user}@{host}:{port}/{db}"


def redact(text: str, dsn: str | None = None) -> str:
    """Remove any ``scheme://user:password@`` credentials (and the DSN password) from text."""
    out = re.sub(r"(://[^/\s:@]*):[^@\s/]*@", r"\1:***@", str(text))
    if dsn:
        pw = urlsplit(dsn.replace("+asyncpg", "")).password
        if pw:
            out = out.replace(pw, "***")
    return out


def _q(ident: str) -> str:
    if not _IDENT_RE.match(ident):
        raise ValueError(f"Unsafe SQL identifier: {ident!r}")
    return f'"{ident}"'


def _round2(v: str | None) -> str | None:
    return None if v is None else str(Decimal(v).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def canonical_json(obj: Any) -> bytes:
    return (json.dumps(obj, sort_keys=True, indent=2, default=str) + "\n").encode("utf-8")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def pk_digest(ids: list[str]) -> str:
    return sha256_bytes("\n".join(sorted(ids)).encode("utf-8"))


def connection_workspace_ids(scope_id: Any, cfg: Any) -> set[str]:
    cfg = cfg if isinstance(cfg, dict) else {}
    found = {str(scope_id).strip()} if scope_id else set()
    if cfg.get("workspace_id"):
        found.add(str(cfg["workspace_id"]).strip())
    m = _ADB_HOST_WS_RE.search(str(cfg.get("workspace_url") or ""))
    if m:
        found.add(m.group(1))
    return {w for w in found if w}


def connection_keys(conn_id: Any, cfg: Any) -> set[str]:
    cfg = cfg if isinstance(cfg, dict) else {}
    keys = {str(conn_id)} if conn_id else set()
    if cfg.get("connection_id"):
        keys.add(str(cfg["connection_id"]).strip())
    return {k for k in keys if k}


# ---------------------------------------------------------------------------------- ownership


@dataclass
class Claimant:
    row_id: str
    owner_tid: str
    owner_oid_prefix: str
    name: str
    status: str
    archived: bool
    disabled: bool
    created_at: str
    workspaces: set[str]
    keys: set[str]
    cloud: str | None
    owner_app_user_organization: str | None = None

    def public(self) -> dict[str, Any]:
        return {
            "connection_row_id": self.row_id,
            "owner_tid": self.owner_tid,
            "owner_oid_prefix": self.owner_oid_prefix,
            "name": self.name,
            "status": self.status,
            "archived": self.archived,
            "disabled": self.disabled,
            "created_at": self.created_at,
            "claimed_workspaces": sorted(self.workspaces),
            "connection_keys": sorted(self.keys),
            "cloud": self.cloud,
            "owner_app_user_organization": self.owner_app_user_organization,
        }


@dataclass
class Ownership:
    claimants: list[Claimant]
    resolutions: dict[str, str] = field(default_factory=dict)

    def active(self) -> list[Claimant]:
        return [c for c in self.claimants if not c.archived]

    def workspace_claims(self, ws: str) -> list[Claimant]:
        return [c for c in self.active() if ws in c.workspaces]

    def resolve_workspace(self, ws: str | None) -> tuple[str, str | None, str]:
        """(status, tenant, evidence) with status mapped|ambiguous|unmapped."""
        if not ws:
            return "unmapped", None, "row has no workspace_id"
        claims = self.workspace_claims(ws)
        tenants = sorted({c.owner_tid for c in claims})
        ids = ",".join(sorted(c.row_id for c in claims))
        if len(tenants) == 1:
            return "mapped", tenants[0], f"workspace {ws} claimed only by connection(s) {ids}"
        if not tenants:
            return "unmapped", None, f"no Databricks connection claims workspace {ws}"
        chosen = self.resolutions.get(ws)
        if chosen and chosen in tenants:
            return (
                "mapped",
                chosen,
                f"workspace {ws} claimed by tenants {tenants}; owner resolution -> {chosen}",
            )
        return "ambiguous", None, f"workspace {ws} claimed by tenants {tenants} ({ids})"

    def resolve_connection(self, cid: str | None, ws: str | None) -> tuple[str, str | None, str]:
        if cid:
            matches = [c for c in self.active() if cid in c.keys]
            tenants = sorted({c.owner_tid for c in matches})
            if len(tenants) == 1:
                c0 = matches[0]
                if ws and any(c.workspaces and ws not in c.workspaces for c in matches):
                    return (
                        "ambiguous",
                        None,
                        f"connection {cid} -> {c0.row_id} does not claim workspace {ws}",
                    )
                ids = ",".join(sorted(c.row_id for c in matches))
                return "mapped", tenants[0], f"connection_id {cid} -> connection(s) {ids}"
            if len(tenants) > 1:
                return "ambiguous", None, f"connection_id {cid} matches tenants {tenants}"
        return self.resolve_workspace(ws)


async def load_ownership(conn: Any, resolutions: dict[str, str]) -> Ownership:
    rows = await conn.fetch(
        "SELECT id::text AS id, owner_tid, owner_oid, name, scope_id, status, "
        "archived_at IS NOT NULL AS archived, disabled_at IS NOT NULL AS disabled, created_at, "
        "integration_config::text AS cfg FROM cloud_connections WHERE provider = 'databricks' "
        "ORDER BY created_at, id"
    )
    orgs: dict[str, str] = {}
    if await conn.fetchval(
        "SELECT to_regclass('public.app_users') IS NOT NULL "
        "AND has_table_privilege('public.app_users', 'SELECT')"
    ):
        # Corroborating evidence only (owner organization); never used to assign ownership.
        for r in await conn.fetch("SELECT id::text AS id, organization FROM app_users"):
            orgs[r["id"]] = r["organization"]
    claimants = []
    for r in rows:
        cfg = json.loads(r["cfg"] or "{}")
        claimants.append(
            Claimant(
                row_id=r["id"],
                owner_tid=r["owner_tid"],
                owner_oid_prefix=(r["owner_oid"] or "")[:8],
                name=r["name"],
                status=r["status"],
                archived=bool(r["archived"]),
                disabled=bool(r["disabled"]),
                created_at=r["created_at"].isoformat(),
                workspaces=connection_workspace_ids(r["scope_id"], cfg),
                keys=connection_keys(r["id"], cfg),
                cloud=cfg.get("cloud"),
                owner_app_user_organization=orgs.get(r["owner_oid"] or ""),
            )
        )
    own = Ownership(claimants=claimants, resolutions=dict(resolutions))
    for ws, tenant in resolutions.items():
        claim_tenants = {c.owner_tid for c in own.workspace_claims(ws)}
        if len(claim_tenants) < 2:
            raise SystemExit(
                f"--resolve {ws}: workspace is not ambiguous (claimants {claim_tenants})"
            )
        if tenant not in claim_tenants:
            raise SystemExit(
                f"--resolve {ws}={tenant}: tenant is not a claimant ({sorted(claim_tenants)})"
            )
    return own


# ---------------------------------------------------------------------------------- catalog


async def tenant_tables(conn: Any) -> list[str]:
    rows = await conn.fetch(
        "SELECT table_name FROM information_schema.columns WHERE table_schema='public' "
        "AND column_name='tenant_id' ORDER BY 1"
    )
    return [r["table_name"] for r in rows]


async def table_meta(conn: Any, table: str) -> dict[str, Any]:
    cols = await conn.fetch(
        "SELECT column_name, data_type, udt_name FROM information_schema.columns "
        "WHERE table_schema='public' AND table_name=$1 ORDER BY ordinal_position",
        table,
    )
    by = {c["column_name"]: c for c in cols}
    if "id" not in by:
        raise SystemExit(f"{table}: no 'id' primary key column; tool cannot track rows")
    numeric = [c["column_name"] for c in cols if c["data_type"] in _NUMERIC_TYPES]
    return {
        "columns": set(by),
        "id_type": by["id"]["udt_name"],
        "numeric": numeric,
        "has_cloud": "cloud" in by,
    }


def _sum_exprs(meta: dict[str, Any]) -> list[tuple[str, str]]:
    return [(c, f"sum({_q(c)}::numeric)::text") for c in meta["numeric"]]


async def stats_for_ids(conn: Any, table: str, meta: dict, ids: list[str], tenant: str) -> dict:
    sums = _sum_exprs(meta)
    sel = ", ".join(["count(*)"] + [e for _, e in sums])
    row = await conn.fetchrow(
        f"SELECT {sel} FROM {_q(table)} WHERE id = ANY($1::{meta['id_type']}[]) AND tenant_id = $2",
        ids,
        tenant,
    )
    return {"row_count": int(row[0]), "sums": {c: row[i + 1] for i, (c, _) in enumerate(sums)}}


async def table_totals(conn: Any, table: str, meta: dict) -> dict:
    sums = _sum_exprs(meta)
    sel = ", ".join(["count(*)"] + [e for _, e in sums])
    row = await conn.fetchrow(f"SELECT {sel} FROM {_q(table)}")
    per_tenant = {}
    for r in await conn.fetch(
        f"SELECT tenant_id, {sel} FROM {_q(table)} GROUP BY tenant_id ORDER BY tenant_id"
    ):
        per_tenant[r[0]] = {
            "row_count": int(r[1]),
            "sums": {c: r[i + 2] for i, (c, _) in enumerate(sums)},
        }
    return {
        "row_count": int(row[0]),
        "sums": {c: row[i + 1] for i, (c, _) in enumerate(sums)},
        "per_tenant": per_tenant,
    }


async def financial_report(conn: Any) -> dict[str, Any]:
    """Per-cloud, per-tenant billing and rollup totals at full precision (display = HALF_UP 2dp)."""
    out: dict[str, Any] = {}
    if await conn.fetchval("SELECT to_regclass('public.billing_usage_records') IS NOT NULL"):
        rows = await conn.fetch(
            "SELECT tenant_id, lower(cloud) AS cloud, currency, count(*) AS n, "
            "sum(effective_cost)::text AS cost FROM billing_usage_records GROUP BY 1,2,3 ORDER BY 1,2,3"
        )
        out["billing_usage_records"] = _fin_rows(rows)
    if await conn.fetchval("SELECT to_regclass('public.finops_daily_cost_rollups') IS NOT NULL"):
        rows = await conn.fetch(
            "SELECT tenant_id, lower(cloud) AS cloud, currency, sum(row_count) AS n, "
            "sum(total_effective_cost)::text AS cost, count(*) AS rollup_rows "
            "FROM finops_daily_cost_rollups GROUP BY 1,2,3 ORDER BY 1,2,3"
        )
        out["finops_daily_cost_rollups"] = _fin_rows(rows, extra="rollup_rows")
    return out


def _fin_rows(rows: list, extra: str | None = None) -> dict[str, Any]:
    detail, by_cloud, by_tenant = (
        [],
        defaultdict(lambda: [0, Decimal(0)]),
        defaultdict(lambda: [0, Decimal(0)]),
    )
    total_n, total_cost = 0, Decimal(0)
    for r in rows:
        cost = Decimal(r["cost"]) if r["cost"] is not None else None
        item = {
            "tenant_id": r["tenant_id"],
            "cloud": r["cloud"],
            "currency": r["currency"],
            "source_rows": int(r["n"]),
            "cost_full_precision": None if cost is None else str(cost),
            "cost_display": None if cost is None else _round2(str(cost)),
        }
        if extra:
            item[extra] = int(r[extra])
        detail.append(item)
        c = by_cloud[f"{r['cloud']}|{r['currency']}"]
        t = by_tenant[f"{r['tenant_id']}|{r['currency']}"]
        for agg in (c, t):
            agg[0] += int(r["n"])
            agg[1] += cost or Decimal(0)
        total_n += int(r["n"])
        total_cost += cost or Decimal(0)
    fmt = lambda d: {  # noqa: E731
        k: {
            "source_rows": v[0],
            "cost_full_precision": str(v[1]),
            "cost_display": _round2(str(v[1])),
        }
        for k, v in sorted(d.items())
    }
    return {
        "detail": detail,
        "by_cloud_currency": fmt(by_cloud),
        "by_tenant_currency": fmt(by_tenant),
        "combined": {
            "source_rows": total_n,
            "cost_full_precision": str(total_cost),
            "cost_display": _round2(str(total_cost)),
        },
    }


# ---------------------------------------------------------------------------------- planning


async def build_plan(conn: Any, own: Ownership) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return (plan_body, keys) computed from the current database state."""
    present = await tenant_tables(conn)
    tables: dict[str, Any] = {}
    keys: dict[str, dict[str, list[str]]] = {}
    excluded: dict[str, Any] = {}
    ambiguity: list[dict[str, Any]] = []

    ws_accounts: dict[str, set[str]] = defaultdict(set)
    ws_clouds: dict[str, set[str]] = defaultdict(set)
    if "billing_usage_records" in present:
        for r in await conn.fetch(
            "SELECT DISTINCT workspace_id, account_id, lower(cloud) AS cloud FROM billing_usage_records"
        ):
            if r["account_id"]:
                ws_accounts[r["account_id"]].add(r["workspace_id"])
            ws_clouds[r["cloud"]].add(r["workspace_id"])

    for table in present:
        default_rows = await conn.fetchval(
            f"SELECT count(*) FROM {_q(table)} WHERE tenant_id = $1", LEGACY_TENANT
        )
        if table not in IN_SCOPE:
            excluded[table] = {
                "default_rows": int(default_rows),
                "reason": EXCLUDED.get(
                    table, "UNCLASSIFIED: not a known table; needs owner review."
                ),
            }
            continue
        meta = await table_meta(conn, table)
        rule = IN_SCOPE[table]
        cols = meta["columns"]
        groups: dict[tuple, list[str]] = defaultdict(list)
        if rule == "price":
            q = (
                f"SELECT id::text AS id, account_id AS a, lower(cloud) AS b FROM {_q(table)} "
                "WHERE tenant_id = $1"
            )
        else:
            c_expr = "connection_id::text" if "connection_id" in cols else "NULL::text"
            w_expr = "workspace_id::text" if "workspace_id" in cols else "NULL::text"
            q = f"SELECT id::text AS id, {c_expr} AS a, {w_expr} AS b FROM {_q(table)} WHERE tenant_id = $1"
        for r in await conn.fetch(q, LEGACY_TENANT):
            groups[(r["a"], r["b"])].append(r["id"])

        moves: dict[str, dict[str, Any]] = {}
        retained: list[dict[str, Any]] = []
        for (a, b), ids in sorted(groups.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]))):
            if rule == "price":
                wss = ws_accounts.get(a, set()) if a else ws_clouds.get(b or "", set())
                basis = f"account {a}" if a else f"cloud {b} (account_id NULL)"
                results = {own.resolve_workspace(w) for w in wss}
                tenants = {t for s, t, _ in results if s == "mapped"}
                if wss and len(tenants) == 1 and all(s == "mapped" for s, _, _ in results):
                    status, tenant = "mapped", next(iter(tenants))
                    evidence = f"{basis} -> workspaces {sorted(wss)} -> tenant {tenant}"
                elif not wss:
                    status, tenant, evidence = "unmapped", None, f"{basis}: no billed workspace"
                else:
                    status, tenant = "ambiguous", None
                    evidence = f"{basis} -> workspaces {sorted(wss)} -> {sorted(map(str, results))}"
                group = {"account_id": a, "cloud": b}
            else:
                status, tenant, evidence = own.resolve_connection(a, b)
                group = {"connection_id": a, "workspace_id": b}
            if status == "mapped":
                mv = moves.setdefault(tenant, {"ids": [], "evidence": []})
                mv["ids"].extend(ids)
                mv["evidence"].append({**group, "rows": len(ids), "evidence": evidence})
            else:
                st = await stats_for_ids(conn, table, meta, ids, LEGACY_TENANT)
                entry = {"table": table, "status": status, **group, "evidence": evidence, **st}
                retained.append(entry)
                if status == "ambiguous":
                    ambiguity.append(entry)

        table_moves = []
        keys[table] = {}
        for tenant, mv in sorted(moves.items()):
            ids = sorted(mv["ids"])
            st = await stats_for_ids(conn, table, meta, ids, LEGACY_TENANT)
            pre_existing = await conn.fetchval(
                f"SELECT count(*) FROM {_q(table)} WHERE tenant_id = $1", tenant
            )
            table_moves.append(
                {
                    "target_tenant": tenant,
                    "row_count": len(ids),
                    "pk_digest": pk_digest(ids),
                    "sums": st["sums"],
                    "pre_existing_target_rows": int(pre_existing),
                    "evidence": mv["evidence"],
                }
            )
            keys[table][tenant] = ids
        tables[table] = {
            "rule": rule,
            "id_type": meta["id_type"],
            "default_rows": int(default_rows),
            "moves": table_moves,
            "retained": retained,
            "totals": await table_totals(conn, table, meta),
        }

    workspaces: dict[str, Any] = {}
    seen_ws = set()
    for t in ("billing_usage_records", "finops_daily_cost_rollups"):
        if t in present:
            for r in await conn.fetch(
                f"SELECT workspace_id, count(*) AS n FROM {_q(t)} WHERE tenant_id=$1 GROUP BY 1",
                LEGACY_TENANT,
            ):
                seen_ws.add(r["workspace_id"])
    for c in own.claimants:
        seen_ws |= c.workspaces
    for ws in sorted(seen_ws):
        status, tenant, evidence = own.resolve_workspace(ws)
        workspaces[ws] = {
            "status": status,
            "tenant": tenant,
            "evidence": evidence,
            "claimants": [c.public() for c in own.claimants if ws in c.workspaces],
        }

    srv = await conn.fetchrow("SELECT current_database() AS db, version() AS v")
    body = {
        "format": PLAN_FORMAT,
        "tool_version": TOOL_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        "source": {"database": srv["db"], "server_version": srv["v"].split(",")[0]},
        "legacy_tenant": LEGACY_TENANT,
        "resolutions": own.resolutions,
        "ownership": {
            "connections": [c.public() for c in own.claimants],
            "workspaces": workspaces,
        },
        "tables": tables,
        "excluded_tables": excluded,
        "ambiguities": ambiguity,
        "financial_report": await financial_report(conn),
    }
    return body, {"format": KEYS_FORMAT, "previous_tenant": LEGACY_TENANT, "moves": keys}


def plan_fingerprint(body: dict[str, Any]) -> dict[str, Any]:
    """Comparable essence of a plan: ownership decisions and the exact rows/sums to move."""
    return {
        "resolutions": body["resolutions"],
        "workspaces": {
            k: (v["status"], v["tenant"]) for k, v in body["ownership"]["workspaces"].items()
        },
        "tables": {
            t: {
                "default_rows": v["default_rows"],
                "moves": [
                    (m["target_tenant"], m["row_count"], m["pk_digest"], m["sums"])
                    for m in v["moves"]
                ],
                "retained": sorted(
                    (
                        r["status"],
                        str(r.get("connection_id") or r.get("account_id")),
                        str(r.get("workspace_id") or r.get("cloud")),
                        r["row_count"],
                    )
                    for r in v["retained"]
                ),
            }
            for t, v in body["tables"].items()
        },
    }


# ---------------------------------------------------------------------------------- db session


@dataclass
class Identity:
    session_user: str
    current_user: str
    superuser: bool
    bypassrls: bool
    runtime_member: bool
    mode: str  # bypass | owner


async def connect(dsn: str) -> Any:
    import asyncpg

    url = dsn.replace("postgresql+asyncpg://", "postgresql://")
    kwargs: dict[str, Any] = {}
    ssl_mode = os.environ.get("MIGRATION_DB_SSL_MODE")
    if ssl_mode in ("require", "verify-ca", "verify-full"):
        import ssl as _ssl

        if ssl_mode == "require":
            kwargs["ssl"] = "require"
        else:
            ctx = _ssl.create_default_context()
            ctx.check_hostname = ssl_mode == "verify-full"
            kwargs["ssl"] = ctx
    try:
        return await asyncpg.connect(url, **kwargs)
    except Exception as exc:
        raise SystemExit(f"Connection to {sanitize_dsn(dsn)} failed: {redact(exc, dsn)}") from None


async def check_identity(conn: Any, runtime_role: str, tables: list[str]) -> Identity:
    r = await conn.fetchrow(
        "SELECT session_user::text AS su, current_user::text AS cu, rolsuper, rolbypassrls, "
        "(SELECT count(*) FROM pg_roles WHERE rolname=$1) > 0 AS rt_exists "
        "FROM pg_roles WHERE rolname = current_user",
        runtime_role,
    )
    member = False
    if r["rt_exists"]:
        # Explicit (transitive) membership only; pg_has_role() is always true for superusers.
        member = bool(
            await conn.fetchval(
                "WITH RECURSIVE m AS ("
                " SELECT roleid FROM pg_auth_members WHERE member IN"
                " (SELECT oid FROM pg_roles WHERE rolname IN (session_user, current_user))"
                " UNION SELECT a.roleid FROM pg_auth_members a JOIN m ON a.member = m.roleid)"
                " SELECT EXISTS (SELECT 1 FROM m JOIN pg_roles r ON r.oid = m.roleid"
                " WHERE r.rolname = $1)",
                runtime_role,
            )
        )
    if r["cu"] == runtime_role or r["su"] == runtime_role or member:
        raise SystemExit(
            f"Refusing to run as the application runtime identity ({r['su']}/{r['cu']}, member of "
            f"{runtime_role}). Use the migration/owner identity (MIGRATION_DATABASE_URL)."
        )
    if r["rolsuper"] or r["rolbypassrls"]:
        mode = "bypass"
    else:
        not_owned = await conn.fetch(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname='public' AND c.relname = ANY($1::text[]) "
            "AND c.relowner <> (SELECT oid FROM pg_roles WHERE rolname=current_user)",
            tables,
        )
        if not_owned:
            raise SystemExit(
                "Identity is neither SUPERUSER/BYPASSRLS nor owner of: "
                + ", ".join(x["relname"] for x in not_owned)
            )
        mode = "owner"
    return Identity(r["su"], r["cu"], bool(r["rolsuper"]), bool(r["rolbypassrls"]), member, mode)


async def suspend_forced_rls(conn: Any, tables: list[str]) -> list[str]:
    """Owner mode only, inside the transaction: NO FORCE RLS so the owner sees every row."""
    forced = [
        r["relname"]
        for r in await conn.fetch(
            "SELECT relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname='public' AND relname = ANY($1::text[]) AND relforcerowsecurity",
            tables,
        )
    ]
    for t in forced:
        await conn.execute(f"ALTER TABLE {_q(t)} NO FORCE ROW LEVEL SECURITY")
    return forced


async def restore_forced_rls(conn: Any, forced: list[str]) -> None:
    for t in forced:
        await conn.execute(f"ALTER TABLE {_q(t)} FORCE ROW LEVEL SECURITY")
    if forced:
        still = await conn.fetchval(
            "SELECT count(*) FROM pg_class WHERE relname = ANY($1::text[]) AND NOT relforcerowsecurity",
            forced,
        )
        if still:
            raise RuntimeError("Forced RLS could not be restored; aborting transaction.")


def _dsn_from(args: argparse.Namespace) -> str:
    dsn = args.dsn or os.environ.get("MIGRATION_DATABASE_URL")
    if not dsn:
        raise SystemExit("Provide --dsn or MIGRATION_DATABASE_URL (DATABASE_URL is never used).")
    return dsn


def _parse_resolutions(values: list[str] | None) -> dict[str, str]:
    out = {}
    for v in values or []:
        ws, _, tenant = v.partition("=")
        if not ws or not tenant or not _TENANT_RE.match(tenant):
            raise SystemExit(f"Invalid --resolve {v!r}; expected WORKSPACE_ID=TENANT")
        out[ws.strip()] = tenant.strip()
    return out


async def _read_session(args: argparse.Namespace, runtime_role: str):
    dsn = _dsn_from(args)
    conn = await connect(dsn)
    tables = list(IN_SCOPE) + list(VISIBILITY_TABLES)
    present = set(await tenant_tables(conn)) | set(VISIBILITY_TABLES)
    ident = await check_identity(conn, runtime_role, [t for t in tables if t in present])
    return dsn, conn, ident, [t for t in tables if t in present]


async def cmd_plan_or_analyze(args: argparse.Namespace, write: bool) -> dict[str, Any]:
    dsn, conn, ident, tables = await _read_session(args, args.runtime_role)
    try:
        if ident.mode == "bypass":
            tx = conn.transaction(readonly=True, isolation="repeatable_read")
        else:  # owner: DDL to suspend forced RLS, always rolled back
            tx = conn.transaction(isolation="repeatable_read")
        await tx.start()
        try:
            if ident.mode == "owner":
                await suspend_forced_rls(conn, tables)
            own = await load_ownership(conn, _parse_resolutions(args.resolve))
            body, keys = await build_plan(conn, own)
        finally:
            await tx.rollback()
    finally:
        await conn.close()
    body["identity"] = {"session_user": ident.session_user, "mode": ident.mode}
    body["target"] = sanitize_dsn(dsn)
    if args.resolution_note:
        body["resolution_note"] = args.resolution_note
    if not write:
        return body
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    keys_bytes = canonical_json(keys)
    keys_path = out.with_suffix(".keys.json.gz")
    with gzip.GzipFile(keys_path, "wb", mtime=0) as fh:
        fh.write(keys_bytes)
    body["keys_file"] = keys_path.name
    body["keys_sha256"] = sha256_bytes(keys_bytes)
    plan_bytes = canonical_json(body)
    out.write_bytes(plan_bytes)
    body["_plan_sha256"] = sha256_bytes(plan_bytes)
    return body


def load_plan(path: str, confirm: str | None, *, require_confirm: bool) -> tuple[dict, dict, str]:
    p = Path(path)
    raw = p.read_bytes()
    sha = sha256_bytes(raw)
    if require_confirm and confirm != sha:
        raise SystemExit(f"--confirm does not match the plan SHA-256 ({sha}). Refusing.")
    body = json.loads(raw)
    if body.get("format") != PLAN_FORMAT:
        raise SystemExit("Unsupported plan format.")
    kp = p.with_name(body["keys_file"])
    with gzip.open(kp, "rb") as fh:
        kbytes = fh.read()
    if sha256_bytes(kbytes) != body["keys_sha256"]:
        raise SystemExit("Keys file does not match the plan (sha256 mismatch). Refusing.")
    keys = json.loads(kbytes)
    for t, per in keys["moves"].items():
        for tenant, ids in per.items():
            mv = next(m for m in body["tables"][t]["moves"] if m["target_tenant"] == tenant)
            if pk_digest(ids) != mv["pk_digest"] or len(ids) != mv["row_count"]:
                raise SystemExit(f"Keys for {t}->{tenant} do not match the plan digest. Refusing.")
    return body, keys, sha


async def move_states(conn: Any, body: dict, keys: dict, tenant_from: str, tenant_to: str) -> list:
    """Per move: pending (all ids at tenant_from), done (all at tenant_to) or inconsistent."""
    states = []
    for t, per in keys["moves"].items():
        id_type = body["tables"][t]["id_type"]
        for tenant, ids in per.items():
            src = tenant_from if tenant_from != "*" else tenant
            dst = tenant_to if tenant_to != "*" else tenant
            r = await conn.fetchrow(
                f"SELECT count(*) FILTER (WHERE tenant_id=$2) AS at_src, "
                f"count(*) FILTER (WHERE tenant_id=$3) AS at_dst, count(*) AS present "
                f"FROM {_q(t)} WHERE id = ANY($1::{id_type}[])",
                ids,
                src,
                dst,
            )
            n = len(ids)
            if r["at_src"] == n:
                st = "pending"
            elif r["at_dst"] == n:
                st = "done"
            else:
                st = "inconsistent"
            states.append(
                {
                    "table": t,
                    "tenant": tenant,
                    "rows": n,
                    "state": st,
                    "at_src": r["at_src"],
                    "at_dst": r["at_dst"],
                    "present": r["present"],
                }
            )
    return states


async def _snapshot(conn: Any, body: dict) -> dict[str, Any]:
    tables = {}
    for t in body["tables"]:
        tables[t] = await table_totals(conn, t, await table_meta(conn, t))
    return {"tables": tables, "financial_report": await financial_report(conn)}


def _totals_equal(a: dict, b: dict) -> list[str]:
    errs = []
    for t, v in a["tables"].items():
        w = b["tables"][t]
        if (v["row_count"], v["sums"]) != (w["row_count"], w["sums"]):
            errs.append(f"{t}: table totals changed {v['row_count']}->{w['row_count']}")
    return errs


async def cmd_execute(args: argparse.Namespace, action: str) -> dict[str, Any]:
    """action: apply | dry-run | rollback."""
    require_confirm = action in ("apply", "rollback")
    body, keys, sha = load_plan(args.plan, args.confirm, require_confirm=require_confirm)
    dsn, conn, ident, tables = await _read_session(args, args.runtime_role)
    started = datetime.now(UTC).isoformat()
    report: dict[str, Any] = {
        "action": action,
        "tool_version": TOOL_VERSION,
        "plan_sha256": sha,
        "target": sanitize_dsn(dsn),
        "identity": {
            "session_user": ident.session_user,
            "current_user": ident.current_user,
            "mode": ident.mode,
        },
        "started_at": started,
    }
    forward = action in ("apply", "dry-run")
    try:
        tx = conn.transaction(isolation="serializable")
        await tx.start()
        committed = False
        try:
            await conn.execute("SET LOCAL lock_timeout = '15s'")
            await conn.execute("SET LOCAL statement_timeout = '30min'")
            move_tables = sorted(body["tables"])
            for t in move_tables:
                await conn.execute(f"LOCK TABLE {_q(t)} IN SHARE ROW EXCLUSIVE MODE")
            await conn.execute("LOCK TABLE cloud_connections IN SHARE MODE")
            forced: list[str] = []
            if ident.mode == "owner":
                forced = await suspend_forced_rls(conn, tables)
            report["pre"] = await _snapshot(conn, body)
            # "pending" = still to do for this action; "done" = already in the end state
            raw = (
                await move_states(conn, body, keys, LEGACY_TENANT, "*")
                if forward
                else await _rollback_states(conn, body, keys)
            )
            report["move_states"] = raw
            kinds = {s["state"] for s in raw}
            if not raw or kinds == {"done"}:
                report["result"] = (
                    "NO-OP (already " + ("applied" if forward else "rolled back") + ")"
                )
                await tx.rollback()
                return _finish(report, args, action)
            if kinds != {"pending"}:
                raise SystemExit(
                    "Database state does not match the plan (mixed/inconsistent moves): "
                    + json.dumps([s for s in raw if s["state"] != "pending"])[:2000]
                )
            if forward:
                own = await load_ownership(conn, body["resolutions"])
                live, _ = await build_plan(conn, own)
                if plan_fingerprint(live) != plan_fingerprint(body):
                    raise SystemExit(
                        "Database state no longer matches the plan (ownership, rows or sums "
                        "changed since planning). Re-run analyze/plan."
                    )
            updated = []
            for t, per in keys["moves"].items():
                id_type = body["tables"][t]["id_type"]
                for tenant, ids in per.items():
                    frm, to = (LEGACY_TENANT, tenant) if forward else (tenant, LEGACY_TENANT)
                    status = await conn.execute(
                        f"UPDATE {_q(t)} SET tenant_id = $1 WHERE id = ANY($2::{id_type}[]) "
                        f"AND tenant_id = $3",
                        to,
                        ids,
                        frm,
                    )
                    n = int(status.split()[-1])
                    if n != len(ids):
                        raise RuntimeError(f"{t}->{to}: updated {n} rows, expected {len(ids)}")
                    meta = await table_meta(conn, t)
                    got = await stats_for_ids(conn, t, meta, ids, to)
                    mv = next(m for m in body["tables"][t]["moves"] if m["target_tenant"] == tenant)
                    if got["sums"] != mv["sums"]:
                        raise RuntimeError(f"{t}->{to}: post-move sums differ from plan")
                    updated.append({"table": t, "from": frm, "to": to, "rows": n})
            report["updated"] = updated
            report["post"] = await _snapshot(conn, body)
            errs = _totals_equal(report["pre"], report["post"])
            if errs:
                raise RuntimeError("Reconciliation failed: " + "; ".join(errs))
            if ident.mode == "owner":
                await restore_forced_rls(conn, forced)
            if action == "dry-run":
                await tx.rollback()
                report["result"] = "DRY-RUN OK (rolled back)"
            else:
                await tx.commit()
                committed = True
                report["result"] = "APPLIED" if forward else "ROLLED BACK"
        except BaseException:
            if not committed:
                try:
                    await tx.rollback()
                except Exception:
                    pass
            raise
    finally:
        await conn.close()
    return _finish(report, args, action)


async def _rollback_states(conn: Any, body: dict, keys: dict) -> list:
    out = []
    for t, per in keys["moves"].items():
        id_type = body["tables"][t]["id_type"]
        for tenant, ids in per.items():
            r = await conn.fetchrow(
                f"SELECT count(*) FILTER (WHERE tenant_id=$2) AS at_target, "
                f"count(*) FILTER (WHERE tenant_id=$3) AS at_prev FROM {_q(t)} "
                f"WHERE id = ANY($1::{id_type}[])",
                ids,
                tenant,
                keys["previous_tenant"],
            )
            n = len(ids)
            st = (
                "pending"
                if r["at_target"] == n
                else "done"
                if r["at_prev"] == n
                else "inconsistent"
            )
            out.append(
                {
                    "table": t,
                    "tenant": tenant,
                    "rows": n,
                    "state": st,
                    "at_target": r["at_target"],
                    "at_previous": r["at_prev"],
                }
            )
    return out


def _finish(report: dict, args: argparse.Namespace, action: str) -> dict:
    report["finished_at"] = datetime.now(UTC).isoformat()
    audit_dir = Path(args.audit_dir) if getattr(args, "audit_dir", None) else Path(args.plan).parent
    audit_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    path = audit_dir / f"audit_{action}_{stamp}_{report['plan_sha256'][:12]}.json"
    path.write_bytes(canonical_json(report))
    report["_audit_file"] = str(path)
    return report


async def cmd_verify(args: argparse.Namespace) -> dict[str, Any]:
    body, keys, sha = load_plan(args.plan, None, require_confirm=False)
    dsn, conn, ident, tables = await _read_session(args, args.runtime_role)
    try:
        tx = conn.transaction(readonly=ident.mode == "bypass", isolation="repeatable_read")
        await tx.start()
        try:
            if ident.mode == "owner":
                await suspend_forced_rls(conn, tables)
            states = await move_states(conn, body, keys, LEGACY_TENANT, "*")
            snap = await _snapshot(conn, body)
            sums_ok = []
            for s in states:
                mv = next(
                    m
                    for m in body["tables"][s["table"]]["moves"]
                    if m["target_tenant"] == s["tenant"]
                )
                meta = await table_meta(conn, s["table"])
                at = s["tenant"] if s["state"] == "done" else LEGACY_TENANT
                got = await stats_for_ids(
                    conn, s["table"], meta, keys["moves"][s["table"]][s["tenant"]], at
                )
                sums_ok.append(got["sums"] == mv["sums"] and got["row_count"] == mv["row_count"])
        finally:
            await tx.rollback()
    finally:
        await conn.close()
    plan_totals = {"tables": {t: v["totals"] for t, v in body["tables"].items()}}
    errs = _totals_equal(plan_totals, snap)
    kinds = {s["state"] for s in states}
    state = (
        "applied" if kinds <= {"done"} else "pending" if kinds == {"pending"} else "inconsistent"
    )
    ok = not errs and all(sums_ok) and state != "inconsistent"
    if args.expect and state != args.expect:
        ok = False
    return {
        "action": "verify",
        "plan_sha256": sha,
        "target": sanitize_dsn(dsn),
        "state": state,
        "expected_state": args.expect,
        "table_totals_match_plan": not errs,
        "table_total_differences": errs,
        "moved_rows_sums_match_plan": all(sums_ok),
        "move_states": states,
        "per_tenant": {t: v["per_tenant"] for t, v in snap["tables"].items()},
        "financial_report": snap["financial_report"],
        "result": "PASS" if ok else "FAIL",
    }


def _summary(body: dict) -> dict[str, Any]:
    tables = {}
    for t, v in body.get("tables", {}).items():
        if v["default_rows"] or v["moves"]:
            tables[t] = {
                "default_rows": v["default_rows"],
                "moves": {m["target_tenant"]: m["row_count"] for m in v["moves"]},
                "retained": {
                    f"{r['status']}:{r.get('workspace_id') or r.get('cloud')}": r["row_count"]
                    for r in v["retained"]
                },
            }
    return {
        "workspaces": {
            k: {"status": v["status"], "tenant": v["tenant"]}
            for k, v in body.get("ownership", {}).get("workspaces", {}).items()
        },
        "tables": tables,
        "excluded_with_default_rows": {
            k: v["default_rows"]
            for k, v in body.get("excluded_tables", {}).items()
            if v["default_rows"]
        },
        "ambiguities": len(body.get("ambiguities", [])),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--dsn", help="Admin/migration DSN (default: MIGRATION_DATABASE_URL)")
        p.add_argument(
            "--runtime-role", default=os.environ.get("DB_RUNTIME_ROLE", DEFAULT_RUNTIME_ROLE)
        )
        p.add_argument("--report", help="Write the full JSON report to this file")

    for name in ("analyze", "plan"):
        p = sub.add_parser(name)
        common(p)
        p.add_argument(
            "--resolve",
            action="append",
            metavar="WORKSPACE_ID=TENANT",
            help="Owner decision for an ambiguous workspace (tenant must be a claimant)",
        )
        p.add_argument("--resolution-note", help="Justification recorded in the plan")
        if name == "plan":
            p.add_argument("--out", required=True, help="Plan JSON path")
    for name in ("dry-run", "apply", "rollback"):
        p = sub.add_parser(name)
        common(p)
        p.add_argument("--plan", required=True)
        p.add_argument("--confirm", required=name != "dry-run", help="Plan SHA-256")
        p.add_argument("--audit-dir")
    p = sub.add_parser("verify")
    common(p)
    p.add_argument("--plan", required=True)
    p.add_argument("--expect", choices=("applied", "pending"))
    args = ap.parse_args(argv)

    if args.cmd == "analyze":
        res = asyncio.run(cmd_plan_or_analyze(args, write=False))
        out = {
            "summary": _summary(res),
            "ownership": res["ownership"],
            "ambiguities": res["ambiguities"],
            "financial_report": res["financial_report"],
        }
    elif args.cmd == "plan":
        res = asyncio.run(cmd_plan_or_analyze(args, write=True))
        out = {"plan": args.out, "plan_sha256": res["_plan_sha256"], "summary": _summary(res)}
    elif args.cmd == "verify":
        out = asyncio.run(cmd_verify(args))
    else:
        out = asyncio.run(cmd_execute(args, args.cmd))
    text = json.dumps(out, indent=2, default=str)
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(text + "\n", encoding="utf-8")
        brief_keys = ("action", "result", "plan", "plan_sha256", "state", "summary", "_audit_file")
        print(json.dumps({k: out[k] for k in brief_keys if k in out}, indent=2, default=str))
    else:
        print(text)
    if out.get("result") == "FAIL":
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as exc:  # never leak credentials in tracebacks
        dsn = os.environ.get("MIGRATION_DATABASE_URL")
        print(f"ERROR: {type(exc).__name__}: {redact(exc, dsn)}", file=sys.stderr)
        sys.exit(1)
