# ruff: noqa: ARG001, ARG002  (fakes mirror the real service signatures)
"""Phase 05.8-H.1 Decision 1: negative authorization and cross-tenant regression tests.

Covers, against the real application router:
- no token / forged token / foreign-tenant token -> 401;
- wrong scope / unapproved client application -> 403;
- missing FinOpsAdmin role on administrator and credential operations -> 403;
- daemon tokens on session and administrator endpoints -> 403;
- presence heartbeats allowed for every signed-in user (tenant from the token only);
- user provisioning bound to the administrator's own organization;
- Microsoft OAuth callback browser binding (state must match the initiating browser);
- cross-tenant isolation of persistent connections and refresh settings.

Entra bearer tokens are locked to the single configured tenant (a foreign ``tid`` is rejected with
401), so multi-organization callers are application-session users (service-principal sessions and
password/cookie sessions). Cross-tenant tests model those by overriding ``get_current_user`` with
session identities of two organizations that share the same object id, which proves the tenant is
part of every ownership key. No network, no database, no real credentials.
"""

from __future__ import annotations

import hashlib
from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI, HTTPException, Request
from httpx import ASGITransport, AsyncClient
from security_fixtures import (  # type: ignore[import-not-found]
    APPROVED_CLIENT_ID,
    AUDIENCE,
    TENANT_ID,
    build_app,
    make_token,
    new_rsa_key,
)
from test_persistent_connections import FakeCloud, make_app, payload  # type: ignore[import-not-found]

from cloud_recommender.api.connection_deps import get_connection_repository
from cloud_recommender.api.routes import microsoft_auth as ms_routes
from cloud_recommender.core.auth import ROLE_FINOPS_DAEMON, AuthenticatedUser, get_current_user
from cloud_recommender.core.config import Settings
from cloud_recommender.db.repositories.connection_repo import InMemoryConnectionRepository
from cloud_recommender.db.session import get_db_session
from cloud_recommender.schemas.microsoft_auth import MicrosoftLoginInitResponse
from cloud_recommender.schemas.refresh import CustomerRefreshSettingsSchema
from cloud_recommender.services.azure_live.session_store import (
    azure_session_store,
    connect_attempt_limiter,
)

TENANT_A = "aaaaaaaa-0000-0000-0000-00000000000a"
TENANT_B = "bbbbbbbb-0000-0000-0000-00000000000b"
SHARED_OID = "11111111-2222-3333-4444-555555555555"
CID = "11111111-1111-1111-1111-111111111111"

