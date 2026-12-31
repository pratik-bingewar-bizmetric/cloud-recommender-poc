"""Route authorization policy sweep (Phase 05.8-H.1 reviewed classification).

Guards against newly introduced routes that bypass authentication or the operation policy. The
reviewed, purpose-based classification lives in ``route_authorization_classification.py``. The
sweep inspects the live route table / OpenAPI schema of the real application and checks, for
EVERY operation:

0. It is classified (deny-by-default review gate): an unclassified route fails the suite.
1. No token -> 401, except the public categories (health, catalog, login endpoints, OAuth
   callback), which are excluded from the protected routers by design.
2. A scoped user without roles: operations classified "U" are authorized; every other protected
   non-GET operation -> 403 INSUFFICIENT_PERMISSIONS (FinOpsAdmin required).
3. A daemon (application-only) token: 403 for everything except the frozen daemon list.

Probes use an invalid (non-object) JSON body so body-bearing operations stop at request
validation (422), and user operations without a body run against stubbed services and an
in-memory/mocked persistence layer, so no handler reaches a cloud, Databricks or real database.
"""

import importlib
import re
from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from route_authorization_classification import (  # type: ignore[import-not-found]
    CATEGORIES,
    PUBLIC_CATEGORIES,
    ROUTE_CLASSIFICATION,
    USER_CATEGORIES,
)
from security_fixtures import (  # type: ignore[import-not-found]
    APPROVED_CLIENT_ID,
    AUDIENCE,
    TENANT_ID,
    build_app,
    make_token,
    new_rsa_key,
)

from cloud_recommender.api.connection_deps import get_connection_repository
from cloud_recommender.api.routes.databricks import get_workspace_service
from cloud_recommender.api.routes.finops import get_billing_service, get_finops_service
from cloud_recommender.api.routes.pricing import get_pricing_engine
from cloud_recommender.core.auth import (
    DAEMON_ALLOWED_ENDPOINTS,
    ROLE_FINOPS_DAEMON,
    USER_NON_GET_ENDPOINTS,
    enforce_route_policy,
)
from cloud_recommender.core.config import Settings
from cloud_recommender.db.repositories.connection_repo import InMemoryConnectionRepository
from cloud_recommender.db.session import get_db_session

# Deliberately public operations (derived from the reviewed classification).
PUBLIC_OPERATIONS = frozenset(
    op for op, (category, _) in ROUTE_CLASSIFICATION.items() if category in PUBLIC_CATEGORIES
)
# The only public operations that accept a state-changing method: credential-submission login
# endpoints that create a session. Adding to this set requires a conscious security review.
PUBLIC_NON_GET_OPERATIONS = frozenset(
    {
        ("POST", "/api/v1/auth/connect"),
        ("POST", "/api/v1/auth/login"),
    }
)
# Non-GET operations open to any authenticated user (runtime class U).
USER_NON_GET_OPERATIONS = frozenset(
    op for op, (_, runtime) in ROUTE_CLASSIFICATION.items() if runtime == "U" and op[0] != "GET"
)
# Restricted (FinOpsAdmin) operations: every protected non-GET operation not in the user class.
RESTRICTED_OPERATIONS = frozenset(
    op for op, (_, runtime) in ROUTE_CLASSIFICATION.items() if runtime == "R"
)

# Operations an application-only (daemon) token may call: read-only organization status.
DAEMON_OPERATIONS = frozenset(
    {
        ("GET", "/api/v1/databricks/connections"),
        ("GET", "/api/v1/databricks/connections/{connection_id}/health"),
        ("GET", "/api/v1/finops/ingestion/status"),
        ("GET", "/api/v1/finops/ingestion/runs"),
    }
)

ROUTE_MODULES = (
    "access_requests analysis architecture auth aws azure_live catalog configuration connections "
    "databricks finops gcp health ingestion inventory microsoft_auth monitoring notifications "
    "pricing refresh workload_optimization"
).split()


def policy_settings() -> Settings:
    # Non-production so that /openapi.json is served for enumeration; the authorization policy
    # itself is environment independent.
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
def key_pair() -> Any:
    return new_rsa_key()


