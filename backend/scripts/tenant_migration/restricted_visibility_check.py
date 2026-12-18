#!/usr/bin/env python3
"""Post-migration tenant visibility check through the real application session layer (05.8-H.2).

Connects as a restricted LOGIN that is a member of ``finops_app_runtime`` (``DB_ENFORCE_RUNTIME_ROLE``
on) via ``cloud_recommender.db.session`` and proves, for every in-scope table of the migration, that:

- each tenant sees exactly its own rows (counts and full-precision numeric sums equal the
  administrator's per-tenant totals),
- ``default`` and an unrelated tenant see none of the migrated rows,
- a session with no tenant context sees nothing on fail-closed tables,
- the migration tool refuses to run as the restricted login.

Either pass ``--login-dsn`` for an existing restricted login, or ``--create-temp-login`` to create a
temporary LOGIN role (member of the runtime role) that is dropped at the end. Never prints passwords.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "src"))
sys.path.insert(0, str(HERE))

import migrate_default_tenant as mdt  # noqa: E402

UNRELATED_TENANT = "h2-unrelated-tenant"


def _with_user(dsn: str, user: str, password: str) -> str:
    from sqlalchemy.engine import make_url

    url = make_url(dsn.replace("postgresql://", "postgresql+asyncpg://", 1))
    return url.set(username=user, password=password).render_as_string(hide_password=False)


def _reset_app_db_layer() -> None:
    from cloud_recommender.core.config import get_settings
    from cloud_recommender.db import session as db_session

    get_settings.cache_clear()
    db_session._engine = None
    db_session._session_factory = None


async def _admin_expected(admin_dsn: str, tables: list[str]) -> dict[str, Any]:
    conn = await mdt.connect(admin_dsn)
    try:
        out = {}
        for t in tables:
            meta = await mdt.table_meta(conn, t)
            out[t] = {
                "meta": meta,
                "per_tenant": (await mdt.table_totals(conn, t, meta))["per_tenant"],
            }
        return out
    finally:
        await conn.close()


async def _app_visible(session: Any, table: str, meta: dict) -> dict[str, Any]:
    from sqlalchemy import text

    sums = mdt._sum_exprs(meta)
    sel = ", ".join(["count(*)"] + [e for _, e in sums])
    rows = (
        await session.execute(
            text(f"SELECT tenant_id, {sel} FROM {mdt._q(table)} GROUP BY tenant_id")
        )
    ).all()
    return {
        r[0]: {"row_count": int(r[1]), "sums": {c: r[i + 2] for i, (c, _) in enumerate(sums)}}
        for r in rows
    }


async def run(args: argparse.Namespace) -> dict[str, Any]:
    admin_dsn = args.admin_dsn or os.environ.get("MIGRATION_DATABASE_URL")
    if not admin_dsn:
        raise SystemExit("Provide --admin-dsn or MIGRATION_DATABASE_URL")
    body = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    tables = sorted(body["tables"])
    migrated_tenants = sorted(
        {m["target_tenant"] for v in body["tables"].values() for m in v["moves"]}
    )
    created_role = None
    admin = await mdt.connect(admin_dsn)
    try:
        if args.create_temp_login:
            created_role = f"h2_visibility_login_{secrets.token_hex(4)}"
            pw = secrets.token_urlsafe(18)
            db = await admin.fetchval("SELECT current_database()")
            await admin.execute(
                f"CREATE ROLE {created_role} LOGIN PASSWORD '{pw}' NOSUPERUSER NOBYPASSRLS "
                f"NOCREATEROLE NOCREATEDB INHERIT IN ROLE {args.runtime_role}"
            )
            await admin.execute(f'GRANT CONNECT ON DATABASE "{db}" TO {created_role}')
            login_dsn = _with_user(admin_dsn, created_role, pw)
        else:
            login_dsn = args.login_dsn
            if not login_dsn:
                raise SystemExit("Provide --login-dsn or --create-temp-login")
    finally:
        await admin.close()

    results: dict[str, Any] = {
        "target": mdt.sanitize_dsn(admin_dsn),
        "restricted_login": mdt.sanitize_dsn(login_dsn),
        "temporary_login_created": bool(created_role),
        "checks": [],
    }
    saved = {k: os.environ.get(k) for k in ("DATABASE_URL", "DB_ENFORCE_RUNTIME_ROLE", "APP_ENV")}
    try:
        expected = await _admin_expected(admin_dsn, tables)
        all_tenants = sorted({t for v in expected.values() for t in v["per_tenant"]})
        probe_tenants = sorted(set(all_tenants) | {mdt.LEGACY_TENANT, UNRELATED_TENANT})

        # The migration tool must refuse the restricted identity.
        login_conn = await mdt.connect(login_dsn)
        try:
            await mdt.check_identity(login_conn, args.runtime_role, tables)
            results["migration_tool_refuses_runtime_login"] = False
        except SystemExit as exc:
            results["migration_tool_refuses_runtime_login"] = "Refusing" in str(exc)
        finally:
            await login_conn.close()

        os.environ["DATABASE_URL"] = login_dsn
        os.environ["DB_ENFORCE_RUNTIME_ROLE"] = "true"
        os.environ.setdefault("APP_ENV", "testing")
        _reset_app_db_layer()
        from cloud_recommender.db.session import (
            get_session_factory,
            set_tenant_context,
            validate_runtime_db_identity,
        )

        sf = get_session_factory()
        async with sf() as s:
            info = await validate_runtime_db_identity(s, enforce=True)
        results["identity"] = {
            "validated": bool(info.get("validated")),
            "current_user": info.get("current_user"),
        }
        ok_all = (
            results["identity"]["validated"] and results["migration_tool_refuses_runtime_login"]
        )
        for tenant in [*probe_tenants, None]:
            async with sf() as s:
                if tenant is not None:
                    await set_tenant_context(s, tenant)
                for t in tables:
                    seen = await _app_visible(s, t, expected[t]["meta"])
                    want = (
                        {tenant: expected[t]["per_tenant"][tenant]}
                        if tenant is not None and tenant in expected[t]["per_tenant"]
                        else {}
                    )
                    if tenant is None:
                        # Legacy policies on some tables treat an empty context as 'default'.
                        want_alt = (
                            {mdt.LEGACY_TENANT: expected[t]["per_tenant"][mdt.LEGACY_TENANT]}
                            if mdt.LEGACY_TENANT in expected[t]["per_tenant"]
                            else {}
                        )
                        ok = seen in ({}, want_alt)
                    else:
                        ok = seen == want
                    leaked_migrated = [k for k in seen if k in migrated_tenants and k != tenant]
                    ok = ok and not leaked_migrated
                    ok_all = ok_all and ok
                    results["checks"].append(
                        {
                            "tenant_context": tenant,
                            "table": t,
                            "visible": {k: v["row_count"] for k, v in seen.items()},
                            "visible_sums": {
                                k: v["sums"] for k, v in seen.items() if v["row_count"]
                            },
                            "expected_rows": {k: v["row_count"] for k, v in want.items()},
                            "ok": ok,
                        }
                    )
        results["result"] = "PASS" if ok_all else "FAIL"
    finally:
        _reset_app_db_layer()
        try:
            from cloud_recommender.db.session import close_db_engine

            await close_db_engine()
        except Exception:
            pass
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if created_role:
            admin = await mdt.connect(admin_dsn)
            try:
                db = await admin.fetchval("SELECT current_database()")
                await admin.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename = $1",
                    created_role,
                )
                await admin.execute(f'REVOKE CONNECT ON DATABASE "{db}" FROM {created_role}')
                await admin.execute(f"DROP ROLE IF EXISTS {created_role}")
                results["temporary_login_dropped"] = not await admin.fetchval(
                    "SELECT count(*) FROM pg_roles WHERE rolname=$1", created_role
                )
            finally:
                await admin.close()
    return results


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--admin-dsn")
    ap.add_argument("--login-dsn")
    ap.add_argument("--create-temp-login", action="store_true")
    ap.add_argument(
        "--runtime-role", default=os.environ.get("DB_RUNTIME_ROLE", mdt.DEFAULT_RUNTIME_ROLE)
    )
    ap.add_argument("--report")
    args = ap.parse_args()
    res = asyncio.run(run(args))
    text = json.dumps(res, indent=2, default=str)
    if args.report:
        Path(args.report).write_text(text + "\n", encoding="utf-8")
        summary = {k: v for k, v in res.items() if k != "checks"}
        summary["checks_total"] = len(res["checks"])
        summary["checks_failed"] = [c for c in res["checks"] if not c["ok"]]
        print(json.dumps(summary, indent=2, default=str))
    else:
        print(text)
    return 0 if res.get("result") == "PASS" else 2


if __name__ == "__main__":
    sys.exit(main())
