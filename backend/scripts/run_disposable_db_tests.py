"""Run the disposable-PostgreSQL test suites against freshly created, uniquely named databases.

Usage (from backend/):
    .venv/Scripts/python.exe scripts/run_disposable_db_tests.py [--admin-url URL]

The admin URL (default: local superuser) is used ONLY to CREATE and DROP the temporary databases
``finops_disposable_<hex>_test``; each suite gets its own empty database, every database is
dropped afterwards (also on failure), and the application/developer database is never touched.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import secrets
import subprocess
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

BACKEND = Path(__file__).resolve().parents[1]

SUITES: list[tuple[str, list[str], dict[str, str]]] = [
    # (label, pytest targets, extra env with {url} placeholder)
    (
        "p0_postgres_integration",
        ["tests/test_p0_postgres_integration.py"],
        {"TEST_POSTGRES_URL": "{url}", "TEST_POSTGRES_MIGRATE": "1"},
    ),
    (
        "postgres_integration",
        ["tests/test_postgres_integration.py"],
        {"TEST_DATABASE_URL": "{url}"},
    ),
    (
        "secret_vault_and_store",
        ["tests/test_secret_vault_and_store.py"],
        {"TEST_DATABASE_URL": "{url}"},
    ),
]


async def _admin(admin_url: str, sql: str) -> None:
    eng = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        async with eng.connect() as conn:
            await conn.execute(text(sql))
    finally:
        await eng.dispose()


def _safe(url: str) -> str:
    return make_url(url).render_as_string(hide_password=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--admin-url",
        default=os.environ.get(
            "DISPOSABLE_DB_ADMIN_URL",
            "postgresql+asyncpg://postgres:postgres@localhost:5432/postgres",
        ),
    )
    args = ap.parse_args()
    admin_url = args.admin_url
    worst = 0
    for label, targets, extra in SUITES:
        db = f"finops_disposable_{secrets.token_hex(4)}_test"
        url = make_url(admin_url).set(database=db).render_as_string(hide_password=False)
        asyncio.run(_admin(admin_url, f'CREATE DATABASE "{db}"'))
        try:
            env = {**os.environ, **{k: v.format(url=url) for k, v in extra.items()}}
            print(f"== {label}: {_safe(url)}", flush=True)
            rc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    *targets,
                    "-q",
                    "-p",
                    "no:cacheprovider",
                    "-o",
                    "timeout=300",
                    "-rs",
                ],
                cwd=BACKEND,
                env=env,
            ).returncode
            worst = max(worst, rc)
        finally:
            asyncio.run(_admin(admin_url, f'DROP DATABASE IF EXISTS "{db}" WITH (FORCE)'))
    return worst


if __name__ == "__main__":
    raise SystemExit(main())