@pytest.fixture
def app(key_pair: Any) -> FastAPI:
    return build_app(policy_settings(), key_pair[1])  # type: ignore[no-any-return]


def _mock_db() -> Any:
    db = AsyncMock()
    result = MagicMock()
    result.scalars.return_value.first.return_value = None
    result.scalars.return_value.all.return_value = []
    result.scalar_one_or_none.return_value = None
    db.execute.return_value = result
    db.add = MagicMock()
    return db


def stub_services(app: FastAPI) -> None:
    """Stub the services/persistence behind user operations that have no request body."""
    stub = MagicMock()
    stub.test_connection = AsyncMock(return_value={})
    stub.get_or_discover_workspace = AsyncMock(return_value={})
    app.dependency_overrides[get_workspace_service] = lambda: stub
    app.dependency_overrides[get_billing_service] = lambda: MagicMock()
    app.dependency_overrides[get_finops_service] = lambda: MagicMock()
    app.dependency_overrides[get_pricing_engine] = lambda: MagicMock()
    repo = InMemoryConnectionRepository()
    app.dependency_overrides[get_connection_repository] = lambda: repo

    async def fake_db() -> AsyncGenerator[Any, None]:
        yield _mock_db()

    app.dependency_overrides[get_db_session] = fake_db


def concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "x", path)


def registered_operations(app: FastAPI) -> set[tuple[str, str]]:
    """Every HTTP operation actually registered (including routes hidden from OpenAPI)."""
    from fastapi.routing import _IncludedRouter

    ops: set[tuple[str, str]] = set()

    def add(path: str, methods: set[str]) -> None:
        for method in set(methods) - {"HEAD", "OPTIONS"}:
            ops.add((method, path))

    for route in app.routes:
        if isinstance(route, _IncludedRouter):
            for ctx in route.effective_route_contexts():
                if isinstance(ctx.original_route, APIRoute):
                    add(ctx.path_format or ctx.path, ctx.methods)
        elif isinstance(route, APIRoute):
            add(route.path, route.methods)  # type: ignore[arg-type]
    return ops


async def operations(client: AsyncClient) -> list[tuple[str, str]]:
    spec = (await client.get("/openapi.json")).json()
    return [
        (method.upper(), path)
        for path, item in spec["paths"].items()
        for method in item
        if method in {"get", "post", "put", "patch", "delete"}
    ]


async def find_unauthenticated(app: FastAPI) -> list[tuple[str, str]]:
    """Operations answering a tokenless request with anything but 401 (excluding public ones)."""
    offenders: list[tuple[str, str]] = []
    transport = ASGITransport(app=app)
    with patch(
        "cloud_recommender.api.routes.health.check_db_health",
        new=AsyncMock(return_value={"status": "connected"}),
    ):
        async with AsyncClient(transport=transport, base_url="http://t") as client:
            for method, path in await operations(client):
                if (method, path) in PUBLIC_OPERATIONS:
                    continue
                response = await client.request(method, concrete(path), content="[]")
                if response.status_code != 401:
                    offenders.append((method, path))
    return offenders


def test_every_registered_route_is_classified(app: FastAPI) -> None:
    """Deny-by-default review gate: no unclassified, stale or mis-categorized entries."""
    actual = registered_operations(app)
    unclassified = sorted(actual - set(ROUTE_CLASSIFICATION))
    stale = sorted(set(ROUTE_CLASSIFICATION) - actual)
    assert unclassified == [], f"unreviewed routes (classify them): {unclassified}"
    assert stale == [], f"stale classification entries: {stale}"
    for op, (category, runtime) in ROUTE_CLASSIFICATION.items():
        assert category in CATEGORIES, op
        assert runtime in {"P", "U", "R"}, op
        if category in PUBLIC_CATEGORIES:
            assert runtime == "P", op
        elif category in USER_CATEGORIES:
            assert runtime == "U", op
        elif category == "customer_administrator":
            assert runtime == "R" and op[0] != "GET", op
        elif category == "credential_management":
            assert runtime in {"U", "R"} and op[0] != "GET", op
        else:  # internal_service_only must not be reachable by users over HTTP
            raise AssertionError(f"no HTTP route may be internal_service_only: {op}")
        if op[0] == "GET" and runtime != "P":
            assert runtime == "U", op  # every protected GET is a user read


