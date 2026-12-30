"""Phase 05.8-H.2: RLS on the last six tables + narrow SECURITY DEFINER paths (isolated database).

Pattern of test_phase_05_8h1_runtime_rls.py: a throw-away database, a restricted LOGIN member of
the NOLOGIN ``finops_app_runtime`` role, migration to head as the administrator, two synthetic
tenants seeded as the administrator, then the real ``db.session`` layer and real calling code
(app_user_auth, microsoft SSO callback, notification outbox worker) run as the restricted login.
The last test moves table/function ownership to an unprivileged NOBYPASSRLS owner (as in
production) and proves the definer paths, including 0032's scheduler directory, still work.
Everything created here is dropped at teardown.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import subprocess
import sys
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from test_phase_05_8h1_runtime_rls import (  # type: ignore[import-not-found]
    ADMIN_URL,
    BACKEND_DIR,
    RUNTIME_ROLE,
    _admin_exec,
    _reset_app_db_layer,
    _url,
)

pytestmark = pytest.mark.asyncio(loop_scope="module")

T_A, T_B = "h2-org-a", "h2-org-b"
SIX = (
    "app_user_sessions",
    "microsoft_oauth_states",
    "notification_events",
    "notification_device_subscriptions",
    "notification_preferences",
    "access_requests",
)
DEFINER_FUNCTIONS = (
    "finops_app_session_lookup(text)",
    "finops_consume_oauth_state(text)",
    "finops_claim_notification_outbox(integer)",
    "finops_revoke_push_endpoint_elsewhere(text,text)",
    "finops_schedulable_tenants()",
)
SHARED_ENDPOINT_HASH = hashlib.sha256(b"https://push.example/shared").hexdigest()


def _h(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


@pytest.fixture(scope="module")
async def iso() -> AsyncIterator[dict[str, Any]]:
    suffix = secrets.token_hex(4)
    db_name = f"finops_h2_rls_{suffix}"
    api_login, owner_role = f"h2_api_login_{suffix}", f"h2_owner_{suffix}"
    api_pw = secrets.token_urlsafe(18)
    try:
        await _admin_exec("SELECT 1")
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"Local PostgreSQL administrator not reachable for isolated RLS DB: {exc!r}")
    saved_env = {k: os.environ.get(k) for k in ("DATABASE_URL", "DB_ENFORCE_RUNTIME_ROLE")}
    await _admin_exec(f'CREATE DATABASE "{db_name}"')
    try:
        await _admin_exec(
            f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='{RUNTIME_ROLE}') "
            f"THEN CREATE ROLE {RUNTIME_ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS; END IF; END $$;"
        )
        await _admin_exec(
            f"CREATE ROLE {api_login} LOGIN PASSWORD '{api_pw}' NOSUPERUSER NOBYPASSRLS "
            f"NOCREATEROLE NOCREATEDB INHERIT IN ROLE {RUNTIME_ROLE}"
        )
        await _admin_exec(f'GRANT CONNECT ON DATABASE "{db_name}" TO {api_login}')
        await _admin_exec(f"CREATE ROLE {owner_role} NOLOGIN NOSUPERUSER NOBYPASSRLS")
        admin_db_url = _url(ADMIN_URL, db=db_name)
        env = {
            **os.environ,
            "APP_ENV": "testing",
            "DATABASE_URL": admin_db_url,
            "MIGRATION_DATABASE_URL": admin_db_url,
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
        seeded = await _seed(admin_db_url)
        yield {
            "db": db_name,
            "admin_url": admin_db_url,
            "api_url": _url(ADMIN_URL, user=api_login, password=api_pw, db=db_name),
            "owner_role": owner_role,
            **seeded,
        }
    finally:
        _reset_app_db_layer()
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        await _admin_exec(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
        await _admin_exec(f"DROP ROLE IF EXISTS {api_login}")
        await _admin_exec(f"DROP ROLE IF EXISTS {owner_role}")


async def _seed(admin_db_url: str) -> dict[str, Any]:
    from cloud_recommender.core.app_user_auth import hash_password
    from cloud_recommender.db.models import (
        AccessRequestModel,
        AppUserModel,
        AppUserSessionModel,
        MicrosoftOAuthStateModel,
        NotificationDeviceSubscriptionModel,
        NotificationEventModel,
        NotificationPreferenceModel,
    )

    now = datetime.now(UTC)
    out: dict[str, Any] = {"tokens": {}, "states": {}}
    eng = create_async_engine(admin_db_url)
    try:
        async with AsyncSession(eng) as s:
            for t in (T_A, T_B):
                user = AppUserModel(
                    username=f"user-{t}",
                    email=f"user@{t}.example",
                    display_name=t,
                    organization=t,
                    password_hash=hash_password("Correct-Horse-9!"),
                    roles=[],
                    is_active=True,
                )
                s.add(user)
                await s.flush()
                owner = f"{t}:user-{t}"
                raw = f"raw-session-token-{t}"
                out["tokens"][t] = raw
                s.add(
                    AppUserSessionModel(
                        session_token_hash=_h(raw),
                        csrf_token="c" * 64,
                        user_id=user.id,
                        username=user.username,
                        owner_key=owner,
                        expires_at=now + timedelta(hours=1),
                    )
                )
                s.add(
                    AppUserSessionModel(
                        session_token_hash=_h(raw + "-revoked"),
                        csrf_token="c" * 64,
                        user_id=user.id,
                        username=user.username,
                        owner_key=owner,
                        expires_at=now + timedelta(hours=1),
                        revoked_at=now,
                    )
                )
                for kind, exp in (
                    ("ok", now + timedelta(minutes=10)),
                    ("expired", now - timedelta(minutes=1)),
                ):
                    state = f"state-{kind}-{t}-{secrets.token_hex(8)}"
                    out["states"][(t, kind)] = state
                    s.add(
                        MicrosoftOAuthStateModel(
                            state=state,
                            nonce="n",
                            code_verifier="v" * 43,
                            owner_key=owner,
                            finops_user_id="u",
                            finops_tenant_id=t,
                            return_to="/settings",
                            pending_request_context_json={"k": t},
                            expires_at=exp,
                        )
                    )
                s.add(
                    NotificationEventModel(
                        tenant_id=t,
                        user_id="u",
                        owner_key=owner,
                        category="test",
                        title="t",
                        body="b",
                        dedup_key=f"d-{t}",
                        outbox_status="pending",
                        deliver_after=now - timedelta(seconds=5),
                    )
                )
                s.add(
                    NotificationDeviceSubscriptionModel(
                        tenant_id=t,
                        user_id="u",
                        owner_key=owner,
                        endpoint="https://push.example/x",
                        endpoint_hash=SHARED_ENDPOINT_HASH,
                        encrypted_keys="x",
                        enabled=True,
                    )
                )
                s.add(NotificationPreferenceModel(tenant_id=t, user_id="u", owner_key=owner))
                s.add(
                    AccessRequestModel(
                        request_code=f"AR-{t}",
                        tenant_id=t,
                        owner_key=owner,
                        connection_id="c",
                        provider="azure",
                        workload_id="w",
                        workload_name="w",
                        requester_user_id="u",
                        requester_name="n",
                        requester_email="r@example.com",
                        identity_requiring_access="i",
                        resource_scope="s",
                        business_justification="j",
                        status="PENDING",
                    )
                )
            await s.commit()
    finally:
        await eng.dispose()
    return out


def _use_app_engine(url: str) -> None:
    os.environ["DATABASE_URL"] = url
    os.environ["DB_ENFORCE_RUNTIME_ROLE"] = "true"
    _reset_app_db_layer()


async def _counts(session: Any) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for table in SIX:
        rows = (
            await session.execute(
                text(f"SELECT split_part(owner_key, ':', 1), count(*) FROM {table} GROUP BY 1")
            )
        ).all()
        out[table] = {str(r[0]): int(r[1]) for r in rows}
    return out


async def test_six_tables_are_tenant_isolated_and_fail_closed(iso: dict[str, Any]) -> None:
    from sqlalchemy.exc import DBAPIError

    from cloud_recommender.db.session import get_session_factory, set_tenant_context

    _use_app_engine(iso["api_url"])
    sf = get_session_factory()
    async with sf() as s:
        assert all(not c for c in (await _counts(s)).values())  # no tenant context: nothing
    for t in (T_A, T_B):
        async with sf() as s:
            await set_tenant_context(s, t)
            seen = await _counts(s)
        for table, counts in seen.items():
            assert set(counts) == {t}, (t, table, counts)
    async with sf() as s:
        await set_tenant_context(s, T_A)
        upd = await s.execute(
            text(
                "UPDATE access_requests SET status='APPROVED' "
                "WHERE split_part(owner_key, ':', 1)=:b"
            ),
            {"b": T_B},
        )
        assert upd.rowcount == 0  # type: ignore[attr-defined]
        with pytest.raises(DBAPIError, match="row-level security"):
            await s.execute(
                text(
                    "INSERT INTO notification_preferences (id, tenant_id, user_id, owner_key, "
                    "desktop_enabled, mobile_enabled, enabled_categories_json, minimum_severity, "
                    "timezone) VALUES (gen_random_uuid(), :b, 'x', :o, true, true, '[]', 'info', "
                    "'UTC')"
                ),
                {"b": T_B, "o": f"{T_B}:attacker"},
            )
        await s.rollback()


async def test_pre_auth_session_lookup_and_login_go_through_the_definer_path(
    iso: dict[str, Any],
) -> None:
    from cloud_recommender.core.app_user_auth import (
        authenticate_user,
        revoke_session,
        validate_session_cookie,
    )
    from cloud_recommender.core.config import get_settings
    from cloud_recommender.db.session import bind_rls_tenant, get_session_factory

    _use_app_engine(iso["api_url"])
    sf = get_session_factory()
    async with sf() as s:  # no tenant context: the cookie lookup still resolves its own session
        found = await validate_session_cookie(s, iso["tokens"][T_A])
        assert found is not None and found[0].organization == T_A
        assert await validate_session_cookie(s, iso["tokens"][T_A] + "-revoked") is None
        assert await validate_session_cookie(s, "unknown-token") is None
        # The table itself stays closed without tenant context.
        assert (await s.execute(text("SELECT count(*) FROM app_user_sessions"))).scalar() == 0

    async with sf() as s:  # login (pre-auth) creates the session row under the user's org
        result = await authenticate_user(
            s,
            username_or_email=f"user-{T_B}",
            password="Correct-Horse-9!",
            remember_me=False,
            settings=get_settings(),
        )
    assert result is not None
    raw_b = result[0]
    async with sf() as s:
        assert (await validate_session_cookie(s, raw_b)) is not None
    token = bind_rls_tenant(T_B)  # logout runs with the request-bound tenant
    try:
        async with sf() as s:
            assert await revoke_session(s, raw_b) is True
    finally:
        from cloud_recommender.db.session import _rls_tenant

        _rls_tenant.reset(token)
    async with sf() as s:
        assert await validate_session_cookie(s, raw_b) is None


async def test_oauth_state_is_consumed_once_by_the_definer_function(iso: dict[str, Any]) -> None:
    from cloud_recommender.db.session import get_session_factory
    from cloud_recommender.services.auth.microsoft_sso_service import (
        MicrosoftAuthError,
        MicrosoftSsoService,
    )

    _use_app_engine(iso["api_url"])
    sf = get_session_factory()
    svc = MicrosoftSsoService.__new__(MicrosoftSsoService)
    async with sf() as s:
        row = await svc._consume_state_definer(s, iso["states"][(T_A, "ok")])
        assert row.owner_key.startswith(f"{T_A}:") and row.pending_request_context_json == {
            "k": T_A
        }
        # Later writes of the callback run under the state owner's tenant only.
        seen = await _counts(s)
        assert set(seen["microsoft_oauth_states"]) == {T_A}
    for state, expected in (
        (iso["states"][(T_A, "ok")], "STATE_REPLAY"),
        (iso["states"][(T_B, "expired")], "STATE_EXPIRED"),
        ("state-that-does-not-exist-0000", "INVALID_STATE"),
    ):
        async with sf() as s:
            with pytest.raises(MicrosoftAuthError) as exc:
                await svc._consume_state_definer(s, state)
            assert exc.value.code == expected


async def test_outbox_worker_claims_across_tenants_then_works_per_tenant(
    iso: dict[str, Any],
) -> None:
    from cloud_recommender.core.config import get_settings
    from cloud_recommender.db.session import get_session_factory, set_tenant_context
    from cloud_recommender.services.notifications.web_push_service import (
        WebPushNotificationService,
    )

    _use_app_engine(iso["api_url"])
    sf = get_session_factory()
    # Web Push delivery disabled: no outbound network; events end as "skipped_disabled".
    offline = get_settings().model_copy(update={"web_push_enabled": False})
    async with sf() as s:  # the worker has no tenant context of its own
        processed = await WebPushNotificationService(offline).process_due_outbox(s)
        await s.commit()
    assert processed == 2
    for t in (T_A, T_B):
        async with sf() as s:
            await set_tenant_context(s, t)
            status = (
                (await s.execute(text("SELECT outbox_status FROM notification_events")))
                .scalars()
                .all()
            )
        assert status == ["skipped_disabled"], (t, status)
    async with sf() as s:
        again = await WebPushNotificationService(offline).process_due_outbox(s)
    assert again == 0


async def test_push_endpoint_revocation_is_narrow(iso: dict[str, Any]) -> None:
    from cloud_recommender.db.session import get_session_factory, set_tenant_context

    _use_app_engine(iso["api_url"])
    sf = get_session_factory()
    async with sf() as s:  # caller claims another tenant's owner key: refused
        await set_tenant_context(s, T_A)
        n = (
            await s.execute(
                text("SELECT finops_revoke_push_endpoint_elsewhere(:h, :o)"),
                {"h": SHARED_ENDPOINT_HASH, "o": f"{T_B}:user-{T_B}"},
            )
        ).scalar()
        assert n == 0
        n = (
            await s.execute(
                text("SELECT finops_revoke_push_endpoint_elsewhere(:h, :o)"),
                {"h": SHARED_ENDPOINT_HASH, "o": f"{T_A}:user-{T_A}"},
            )
        ).scalar()
        assert n == 1  # tenant B's stale subscription for the same browser endpoint
        await s.commit()
    admin = create_async_engine(iso["admin_url"])
    try:
        async with admin.connect() as c:
            rows: dict[str, bool] = dict(
                (
                    await c.execute(
                        text(
                            "SELECT split_part(owner_key, ':', 1), enabled FROM "
                            "notification_device_subscriptions"
                        )
                    )
                ).all()
            )
    finally:
        await admin.dispose()
    assert rows == {T_A: True, T_B: False}


async def test_definer_functions_are_locked_down_and_work_under_unprivileged_owner(
    iso: dict[str, Any],
) -> None:
    from cloud_recommender.db.session import get_session_factory, list_schedulable_tenant_ids

    admin = create_async_engine(iso["admin_url"], isolation_level="AUTOCOMMIT")
    owner = iso["owner_role"]
    try:
        async with admin.connect() as c:
            for sig in DEFINER_FUNCTIONS:
                info = (
                    await c.execute(
                        text(
                            "SELECT p.prosecdef, p.proconfig, "
                            "has_function_privilege('public', p.oid, 'EXECUTE'), "
                            "has_function_privilege(:rt, p.oid, 'EXECUTE') "
                            "FROM pg_proc p WHERE p.oid = to_regprocedure(:sig)"
                        ),
                        {"sig": f"public.{sig}", "rt": RUNTIME_ROLE},
                    )
                ).first()
                assert info is not None, sig
                prosecdef, proconfig, public_exec, runtime_exec = info
                assert prosecdef and not public_exec and runtime_exec, sig
                assert "search_path=pg_catalog, public, pg_temp" in (proconfig or []), sig
            # Production shape: an unprivileged NOBYPASSRLS schema owner owns tables + functions.
            await c.execute(text(f"GRANT {owner} TO CURRENT_USER"))
            for table in (*SIX, "customer_refresh_settings", "finops_ingestion_jobs"):
                await c.execute(text(f"ALTER TABLE {table} OWNER TO {owner}"))
            for sig in DEFINER_FUNCTIONS:
                await c.execute(text(f"ALTER FUNCTION public.{sig} OWNER TO {owner}"))
            await c.execute(
                text(
                    "INSERT INTO customer_refresh_settings (id, tenant_id) VALUES "
                    "(gen_random_uuid(), :a), (gen_random_uuid(), :b)"
                ),
                {"a": T_A, "b": T_B},
            )
    finally:
        await admin.dispose()

    _use_app_engine(iso["api_url"])
    sf = get_session_factory()
    async with sf() as s:
        assert {T_A, T_B} <= set(await list_schedulable_tenant_ids(s))
        row = (
            await s.execute(
                text("SELECT username FROM finops_app_session_lookup(:h)"),
                {"h": _h(iso["tokens"][T_A])},
            )
        ).first()
        assert row is not None and row[0] == f"user-{T_A}"
        # The runtime role is not the owner: the owner-only policy grants it nothing.
        assert (await s.execute(text("SELECT count(*) FROM app_user_sessions"))).scalar() == 0
        assert (
            await s.execute(text("SELECT count(*) FROM customer_refresh_settings"))
        ).scalar() == 0
        uid = (await s.execute(text("SELECT current_user"))).scalar()
    assert uid == RUNTIME_ROLE