# Representative sensitive operations per area (method, path, json body or None).
ADMIN_OPERATIONS: list[tuple[str, str, dict[str, object] | None]] = [
    ("PUT", "/api/v1/refresh/settings", {"auto_refresh_enabled": False}),
    ("POST", "/api/v1/refresh/settings/reset", None),
    ("POST", "/api/v1/refresh/pause", None),
    ("POST", "/api/v1/refresh/resume", None),
    ("POST", "/api/v1/auth/users", {"username": "mallory", "password": "Password-123!"}),
    ("POST", "/api/v1/auth/bootstrap", None),
    ("POST", "/api/v1/configuration", {}),
    ("POST", "/api/v1/finops/ingestion/approve-and-run", {}),
    ("POST", "/api/v1/aws/sync/approve-and-run", {}),
    ("POST", f"/api/v1/connections/{CID}/disable", None),
    ("POST", "/api/v1/connections/migrate-demo-ownership", None),
]
CREDENTIAL_ADMIN_OPERATIONS: list[tuple[str, str, dict[str, object] | None]] = [
    ("PUT", f"/api/v1/databricks/connections/{CID}/credentials", {}),
    ("POST", "/api/v1/databricks/connections", {}),
    ("POST", "/api/v1/connections/aws/external-id", {}),
]
SENSITIVE_READS: list[tuple[str, str, dict[str, object] | None]] = [
    ("GET", "/api/v1/connections", None),
    ("GET", f"/api/v1/connections/{CID}", None),
    ("GET", "/api/v1/refresh/settings", None),
    ("GET", "/api/v1/refresh/history", None),
    ("GET", "/api/v1/finops/cost-explorer/csv", None),
    ("GET", "/api/v1/finops/billing/summary", None),
    ("GET", "/api/v1/auth/session", None),
]
CREDENTIAL_USER_OPERATIONS: list[tuple[str, str, dict[str, object] | None]] = [
    ("POST", "/api/v1/connections", {}),
    ("PATCH", f"/api/v1/connections/{CID}", {}),
    ("DELETE", f"/api/v1/connections/{CID}", None),
    ("POST", "/api/v1/azure/connections", {}),
    ("POST", "/api/v1/aws/connections", {}),
    ("POST", "/api/v1/gcp/connections", {}),
    # Phase 05.8-H.2 (approved D5): lifecycle management is owner-or-admin for a personal connection
    # (admin-only for organization-shared), enforced in-handler by resolve_authorized_connection
    # (MANAGE). The gate itself is class U; cross-tenant/non-owner is 404 (see the cross-tenant test
    # and test_phase_05_8h2_authorization.py).
    ("POST", f"/api/v1/connections/{CID}/rotate", {}),
    ("POST", f"/api/v1/connections/{CID}/renew", {}),
    ("POST", f"/api/v1/connections/{CID}/disconnect", None),
]
# Phase 05.8-H.2 (approved D3): manual refresh is open to every member for persisted data;
# provider_ingestion is role-checked in the handler (test_phase_05_8h2_authorization.py).
MEMBER_OPERATIONS: list[tuple[str, str, dict[str, object] | None]] = [
    ("POST", "/api/v1/refresh/trigger", {}),
]
ALL_SENSITIVE: list[tuple[str, str, dict[str, object] | None]] = [
    *ADMIN_OPERATIONS,
    *CREDENTIAL_ADMIN_OPERATIONS,
    *SENSITIVE_READS,
    *CREDENTIAL_USER_OPERATIONS,
    *MEMBER_OPERATIONS,
]


def entra_settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="testing",
        catalog_offline_mode=True,
        entra_auth_enabled=True,
        entra_tenant_id=TENANT_ID,
        entra_audience=AUDIENCE,
        entra_allowed_client_ids=[APPROVED_CLIENT_ID],
        dev_auth_enabled=False,
        connection_store="memory",
    )


@pytest.fixture(scope="module")
def keys() -> Any:
    return new_rsa_key()


@pytest.fixture(autouse=True)
def reset_state() -> Any:
    azure_session_store.clear()
    connect_attempt_limiter._events.clear()
    yield
    azure_session_store.clear()


def _mock_db() -> Any:
    db = AsyncMock()
    result = MagicMock()
    result.scalars.return_value.first.return_value = None
    result.scalars.return_value.all.return_value = []
    db.execute.return_value = result
    db.add = MagicMock()
    return db


def _isolate_persistence(app: FastAPI) -> None:
    repo = InMemoryConnectionRepository()
    app.dependency_overrides[get_connection_repository] = lambda: repo

    async def fake_db() -> AsyncGenerator[Any, None]:
        yield _mock_db()

    app.dependency_overrides[get_db_session] = fake_db


@pytest.fixture
def app(keys: Any) -> FastAPI:
    application = build_app(entra_settings(), keys[1])
    _isolate_persistence(application)
    return application  # type: ignore[no-any-return]


async def send(
    app: FastAPI, method: str, path: str, headers: dict[str, str] | None, body: Any = None
) -> Any:
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t"
    ) as client:
        kwargs: dict[str, Any] = {"headers": headers or {}}
        if body is not None:
            kwargs["json"] = body
        return await client.request(method, path, **kwargs)


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def error_code(response: Any) -> str:
    return str(response.json()["error"]["message"]["error_code"])