def test_public_operations_are_exactly_the_reviewed_set() -> None:
    assert {op for op in PUBLIC_OPERATIONS if op[0] != "GET"} == PUBLIC_NON_GET_OPERATIONS
    assert ("GET", "/api/v1/auth/microsoft/callback") in PUBLIC_OPERATIONS
    assert all(
        path.startswith(("/health", "/api/v1/health", "/api/v1/catalog", "/api/v1/auth"))
        or path == "/"
        for _, path in PUBLIC_OPERATIONS
    )


@pytest.mark.asyncio
async def test_every_operation_requires_authentication_except_public_allow_list(
    app: FastAPI,
) -> None:
    stub_services(app)
    assert await find_unauthenticated(app) == []


@pytest.mark.asyncio
async def test_frozen_classification_covers_every_operation_exactly(app: FastAPI) -> None:
    """Every non-GET operation is public-login, user or restricted; no stale or duplicates."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        actual = set(await operations(client))
    non_get = {op for op in actual if op[0] != "GET"}
    assert USER_NON_GET_OPERATIONS.isdisjoint(RESTRICTED_OPERATIONS)
    assert non_get == USER_NON_GET_OPERATIONS | RESTRICTED_OPERATIONS | PUBLIC_NON_GET_OPERATIONS
    assert PUBLIC_OPERATIONS <= actual
    assert DAEMON_OPERATIONS <= actual


@pytest.mark.asyncio
async def test_non_get_operations_follow_the_user_and_restricted_classification(
    app: FastAPI, key_pair: Any
) -> None:
    stub_services(app)
    token = make_token(key_pair[0], roles=[])  # authenticated, scoped, no roles at all
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    restricted_seen = 0
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t"
    ) as client:
        for method, path in await operations(client):
            if method == "GET" or (method, path) in PUBLIC_NON_GET_OPERATIONS:
                continue
            response = await client.request(method, concrete(path), headers=headers, content="[]")
            if (method, path) in USER_NON_GET_OPERATIONS:
                assert response.status_code not in (401, 403), (method, path)
            else:
                assert response.status_code == 403, (method, path, response.status_code)
                assert response.json()["error"]["message"]["error_code"] == (
                    "INSUFFICIENT_PERMISSIONS"
                )
                restricted_seen += 1
    assert restricted_seen == len(RESTRICTED_OPERATIONS)


@pytest.mark.asyncio
async def test_daemon_token_is_limited_to_the_designated_endpoints(
    app: FastAPI, key_pair: Any
) -> None:
    token = make_token(key_pair[0], scp="", roles=[ROLE_FINOPS_DAEMON])
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    stub_services(app)
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t"
    ) as client:
        for method, path in await operations(client):
            if (method, path) in PUBLIC_OPERATIONS or (method, path) in DAEMON_OPERATIONS:
                continue
            response = await client.request(method, concrete(path), headers=headers, content="[]")
            assert response.status_code == 403, (method, path, response.status_code)
            assert (
                response.json()["error"]["message"]["error_code"]
                == "OPERATION_NOT_PERMITTED_FOR_APPLICATION"
            )


def _endpoint_index(app: FastAPI) -> dict[tuple[str, str], str]:
    from fastapi.routing import _IncludedRouter

    index: dict[tuple[str, str], str] = {}
    for route in app.routes:
        contexts = (
            [
                (c.path_format or c.path, c.methods, c.original_route.endpoint)
                for c in route.effective_route_contexts()
                if isinstance(c.original_route, APIRoute)
            ]
            if isinstance(route, _IncludedRouter)
            else [(route.path, route.methods, route.endpoint)]
            if isinstance(route, APIRoute)
            else []
        )
        for path, methods, endpoint in contexts:
            for method in set(methods) - {"HEAD", "OPTIONS"}:  # type: ignore[arg-type]
                index[(method, path)] = f"{endpoint.__module__}.{endpoint.__qualname__}"
    return index


def test_classification_matches_application_lists(app: FastAPI) -> None:
    """The reviewed classification and the application's lists must be changed together."""
    index = _endpoint_index(app)
    expected_user = {index[op] for op in USER_NON_GET_OPERATIONS}
    expected_daemon = {index[op] for op in DAEMON_OPERATIONS}
    assert expected_user == set(USER_NON_GET_ENDPOINTS)
    assert expected_daemon == set(DAEMON_ALLOWED_ENDPOINTS)


