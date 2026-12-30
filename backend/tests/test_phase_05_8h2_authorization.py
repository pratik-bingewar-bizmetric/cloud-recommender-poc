# ruff: noqa: ARG001, ARG002
"""Phase 05.8-H.2 authorization: D1 machine login, D2 connection authorization, D3 refresh, D6.

No network, no database (persistence and provider services are replaced by in-memory fakes).
Multi-organization callers are application-session identities (see test_phase_05_8h1_*).
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncGenerator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI, HTTPException, Request
from httpx import ASGITransport, AsyncClient

from cloud_recommender.api.connection_deps import get_connection_repository
from cloud_recommender.api.routes import finops as finops_routes
from cloud_recommender.core.app_sessions import get_app_session_store
from cloud_recommender.core.auth import AuthenticatedUser, get_current_user
from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.core.machine_identity import load_provisioned_machine_identities
from cloud_recommender.db.repositories.connection_repo import (
    InMemoryConnectionRepository,
    StoredConnection,
)
from cloud_recommender.db.session import get_db_session
from cloud_recommender.main import create_app
from cloud_recommender.schemas.refresh import RefreshTriggerResponse
from cloud_recommender.services.azure_live.credentials import AzureToken
from cloud_recommender.services.azure_live.session_store import azure_session_store
from cloud_recommender.services.connections import authorization as authz
from cloud_recommender.services.connections.authorization import (
    ConnectionPermission,
    resolve_authorized_connection,
)

ORG_A, ORG_B = "org-alpha", "org-bravo"
OID = "11111111-2222-3333-4444-555555555555"
OTHER_OID = "99999999-2222-3333-4444-555555555555"
SP_TENANT = "aaaaaaaa-1111-1111-1111-111111111111"
SP_CLIENT = "bbbbbbbb-2222-2222-2222-222222222222"
SUB = "cccccccc-3333-3333-3333-333333333333"
DBX = "databricks-azure-dev"


def member(org: str, *roles: str, oid: str = OID) -> AuthenticatedUser:
    return AuthenticatedUser(
        sub=oid,
        oid=oid,
        tid=org,
        roles=list(roles),
        scopes=["access_as_user"],
        is_session_token=True,
        session_id=f"sess-{org}-{oid[:4]}",
    )


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("ORGANIZATION_CONNECTION_TENANTS_JSON", json.dumps({DBX: ORG_A}))
    monkeypatch.setenv("CONNECTION_STORE", "memory")
    get_settings.cache_clear()
    azure_session_store.clear()
    yield
    azure_session_store.clear()
    get_settings.cache_clear()


@pytest.fixture
def no_db_records(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _none(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(authz, "_databricks_record", _none)


def build(repo: InMemoryConnectionRepository | None = None) -> FastAPI:
    app = create_app()

    async def current_user(request: Request) -> AuthenticatedUser:
        org = request.headers.get("X-Org")
        if not org:
            raise HTTPException(status_code=401, detail={"error_code": "AUTHENTICATION_REQUIRED"})
        roles = [r for r in (request.headers.get("X-Roles") or "").split(",") if r]
        return member(org, *roles, oid=request.headers.get("X-Oid") or OID)

    app.dependency_overrides[get_current_user] = current_user
    store = repo or InMemoryConnectionRepository()
    app.dependency_overrides[get_connection_repository] = lambda: store

    async def fake_db() -> AsyncGenerator[Any, None]:
        db = AsyncMock()
        db.add = MagicMock()
        yield db

    app.dependency_overrides[get_db_session] = fake_db
    return app


def who(org: str, *roles: str, oid: str = OID) -> dict[str, str]:
    return {"X-Org": org, "X-Roles": ",".join(roles), "X-Oid": oid}


async def send(
    app: FastAPI, method: str, path: str, headers: dict[str, str], body: Any = None
) -> Any:
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t"
    ) as client:
        kwargs: dict[str, Any] = {"headers": headers}
        if body is not None:
            kwargs["json"] = body
        return await client.request(method, path, **kwargs)


def code(response: Any) -> str:
    body = response.json()
    msg = body.get("error", {}).get("message") if isinstance(body.get("error"), dict) else None
    if isinstance(msg, dict):
        return str(msg.get("error_code"))
    detail = body.get("detail")
    return str(detail.get("error_code")) if isinstance(detail, dict) else ""


# ======================================================================================
# D1: cloud credentials never yield application sessions or roles
# ======================================================================================


def _settings(**kw: Any) -> Settings:
    return Settings(_env_file=None, app_env="testing", **kw)


def test_machine_identity_provisioning_is_deny_by_default_and_never_admin() -> None:
    assert load_provisioned_machine_identities(_settings()) == []
    raw = json.dumps(
        [
            {
                "tenant_id": SP_TENANT,
                "client_id": SP_CLIENT,
                "organization": ORG_A,
                "roles": ["FinOpsAdmin", "FinOpsAnalyst", "Owner"],
            },
            {"tenant_id": "not-a-guid", "client_id": SP_CLIENT, "organization": ORG_A},
            {"tenant_id": SP_TENANT, "client_id": SP_CLIENT, "organization": "bad org!"},
        ]
    )
    idents = load_provisioned_machine_identities(
        _settings(service_principal_login_identities_json=raw)
    )
    assert len(idents) == 1
    assert idents[0].organization == ORG_A and idents[0].roles == ("FinOpsAnalyst",)


def _connect_body() -> dict[str, str]:
    return {
        "account_name": "Machine",
        "subscription_id": SUB,
        "tenant_id": SP_TENANT,
        "client_id": SP_CLIENT,
        "client_secret": "valid-looking-secret-value",
    }


@pytest.mark.asyncio
async def test_unprovisioned_service_principal_is_rejected_before_any_cloud_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SERVICE_PRINCIPAL_LOGIN_IDENTITIES_JSON", raising=False)
    get_settings.cache_clear()
    acquire = AsyncMock()
    with patch("cloud_recommender.api.routes.auth.acquire_service_principal_token", new=acquire):
        response = await send(create_app(), "POST", "/api/v1/auth/connect", {}, _connect_body())
    get_settings.cache_clear()
    assert response.status_code == 403
    assert code(response) == "SERVICE_PRINCIPAL_NOT_PROVISIONED"
    acquire.assert_not_called()
    assert get_app_session_store().list_active_sessions() == [] or all(
        s.client_id != SP_CLIENT for s in get_app_session_store().list_active_sessions()
    )


@pytest.mark.asyncio
async def test_provisioned_machine_session_gets_scoped_roles_and_cannot_administer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from cloud_recommender.schemas.azure_live import DataAccessState, DataDomain, DataSource

    monkeypatch.setenv(
        "SERVICE_PRINCIPAL_LOGIN_IDENTITIES_JSON",
        json.dumps(
            [
                {
                    "tenant_id": SP_TENANT,
                    "client_id": SP_CLIENT,
                    "organization": ORG_A,
                    "roles": ["FinOpsAdmin"],
                }
            ]
        ),
    )
    get_settings.cache_clear()
    token = AzureToken(value="arm-token", expires_at=time.time() + 3600)
    source = DataSource(
        connection_id="conn-x",
        tenant_id=SP_TENANT,
        client_id=SP_CLIENT,
        subscription_id=SUB,
        api="GET /subscriptions/{id}",
        fetched_at=datetime.now(UTC),
    )
    ok = DataDomain(
        domain="requested_subscription",
        state=DataAccessState.ACCESSIBLE,
        items=[],
        source=source,
        http_status=200,
    )
    app = create_app()
    with (
        patch(
            "cloud_recommender.api.routes.auth.acquire_service_principal_token",
            new=AsyncMock(return_value=token),
        ),
        patch(
            "cloud_recommender.api.routes.auth.AzureLiveDataService.verify_subscription",
            new=AsyncMock(return_value=ok),
        ),
        patch(
            "cloud_recommender.api.routes.auth.AzureLiveDataService.cost",
            new=AsyncMock(return_value=ok),
        ),
    ):
        response = await send(app, "POST", "/api/v1/auth/connect", {}, _connect_body())
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["roles"] == [] and data["organization"] == ORG_A  # FinOpsAdmin is dropped
    bearer = {"Authorization": f"Bearer {data['session_token']}"}
    denied = await send(
        app, "PUT", "/api/v1/refresh/settings", bearer, {"auto_refresh_enabled": False}
    )
    assert denied.status_code == 403 and code(denied) == "INSUFFICIENT_PERMISSIONS"
    session = await send(app, "GET", "/api/v1/auth/session", bearer)
    assert session.status_code == 200 and session.json()["roles"] == []
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_session_without_provisioned_organization_is_rejected() -> None:
    raw, _ = get_app_session_store().create_session(
        account_name="legacy",
        tenant_id=SP_TENANT,
        subscription_id=SUB,
        subscription_name="s",
        client_id=SP_CLIENT,
        connection_id="conn-legacy",
    )
    response = await send(
        create_app(), "GET", "/api/v1/auth/session", {"Authorization": f"Bearer {raw}"}
    )
    assert response.status_code == 401 and code(response) == "SESSION_NOT_PROVISIONED"


def test_only_the_login_routes_mint_application_sessions_aws_never_does() -> None:
    """Cloud connector flows (Azure SP connections, AWS keys/roles, GCP) never create sessions."""
    src = Path(__file__).resolve().parents[1] / "src" / "cloud_recommender"
    minting = sorted(
        str(p.relative_to(src))
        for p in src.rglob("*.py")
        if "create_session(" in p.read_text(encoding="utf-8") and p.name not in ("app_sessions.py",)
    )
    assert minting == [str(Path("api/routes/auth.py"))]
    cookie_setters = sorted(
        str(p.relative_to(src))
        for p in src.rglob("*.py")
        if "settings.session_cookie_name" in p.read_text(encoding="utf-8")
        and "set_cookie(" in p.read_text(encoding="utf-8")
    )
    assert cookie_setters == [str(Path("api/routes/auth.py"))]


# ======================================================================================
# D2: centralized connection resolution
# ======================================================================================


@pytest.mark.asyncio
async def test_resolver_deployment_connection_requires_organization_binding(
    env: None, no_db_records: None
) -> None:
    ctx = await resolve_authorized_connection(member(ORG_A), DBX)
    assert ctx.tenant_id == ORG_A and ctx.shared and ctx.source == "deployment"
    assert ctx.cache_scope() == f"{ORG_A}|{DBX}"
    for user, cid in (
        (member(ORG_B), DBX),
        (member(ORG_A), "databricks-finops-dev"),
        (member(ORG_A), "no-such-connection"),
        (member(ORG_A), "../etc"),
    ):
        with pytest.raises(HTTPException) as exc:
            await resolve_authorized_connection(user, cid)
        assert exc.value.status_code == 404  # foreign and missing are indistinguishable
    no_tenant = AuthenticatedUser(sub="x", is_session_token=True)
    with pytest.raises(HTTPException) as exc:
        await resolve_authorized_connection(no_tenant, DBX)
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_resolver_persistent_connection_owner_shared_and_permissions(env: None) -> None:
    repo = InMemoryConnectionRepository()
    priv = StoredConnection(
        id="00000000-0000-0000-0000-0000000000a1",
        owner_key=f"{ORG_A}:{OID}",
        provider="azure",
        auth_method="service_principal",
        name="p",
        scope_id=SUB,
    )
    shared = StoredConnection(
        id="00000000-0000-0000-0000-0000000000a2",
        owner_key=f"{ORG_A}:{OID}",
        provider="azure",
        auth_method="service_principal",
        name="s",
        scope_id=SUB + "x",
        integration_config={"organization_shared": True},
    )
    await repo.add(priv)
    await repo.add(shared)
    owner, colleague, foreign = (
        member(ORG_A),
        member(ORG_A, oid=OTHER_OID),
        member(ORG_B, "FinOpsAdmin"),
    )

    assert (await resolve_authorized_connection(owner, priv.id, repo=repo)).shared is False
    ctx = await resolve_authorized_connection(colleague, shared.id, repo=repo)
    assert ctx.shared and ctx.owner_key == f"{ORG_A}:{OID}"
    for user, cid in ((colleague, priv.id), (foreign, priv.id), (foreign, shared.id)):
        with pytest.raises(HTTPException) as exc:
            await resolve_authorized_connection(user, cid, repo=repo)
        assert exc.value.status_code == 404
    with pytest.raises(HTTPException) as exc:  # shared but not owner/admin
        await resolve_authorized_connection(
            colleague, shared.id, ConnectionPermission.MANAGE, repo=repo
        )
    assert exc.value.status_code == 403
    await resolve_authorized_connection(
        member(ORG_A, "FinOpsAdmin", oid=OTHER_OID),
        shared.id,
        ConnectionPermission.MANAGE,
        repo=repo,
    )
    with pytest.raises(HTTPException) as exc:
        await resolve_authorized_connection(owner, priv.id, ConnectionPermission.OPERATE, repo=repo)
    assert exc.value.status_code == 403
    await resolve_authorized_connection(
        member(ORG_A, "FinOpsAnalyst"), priv.id, ConnectionPermission.OPERATE, repo=repo
    )


# Representative operations per surface group, all addressing tenant A's connection.
CROSS_TENANT_SURFACES = [
    ("analytics", "GET", "/api/v1/finops/overview", None),
    ("analytics(explicit)", "GET", f"/api/v1/finops/overview?connection_id={DBX}", None),
    ("cost explorer", "GET", f"/api/v1/finops/cost-explorer?connection_id={DBX}", None),
    ("csv export", "GET", f"/api/v1/finops/cost-explorer/csv?connection_id={DBX}", None),
    ("kpi drill-down", "GET", f"/api/v1/finops/kpis/total_cost?connection_id={DBX}", None),
    ("forecast/historical", "GET", f"/api/v1/finops/forecast-budgets?connection_id={DBX}", None),
    ("ai analysis", "GET", f"/api/v1/finops/ai-analysis/overview?connection_id={DBX}", None),
    ("optimization", "GET", f"/api/v1/finops/optimization-advisor?connection_id={DBX}", None),
    ("anomalies", "GET", f"/api/v1/finops/anomaly-detection?connection_id={DBX}", None),
    ("discovery", "GET", f"/api/v1/databricks/connections/{DBX}/discovery", None),
    (
        "dbx optimization",
        "GET",
        f"/api/v1/databricks/connections/{DBX}/optimization-recommendations",
        None,
    ),
    ("dbx cost analysis", "GET", f"/api/v1/databricks/connections/{DBX}/cost-analysis", None),
    ("configuration", "GET", f"/api/v1/configuration/{DBX}", None),
    ("ingestion", "GET", f"/api/v1/ingestion/{DBX}/runs", None),
    ("refresh history", "GET", f"/api/v1/refresh/history?connection_id={DBX}", None),
    ("refresh trigger", "POST", "/api/v1/refresh/trigger", {"connection_id": DBX}),
    (
        "provider enqueue",
        "POST",
        "/api/v1/refresh/trigger",
        {"connection_id": DBX, "refresh_kind": "provider_ingestion"},
    ),
]


@pytest.mark.asyncio
async def test_every_surface_group_returns_404_for_another_tenants_connection(
    env: None, no_db_records: None
) -> None:
    app = build()
    finops_service = MagicMock()
    app.dependency_overrides[finops_routes.get_finops_service] = lambda: finops_service
    orchestrator = MagicMock()
    with patch(
        "cloud_recommender.api.routes.refresh.get_refresh_orchestrator", return_value=orchestrator
    ):
        for group, method, path, body in CROSS_TENANT_SURFACES:
            response = await send(
                app, method, path, who(ORG_B, "FinOpsAdmin", "FinOpsAnalyst"), body
            )
            assert response.status_code == 404, (group, response.status_code, response.text)
            assert code(response) == "CONNECTION_NOT_FOUND", group
    assert finops_service.mock_calls == []  # nothing was computed, cached or exported
    assert orchestrator.mock_calls == []


@pytest.mark.asyncio
async def test_authorized_tenant_reads_and_cache_keys_bind_tenant_and_connection(
    env: None, no_db_records: None
) -> None:
    app = build()
    service = MagicMock()
    service.export_cost_ledger_csv.return_value = "a,b\n1,2\n"
    app.dependency_overrides[finops_routes.get_finops_service] = lambda: service
    response = await send(
        app, "GET", f"/api/v1/finops/cost-explorer/csv?connection_id={DBX}", who(ORG_A)
    )
    assert response.status_code == 200 and response.text == "a,b\n1,2\n"

    key_a = finops_routes._build_route_cache_key(
        current_user=member(ORG_A),
        service=service,
        connection_id=DBX,
        workspace_id=None,
        period="month",
        resource_id=None,
        resource_type=None,
    )
    key_b = finops_routes._build_route_cache_key(
        current_user=member(ORG_B),
        service=service,
        connection_id=DBX,
        workspace_id=None,
        period="month",
        resource_id=None,
        resource_type=None,
    )
    key_other_conn = finops_routes._build_route_cache_key(
        current_user=member(ORG_A),
        service=service,
        connection_id="databricks-finops-dev",
        workspace_id=None,
        period="month",
        resource_id=None,
        resource_type=None,
    )
    assert len({key_a, key_b, key_other_conn}) == 3
    with pytest.raises(HTTPException):  # no "default" tenant for real users
        finops_routes._tenant_id_for(AuthenticatedUser(sub="x", is_session_token=True))


@pytest.mark.asyncio
async def test_databricks_listing_only_shows_authorized_connections(
    env: None, no_db_records: None
) -> None:
    app = build()
    with patch(
        "cloud_recommender.services.databricks.workspace_service.DatabricksWorkspaceService.sync_from_db",
        new=AsyncMock(return_value=None),
    ):
        a = await send(app, "GET", "/api/v1/databricks/connections", who(ORG_A))
        b = await send(app, "GET", "/api/v1/databricks/connections", who(ORG_B))
    assert a.status_code == 200 and b.status_code == 200
    assert [c["connection_id"] for c in a.json()] == [DBX]
    assert b.json() == []


@pytest.mark.asyncio
async def test_live_azure_billing_history_and_xlsx_import_are_owner_bound(
    env: None, no_db_records: None
) -> None:
    app = build()
    session = azure_session_store.create(
        owner_key=f"{ORG_A}:{OID}",
        tenant_id=SP_TENANT,
        client_id=SP_CLIENT,
        token=AzureToken(value="t", expires_at=time.time() + 3600),
    )
    base = f"/api/v1/azure/connections/{session.connection_id}/subscriptions/{SUB}"
    for method, path in (
        ("GET", f"{base}/billing/historical"),
        ("POST", f"{base}/billing/import-provider-export"),
    ):
        response = await send(app, method, path, who(ORG_B, "FinOpsAdmin"))
        assert response.status_code == 404, (path, response.status_code)


# ======================================================================================
# D3: viewer / analyst manual refresh contract
# ======================================================================================


def _refresh_result() -> RefreshTriggerResponse:
    return RefreshTriggerResponse(
        status="COMPLETED",
        data_publication_version=2,
        message="ok",
        triggered_at=datetime.now(UTC),
        history_ids=["h1"],
    )


@pytest.mark.asyncio
async def test_viewer_persisted_refresh_never_enqueues_and_provider_refresh_needs_role(
    env: None, no_db_records: None
) -> None:
    app = build()
    orchestrator = MagicMock()
    orchestrator.trigger_scoped_refresh = AsyncMock(return_value=_refresh_result())
    enqueue = AsyncMock()
    with (
        patch(
            "cloud_recommender.api.routes.refresh.get_refresh_orchestrator",
            return_value=orchestrator,
        ),
        patch(
            "cloud_recommender.services.databricks.ingestion_queue_service."
            "IngestionQueueService.enqueue_or_coalesce",
            new=enqueue,
        ),
    ):
        viewer = who(ORG_A)  # no FinOps role = implicit viewer
        ok = await send(
            app,
            "POST",
            "/api/v1/refresh/trigger",
            viewer,
            {"connection_id": DBX, "data_sources": ["dbu_usage", "resource_inventory"]},
        )
        assert ok.status_code == 200, ok.text
        assert ok.json()["refresh_kind"] == "persisted_data" and ok.json()["enqueued_job_ids"] == []
        denied = await send(
            app,
            "POST",
            "/api/v1/refresh/trigger",
            viewer,
            {"connection_id": DBX, "refresh_kind": "provider_ingestion"},
        )
        assert denied.status_code == 403
        assert code(denied) == "INSUFFICIENT_ROLE_FOR_PROVIDER_REFRESH"
        assert enqueue.await_count == 0
        assert orchestrator.trigger_scoped_refresh.await_count == 1

        missing = await send(
            app,
            "POST",
            "/api/v1/refresh/trigger",
            who(ORG_A, "FinOpsAnalyst"),
            {"refresh_kind": "provider_ingestion"},
        )
        assert missing.status_code == 422

        job = MagicMock(id="job-1")

        async def fake_enqueue(_db: Any, **kw: Any) -> Any:
            from cloud_recommender.services.databricks.ingestion_queue_service import StreamType

            assert kw["sql_approved"] is False and kw["tenant_id"] == ORG_A
            if kw["stream"] == StreamType.DATABRICKS_USAGE:
                raise PermissionError("approval required")
            return job

        enqueue.side_effect = fake_enqueue
        analyst = await send(
            app,
            "POST",
            "/api/v1/refresh/trigger",
            who(ORG_A, "FinOpsAnalyst"),
            {
                "connection_id": DBX,
                "refresh_kind": "provider_ingestion",
                "data_sources": ["dbu_usage", "resource_inventory", "query_history"],
            },
        )
    assert analyst.status_code == 200, analyst.text
    body = analyst.json()
    assert body["enqueued_job_ids"] == ["job-1"]
    assert body["approval_required_sources"] == ["dbu_usage"]
    assert body["not_provider_sources"] == ["query_history"]
    assert {c.kwargs["connection_id"] for c in enqueue.await_args_list} == {DBX}


# ======================================================================================
# D6: demo ownership migration disabled outside development
# ======================================================================================


@pytest.mark.asyncio
async def test_demo_ownership_migration_is_disabled_outside_development(env: None) -> None:
    app = build()
    response = await send(
        app, "POST", "/api/v1/connections/migrate-demo-ownership", who(ORG_A, "FinOpsAdmin")
    )
    assert response.status_code == 404
    assert code(response) == "ROUTE_DISABLED_OUTSIDE_DEVELOPMENT"


# ======================================================================================
# H.1 review: explicit SP args on AWS Databricks hosts (no escalation, no silent fallback)
# ======================================================================================

AWS_HOST = "https://dbc-00000000-0000.cloud.databricks.com"
SP_ID = "4f1c2d3e-0000-4000-8000-000000000abc"
SP_SECRET = "dose" + "0123456789abcdef" * 2


def _dbx_auth(**kw: Any) -> Any:
    from cloud_recommender.services.databricks.auth import DatabricksAuthService

    return DatabricksAuthService(settings=_settings(databricks_auth_type="", **kw))


def test_aws_explicit_sp_selects_oauth_m2m_and_never_the_cli_profile() -> None:
    created: list[dict[str, Any]] = []

    def fake_client(**kw: Any) -> Any:
        created.append(kw)
        return MagicMock()

    with (
        patch(
            "cloud_recommender.services.databricks.auth.WorkspaceClient", side_effect=fake_client
        ),
        patch("cloud_recommender.services.databricks.auth.find_databricks_cli_executable") as cli,
    ):
        _dbx_auth().create_workspace_client(
            host=AWS_HOST,
            cloud="aws",
            client_id=SP_ID,
            client_secret=SP_SECRET,
            environment="development",
        )
    assert created == [
        {"host": AWS_HOST, "client_id": SP_ID, "client_secret": SP_SECRET, "auth_type": "oauth-m2m"}
    ]
    cli.assert_not_called()


@pytest.mark.parametrize(
    ("cid", "secret"), [(SP_ID, None), (None, SP_SECRET), (SP_ID, "<placeholder>")]
)
def test_aws_incomplete_explicit_sp_fails_instead_of_falling_back(
    cid: str | None, secret: str | None
) -> None:
    from cloud_recommender.services.databricks.auth import DatabricksAuthError

    with (
        patch("cloud_recommender.services.databricks.auth.WorkspaceClient") as client,
        patch("cloud_recommender.services.databricks.auth.find_databricks_cli_executable") as cli,
        pytest.raises(DatabricksAuthError, match="refusing fallback"),
    ):
        _dbx_auth().create_workspace_client(
            host=AWS_HOST,
            cloud="aws",
            client_id=cid,
            client_secret=secret,
            environment="development",
        )
    client.assert_not_called()
    cli.assert_not_called()


def test_sql_client_never_passes_ambient_sp_credentials_to_aws_workspaces() -> None:
    from cloud_recommender.services.databricks.sql_client import DatabricksSqlService

    ambient = _settings(databricks_client_id=SP_ID, databricks_client_secret=SP_SECRET)
    aws = DatabricksSqlService(settings=ambient, host=AWS_HOST, workspace_client=MagicMock())
    assert aws.cloud == "aws" and aws.client_id is None and aws.client_secret is None
    azure = DatabricksSqlService(
        settings=ambient, host="https://adb-1.1.azuredatabricks.net", workspace_client=MagicMock()
    )
    assert azure.client_id == SP_ID  # Azure keeps its ambient SP (unchanged)


# ======================================================================================
# D4 (approved): per-user, owner-scoped notification management; org alerts stay admin-only
# ======================================================================================


def test_d4_notification_endpoints_are_user_scoped_not_admin() -> None:
    """The reviewed classification and the runtime user-list agree that notification management is
    open to any authenticated user (class U), no longer FinOpsAdmin-only."""
    from route_authorization_classification import ROUTE_CLASSIFICATION  # type: ignore[import-not-found]

    from cloud_recommender.core.auth import USER_NON_GET_ENDPOINTS

    user_ops = [
        ("POST", "/api/v1/notifications/push/subscribe"),
        ("DELETE", "/api/v1/notifications/push/subscriptions/{subscription_id}"),
        ("POST", "/api/v1/notifications/push/test"),
        ("POST", "/api/v1/notifications/push/test/{event_id}/cancel"),
        ("PATCH", "/api/v1/notifications/preferences"),
        ("PATCH", "/api/v1/notifications/{notification_id}/read"),
        ("POST", "/api/v1/notifications/read-all"),
    ]
    for op in user_ops:
        assert ROUTE_CLASSIFICATION[op] == ("tenant_scoped_resource", "U"), op
    base = "cloud_recommender.api.routes.notifications"
    for ep in (
        f"{base}.subscribe_push_device",
        f"{base}.delete_push_subscription",
        f"{base}.send_or_schedule_push_test",
        f"{base}.cancel_scheduled_push_test",
        f"{base}.update_notification_preferences",
        f"{base}.mark_notification_read",
        f"{base}.mark_all_notifications_read",
    ):
        assert ep in USER_NON_GET_ENDPOINTS, ep


def test_d4_owner_and_tenant_are_token_derived_and_tenant_scoped() -> None:
    """Notification ownership is the token's tenant+subject, so two users of different tenants can
    never resolve to the same owner key, and a caller without a tenant is refused (cross-tenant)."""
    from cloud_recommender.api.routes.notifications import _tenant_of
    from cloud_recommender.core.auth import owner_key_for

    a, b = member(ORG_A), member(ORG_B, oid=OTHER_OID)
    assert owner_key_for(a) != owner_key_for(b)
    assert _tenant_of(a) == ORG_A and _tenant_of(b) == ORG_B
    tenantless = AuthenticatedUser(sub="x", oid="x", tid=None, is_session_token=True)
    with pytest.raises(HTTPException) as exc:
        _tenant_of(tenantless)
    assert exc.value.status_code == 403
    detail = exc.value.detail
    assert isinstance(detail, dict)
    assert detail["error_code"] == "TENANT_CONTEXT_REQUIRED"


@pytest.mark.asyncio
async def test_d4_notification_management_is_open_to_any_authenticated_user(env: None) -> None:
    """A signed-in user with NO roles can manage their own notifications: the operations are no
    longer rejected with 403 INSUFFICIENT_PERMISSIONS (the former admin-only behaviour)."""
    app = build()
    user = who(ORG_A)  # no roles
    probes: list[tuple[str, str, dict[str, object] | None]] = [
        ("POST", "/api/v1/notifications/read-all", None),
        ("PATCH", "/api/v1/notifications/evt-123/read", None),
        ("PATCH", "/api/v1/notifications/preferences", {}),
        ("POST", "/api/v1/notifications/push/test/evt-9/cancel", None),
    ]
    for method, path, body in probes:
        r = await send(app, method, path, user, body)
        assert r.status_code != 401, (method, path)
        assert not (r.status_code == 403 and code(r) == "INSUFFICIENT_PERMISSIONS"), (method, path)


# ======================================================================================
# D5 (approved): connection lifecycle = owner OR org FinOpsAdmin for personal; admin-only for shared
# ======================================================================================


@pytest.mark.asyncio
async def test_d5_admin_manages_a_foreign_personal_connection_only_under_manage(env: None) -> None:
    repo = InMemoryConnectionRepository()
    priv = StoredConnection(
        id="00000000-0000-0000-0000-0000000000d5",
        owner_key=f"{ORG_A}:{OID}",
        provider="azure",
        auth_method="service_principal",
        name="p",
        scope_id=SUB,
    )
    await repo.add(priv)
    admin = member(ORG_A, "FinOpsAdmin", oid=OTHER_OID)
    colleague = member(ORG_A, oid=OTHER_OID)
    # Elevated access is scoped to MANAGE only: a personal connection stays hidden for data reads.
    for perm in (ConnectionPermission.READ, ConnectionPermission.OPERATE):
        with pytest.raises(HTTPException) as exc:
            await resolve_authorized_connection(admin, priv.id, perm, repo=repo)
        assert exc.value.status_code == 404
    ctx = await resolve_authorized_connection(
        admin, priv.id, ConnectionPermission.MANAGE, repo=repo
    )
    assert ctx.owner_key == f"{ORG_A}:{OID}"  # acts on the real owner's record
    with pytest.raises(HTTPException) as exc:  # a non-admin colleague still cannot (404, hidden)
        await resolve_authorized_connection(
            colleague, priv.id, ConnectionPermission.MANAGE, repo=repo
        )
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_d5_lifecycle_routes_enforce_manage(env: None) -> None:
    from unittest.mock import AsyncMock, MagicMock

    from cloud_recommender.api.connection_deps import get_connection_manager

    repo = InMemoryConnectionRepository()
    priv = StoredConnection(
        id="00000000-0000-0000-0000-0000000000d6",
        owner_key=f"{ORG_A}:{OID}",
        provider="azure",
        auth_method="service_principal",
        name="p",
        scope_id=SUB,
    )
    await repo.add(priv)
    manager = MagicMock()
    manager.delete = AsyncMock(return_value=None)
    manager.disconnect = AsyncMock(return_value=None)
    manager.renew_connection = AsyncMock(return_value=None)
    app = build(repo)
    app.dependency_overrides[get_connection_manager] = lambda: manager
    base = f"/api/v1/connections/{priv.id}"

    # Owner deletes own personal connection -> authorized; store called with the owner key.
    r = await send(app, "DELETE", base, who(ORG_A))
    assert r.status_code == 204
    manager.delete.assert_awaited_with(f"{ORG_A}:{OID}", priv.id)

    # A non-admin colleague is denied (404, indistinguishable from missing); store not touched.
    manager.delete.reset_mock()
    r = await send(app, "DELETE", base, who(ORG_A, oid=OTHER_OID))
    assert r.status_code == 404
    manager.delete.assert_not_awaited()

    # A foreign-tenant user is denied on disconnect and renew (cross-tenant -> 404).
    assert (await send(app, "POST", base + "/disconnect", who(ORG_B))).status_code == 404
    assert (await send(app, "POST", base + "/renew", who(ORG_B), {})).status_code == 404
    manager.disconnect.assert_not_awaited()
    manager.renew_connection.assert_not_awaited()

    # An organization FinOpsAdmin may manage the owner's personal connection (owner key preserved).
    r = await send(app, "DELETE", base, who(ORG_A, "FinOpsAdmin", oid=OTHER_OID))
    assert r.status_code == 204
    manager.delete.assert_awaited_with(f"{ORG_A}:{OID}", priv.id)


@pytest.mark.asyncio
async def test_d5_shared_connection_management_is_admin_only(env: None) -> None:
    from unittest.mock import AsyncMock, MagicMock

    from cloud_recommender.api.connection_deps import get_connection_manager

    repo = InMemoryConnectionRepository()
    shared = StoredConnection(
        id="00000000-0000-0000-0000-0000000000d7",
        owner_key=f"{ORG_A}:{OID}",
        provider="azure",
        auth_method="service_principal",
        name="s",
        scope_id=SUB + "z",
        integration_config={"organization_shared": True},
    )
    await repo.add(shared)
    manager = MagicMock()
    manager.disconnect = AsyncMock(return_value=None)
    app = build(repo)
    app.dependency_overrides[get_connection_manager] = lambda: manager
    base = f"/api/v1/connections/{shared.id}"

    # A same-tenant non-admin colleague may NOT manage a shared connection.
    r = await send(app, "POST", base + "/disconnect", who(ORG_A, oid=OTHER_OID))
    assert r.status_code == 403 and code(r) == "CONNECTION_MANAGE_FORBIDDEN"
    manager.disconnect.assert_not_awaited()

    # An organization FinOpsAdmin may.
    r = await send(app, "POST", base + "/disconnect", who(ORG_A, "FinOpsAdmin", oid=OTHER_OID))
    assert r.status_code not in (401, 403, 404)
    manager.disconnect.assert_awaited()