# --------------------------------------------------------------------------------------
# Authentication: no token, forged token, foreign tenant
# --------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sensitive_operations_reject_missing_forged_and_foreign_tenant_tokens(
    app: FastAPI, keys: Any
) -> None:
    forged = bearer(make_token(new_rsa_key()[0], roles=["FinOpsAdmin"]))
    foreign = bearer(make_token(keys[0], tid=TENANT_B, roles=["FinOpsAdmin"]))
    for method, path, body in ALL_SENSITIVE:
        for headers in (None, forged, foreign):
            response = await send(app, method, path, headers, body)
            assert response.status_code == 401, (method, path, headers, response.status_code)


# --------------------------------------------------------------------------------------
# Authorization: wrong scope, unapproved client, missing role, daemon tokens
# --------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_wrong_scope_and_unapproved_client_are_forbidden_even_for_admins(
    app: FastAPI, keys: Any
) -> None:
    wrong_scope = bearer(make_token(keys[0], scp="Files.Read", roles=["FinOpsAdmin"]))
    unapproved = bearer(
        make_token(keys[0], azp="99999999-9999-9999-9999-999999999999", roles=["FinOpsAdmin"])
    )
    for method, path, body in ALL_SENSITIVE:
        response = await send(app, method, path, wrong_scope, body)
        assert response.status_code == 403, (method, path, response.status_code)
        assert error_code(response) == "INSUFFICIENT_SCOPE"
        response = await send(app, method, path, unapproved, body)
        assert response.status_code == 403, (method, path, response.status_code)
        assert error_code(response) == "UNAPPROVED_CLIENT_APPLICATION"


@pytest.mark.asyncio
async def test_administrator_and_credential_operations_require_the_admin_role(
    app: FastAPI, keys: Any
) -> None:
    viewer = bearer(make_token(keys[0], roles=["FinOpsViewer"]))
    for method, path, body in ADMIN_OPERATIONS + CREDENTIAL_ADMIN_OPERATIONS:
        response = await send(app, method, path, viewer, body)
        assert response.status_code == 403, (method, path, response.status_code)
        assert error_code(response) == "INSUFFICIENT_PERMISSIONS"