def test_allow_list_entries_refer_to_real_endpoints_with_the_right_methods() -> None:
    """No stale entries (a renamed route must not silently gain or lose its classification)."""
    real: dict[str, set[str]] = {}
    for module_name in ROUTE_MODULES:
        module = importlib.import_module(f"cloud_recommender.api.routes.{module_name}")
        for router_name in ("router", "callback_router"):
            router = getattr(module, router_name, None)
            for route in getattr(router, "routes", []):
                methods = getattr(route, "methods", None) or set()
                endpoint = getattr(route, "endpoint", None)
                if endpoint is not None:
                    real[f"{endpoint.__module__}.{endpoint.__qualname__}"] = set(methods)
    for entry in USER_NON_GET_ENDPOINTS:
        assert entry in real, f"stale user-list entry: {entry}"
        assert real[entry] - {"GET", "HEAD", "OPTIONS"}, f"GET-only user-list entry: {entry}"
    for entry in DAEMON_ALLOWED_ENDPOINTS:
        assert entry in real, f"stale daemon-list entry: {entry}"
        assert real[entry] <= {"GET", "HEAD"}, f"daemon list must be read-only: {entry}"


@pytest.mark.asyncio
async def test_sweep_detects_a_newly_added_unprotected_route(key_pair: Any) -> None:
    """Meta-test: a route added without the router policy is reported by the sweep."""
    app = build_app(policy_settings(), key_pair[1])
    rogue = APIRouter()

    @rogue.post("/api/v1/zz-new-unprotected")
    async def rogue_endpoint() -> dict[str, str]:  # pragma: no cover - never reached by sweep
        return {"status": "executed"}

    app.include_router(rogue)
    app.openapi_schema = None  # recompute OpenAPI so the new route is visible
    assert ("POST", "/api/v1/zz-new-unprotected") in await find_unauthenticated(app)
    # ...and the classification gate rejects it as unreviewed.
    assert ("POST", "/api/v1/zz-new-unprotected") in registered_operations(app) - set(
        ROUTE_CLASSIFICATION
    )


@pytest.mark.asyncio
async def test_newly_added_protected_post_defaults_to_restricted(key_pair: Any) -> None:
    """A new non-GET route behind the standard router policy needs FinOpsAdmin by default."""
    app = build_app(policy_settings(), key_pair[1])
    new_router = APIRouter()

    @new_router.post("/zz-new-protected")
    async def new_endpoint() -> dict[str, str]:
        return {"status": "executed"}

    app.include_router(new_router, prefix="/api/v1", dependencies=[Depends(enforce_route_policy)])

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        user = {"Authorization": f"Bearer {make_token(key_pair[0], roles=[])}"}
        admin = {"Authorization": f"Bearer {make_token(key_pair[0], roles=['FinOpsAdmin'])}"}
        daemon = {
            "Authorization": f"Bearer {make_token(key_pair[0], scp='', roles=[ROLE_FINOPS_DAEMON])}"
        }
        assert (await client.post("/api/v1/zz-new-protected")).status_code == 401
        assert (await client.post("/api/v1/zz-new-protected", headers=user)).status_code == 403
        assert (await client.post("/api/v1/zz-new-protected", headers=daemon)).status_code == 403
        assert (await client.post("/api/v1/zz-new-protected", headers=admin)).status_code == 200