@pytest.mark.asyncio
async def test_admin_role_passes_the_policy_layer(app: FastAPI, keys: Any) -> None:
    admin = bearer(make_token(keys[0], roles=["FinOpsAdmin"]))
    # Invalid bodies stop at validation (422) *after* the policy accepted the caller.
    for method, path in (
        ("PUT", "/api/v1/refresh/settings"),
        ("POST", "/api/v1/auth/users"),
        ("POST", f"/api/v1/connections/{CID}/rotate"),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
            response = await client.request(
                method, path, headers={**admin, "Content-Type": "application/json"}, content="[]"
            )
        assert response.status_code == 422, (method, path, response.status_code)


@pytest.mark.asyncio
async def test_daemon_tokens_cannot_use_session_admin_or_credential_endpoints(
    app: FastAPI, keys: Any
) -> None:
    daemon = bearer(make_token(keys[0], scp="", roles=[ROLE_FINOPS_DAEMON, "FinOpsAdmin"]))
    for method, path, body in ALL_SENSITIVE + [("POST", "/api/v1/auth/logout", None)]:
        response = await send(app, method, path, daemon, body)
        assert response.status_code == 403, (method, path, response.status_code)
        assert error_code(response) == "OPERATION_NOT_PERMITTED_FOR_APPLICATION"


@pytest.mark.asyncio
async def test_login_endpoints_stay_public_and_validate_input(app: FastAPI) -> None:
    """POST /auth/connect and /auth/login issue sessions, so they must not demand one."""
    for path in ("/api/v1/auth/connect", "/api/v1/auth/login"):
        response = await send(app, "POST", path, None, {})
        assert response.status_code == 422, (path, response.status_code)


# --------------------------------------------------------------------------------------
# Session identities of two organizations (cross-tenant)
# --------------------------------------------------------------------------------------


def session_identity(app: FastAPI) -> None:
    """Resolve the caller from test headers as an application-session identity."""

    async def fake_current_user(request: Request) -> AuthenticatedUser:
        tid = request.headers.get("X-Test-Tenant")
        if not tid:
            raise HTTPException(status_code=401, detail={"error_code": "AUTHENTICATION_REQUIRED"})
        roles = [r for r in (request.headers.get("X-Test-Roles") or "").split(",") if r]
        return AuthenticatedUser(
            sub=SHARED_OID,
            oid=SHARED_OID,
            tid=tid,
            roles=roles,
            scopes=["access_as_user"],
            is_session_token=True,
            session_id=f"sess-{tid}",
        )

    app.dependency_overrides[get_current_user] = fake_current_user


def tenant(tid: str, *roles: str) -> dict[str, str]:
    return {"X-Test-Tenant": tid, "X-Test-Roles": ",".join(roles)}


@pytest.mark.asyncio
async def test_tenant_b_cannot_read_or_modify_tenant_a_connections(keys: Any) -> None:
    cloud = FakeCloud()
    repo = InMemoryConnectionRepository()
    app = make_app(keys, cloud, repo)
    session_identity(app)
    created = await send(app, "POST", "/api/v1/connections", tenant(TENANT_A), payload())
    assert created.status_code == 201, created.text
    cid = created.json()["id"]

    intruder = tenant(TENANT_B, "FinOpsAdmin")  # same object id, other organization, even admin
    attempts = [
        ("GET", f"/api/v1/connections/{cid}", None),
        ("PATCH", f"/api/v1/connections/{cid}", {"name": "hijack"}),
        ("POST", f"/api/v1/connections/{cid}/validate", None),
        ("POST", f"/api/v1/connections/{cid}/disable", None),
        ("POST", f"/api/v1/connections/{cid}/enable", None),
        ("POST", f"/api/v1/connections/{cid}/archive", None),
        ("POST", f"/api/v1/connections/{cid}/rotate", {"azure_client_secret": "x" * 20}),
        ("DELETE", f"/api/v1/connections/{cid}", None),
        ("GET", f"/api/v1/azure/connections/{cid}/subscriptions", None),
    ]
    for method, path, body in attempts:
        response = await send(app, method, path, intruder, body)
        assert response.status_code == 404, (method, path, response.status_code, response.text)

    listed = await send(app, "GET", "/api/v1/connections", intruder)
    assert all(c.get("id") != cid for c in listed.json())
    assert len(repo._rows) == 1
    row = next(iter(repo._rows.values()))
    assert row.owner_key == f"{TENANT_A}:{SHARED_OID}"
    assert row.name == "Production"
    owner_view = await send(app, "GET", f"/api/v1/connections/{cid}", tenant(TENANT_A))
    assert owner_view.status_code == 200


class FakeRefreshOrchestrator:
    """Tenant-keyed in-memory stand-in recording which tenant every call used."""

    def __init__(self) -> None:
        self.settings: dict[str, CustomerRefreshSettingsSchema] = {}
        self.calls: list[tuple[str, str]] = []

    def _row(self, tid: str) -> CustomerRefreshSettingsSchema:
        return self.settings.setdefault(tid, CustomerRefreshSettingsSchema(tenant_id=tid))

    async def get_or_create_settings(self, db: Any, tid: str) -> CustomerRefreshSettingsSchema:
        self.calls.append(("get", tid))
        return self._row(tid)

    async def count_active_sessions(self, db: Any, tid: str) -> int:
        return 0

    def to_schema(self, row: Any, active_sessions_count: int = 0) -> Any:
        return row

    async def update_settings(self, db: Any, tid: str, body: Any) -> Any:
        self.calls.append(("update", tid))
        row = self._row(tid)
        self.settings[tid] = row.model_copy(update=body.model_dump(exclude_none=True))
        return self.settings[tid]

    async def reset_settings(self, db: Any, tid: str) -> Any:
        self.calls.append(("reset", tid))
        self.settings[tid] = CustomerRefreshSettingsSchema(tenant_id=tid)
        return self.settings[tid]

    async def pause_or_resume(self, db: Any, tid: str, pause_minutes: Any = None) -> Any:
        self.calls.append(("pause" if pause_minutes else "resume", tid))
        return self._row(tid)

    async def list_history(self, db: Any, tid: str, **_: Any) -> list[Any]:
        self.calls.append(("history", tid))
        return []

    async def record_heartbeat(self, db: Any, *, tenant_id: str, **_: Any) -> Any:
        from datetime import UTC, datetime

        from cloud_recommender.schemas.refresh import PresenceHeartbeatResponse

        self.calls.append(("heartbeat", tenant_id))
        return PresenceHeartbeatResponse(
            tenant_id=tenant_id,
            session_id="lease",
            active_sessions_count=1,
            refresh_state="ACTIVE",
            expires_at=datetime.now(UTC),
            data_publication_version=1,
        )


@pytest.mark.asyncio
async def test_refresh_settings_are_tenant_isolated_and_admin_only(keys: Any) -> None:
    app = build_app(entra_settings(), keys[1])
    _isolate_persistence(app)
    session_identity(app)
    fake = FakeRefreshOrchestrator()
    with patch("cloud_recommender.api.routes.refresh.get_refresh_orchestrator", return_value=fake):
        # tenant B viewer cannot change anything; tenant B admin changes only tenant B
        viewer_b = tenant(TENANT_B)
        for method, path, body in ADMIN_OPERATIONS[:4]:
            response = await send(app, method, path, viewer_b, body)
            assert response.status_code == 403, (method, path, response.status_code)
        admin_b = tenant(TENANT_B, "FinOpsAdmin")
        changed = await send(
            app, "PUT", "/api/v1/refresh/settings", admin_b, {"auto_refresh_enabled": False}
        )
        assert changed.status_code == 200, changed.text
        assert changed.json()["tenant_id"] == TENANT_B
        paused = await send(app, "POST", "/api/v1/refresh/pause", admin_b)
        assert paused.status_code == 200 and paused.json()["tenant_id"] == TENANT_B

        view_a = await send(app, "GET", "/api/v1/refresh/settings", tenant(TENANT_A))
        assert view_a.status_code == 200
        assert view_a.json()["tenant_id"] == TENANT_A
        assert view_a.json()["auto_refresh_enabled"] is True  # untouched by tenant B
        history_a = await send(app, "GET", "/api/v1/refresh/history", tenant(TENANT_A))
        assert history_a.status_code == 200

    assert {tid for op, tid in fake.calls if op in ("update", "pause")} == {TENANT_B}
    assert {tid for op, tid in fake.calls if op in ("get", "history")} == {TENANT_A}


@pytest.mark.asyncio
async def test_presence_heartbeat_is_open_to_every_signed_in_user_in_own_tenant(
    keys: Any,
) -> None:
    app = build_app(entra_settings(), keys[1])
    _isolate_persistence(app)
    session_identity(app)
    fake = FakeRefreshOrchestrator()
    with patch("cloud_recommender.api.routes.refresh.get_refresh_orchestrator", return_value=fake):
        response = await send(
            app,
            "POST",
            "/api/v1/refresh/presence/heartbeat",
            tenant(TENANT_A),  # no roles at all
            {"session_id": "tab-1", "visibility_state": "visible", "tenant_id": TENANT_B},
        )
    assert response.status_code == 200, response.text
    assert fake.calls == [("heartbeat", TENANT_A)]  # client-supplied tenant is ignored


@pytest.mark.asyncio
async def test_user_provisioning_is_bound_to_the_admins_own_organization(keys: Any) -> None:
    app = build_app(entra_settings(), keys[1])
    _isolate_persistence(app)
    session_identity(app)
    created: dict[str, Any] = {}

    async def fake_create(db: Any, **kwargs: Any) -> Any:
        created.update(kwargs)
        user = MagicMock()
        user.id, user.username, user.email = "u1", kwargs["username"], kwargs["email"]
        user.display_name, user.roles = kwargs["display_name"], kwargs["roles"]
        return user

    with (
        patch("cloud_recommender.api.routes.auth.create_user_account", new=fake_create),
        patch("cloud_recommender.api.routes.auth.ensure_auth_tables", new=AsyncMock()),
    ):
        body = {"username": "newuser", "password": "Password-123!", "roles": ["FinOpsAdmin"]}
        denied = await send(app, "POST", "/api/v1/auth/users", tenant(TENANT_B), body)
        assert denied.status_code == 403 and created == {}
        response = await send(
            app, "POST", "/api/v1/auth/users", tenant(TENANT_B, "FinOpsAdmin"), body
        )
    assert response.status_code == 201, response.text
    assert created["organization"] == TENANT_B


# --------------------------------------------------------------------------------------
# Microsoft OAuth callback: browser binding of the single-use state
# --------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_oauth_login_sets_an_httponly_binding_cookie(app: FastAPI, keys: Any) -> None:
    init = MicrosoftLoginInitResponse(
        configured=True, authorization_url="https://login.example/x", state="state-123"
    )
    with patch.object(
        ms_routes.MicrosoftSsoService,  # type: ignore[attr-defined]
        "initiate_login",
        new=AsyncMock(return_value=init),
    ):
        response = await send(
            app, "POST", "/api/v1/auth/microsoft/login", bearer(make_token(keys[0])), {}
        )
    assert response.status_code == 200, response.text
    cookie = response.headers["set-cookie"]
    assert ms_routes.OAUTH_BINDING_COOKIE in cookie
    assert hashlib.sha256(b"state-123").hexdigest() in cookie
    assert "httponly" in cookie.lower() and "samesite=lax" in cookie.lower()
    assert "Path=/api/v1/auth/microsoft" in cookie
    assert "state-123;" not in cookie  # the raw state is never stored in the cookie


@pytest.mark.asyncio
async def test_oauth_callback_rejects_a_state_from_another_browser(app: FastAPI) -> None:
    handle = AsyncMock(return_value=("/?ms_status=connected", None))
    with patch.object(ms_routes.MicrosoftSsoService, "handle_callback", new=handle):  # type: ignore[attr-defined]
        no_cookie = await send(
            app, "GET", "/api/v1/auth/microsoft/callback?code=c&state=attacker-state", None
        )
        assert no_cookie.status_code == 302
        assert "STATE_BINDING_MISMATCH" in no_cookie.headers["location"]

        wrong = {"Cookie": f"{ms_routes.OAUTH_BINDING_COOKIE}={'0' * 64}"}
        mismatch = await send(
            app, "GET", "/api/v1/auth/microsoft/callback?code=c&state=attacker-state", wrong
        )
        assert "STATE_BINDING_MISMATCH" in mismatch.headers["location"]
        handle.assert_not_awaited()  # the state is not consumed by a foreign browser

        bound = {
            "Cookie": f"{ms_routes.OAUTH_BINDING_COOKIE}="
            + hashlib.sha256(b"good-state").hexdigest()
        }
        ok = await send(
            app, "GET", "/api/v1/auth/microsoft/callback?code=c&state=good-state", bound
        )
    assert ok.status_code == 302
    assert ok.headers["location"].endswith("/?ms_status=connected")
    handle.assert_awaited_once()
    assert ms_routes.OAUTH_BINDING_COOKIE in ok.headers.get("set-cookie", "")  # cleared
