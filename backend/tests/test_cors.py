"""Unit and integration tests for FastAPI CORS policy and origin verification."""

import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from httpx import ASGITransport, AsyncClient

from cloud_recommender.core.config import Settings
from cloud_recommender.main import create_app

FABRIC_HOSTING_ORIGIN = "https://true-holly-e4e36b6da6-northcentralus.webapp.fabricapps.net"
FABRIC_PORTAL_ORIGIN = "https://app.fabric.microsoft.com"
LOCAL_DEV_ORIGIN_3000 = "http://localhost:3000"
LOCAL_DEV_ORIGIN_5173 = "http://localhost:5173"
DISALLOWED_ORIGIN = "https://malicious-attacker.com"


@pytest.fixture
def default_app() -> FastAPI:
    """Create FastAPI application with default production-ready CORS origin list."""
    s = Settings(catalog_offline_mode=True)
    return create_app(settings=s)


def test_cors_origins_env_string_parsing() -> None:
    """Verify comma-separated CORS_ORIGINS string is parsed and stripped into clean list."""
    s = Settings(
        cors_origins="https://portal.fabric.microsoft.com, https://my-custom-app.com , http://localhost:8080"  # type: ignore[arg-type]
    )
    assert s.cors_origins == [
        "https://portal.fabric.microsoft.com",
        "https://my-custom-app.com",
        "http://localhost:8080",
    ]


def test_cors_origins_default_list() -> None:
    """Verify default origin list contains required local dev and Fabric cloud origins."""
    s = Settings()
    assert LOCAL_DEV_ORIGIN_3000 in s.cors_origins
    assert LOCAL_DEV_ORIGIN_5173 in s.cors_origins
    assert FABRIC_PORTAL_ORIGIN in s.cors_origins
    assert FABRIC_HOSTING_ORIGIN in s.cors_origins
    assert "*" not in s.cors_origins


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "allowed_origin",
    [
        LOCAL_DEV_ORIGIN_3000,
        LOCAL_DEV_ORIGIN_5173,
        FABRIC_PORTAL_ORIGIN,
        FABRIC_HOSTING_ORIGIN,
    ],
)
async def test_cors_allowed_origins_preflight(default_app: FastAPI, allowed_origin: str) -> None:
    """Verify OPTIONS preflight request from allowed origins receives CORS headers."""
    transport = ASGITransport(app=default_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.options(
            "/api/v1/health",
            headers={
                "Origin": allowed_origin,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == allowed_origin
    assert "GET" in response.headers.get("access-control-allow-methods", "")


@pytest.mark.asyncio
async def test_cors_rejected_origin_preflight(default_app: FastAPI) -> None:
    """Verify disallowed origins do not receive access-control-allow-origin in preflight."""
    transport = ASGITransport(app=default_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.options(
            "/api/v1/health",
            headers={
                "Origin": DISALLOWED_ORIGIN,
                "Access-Control-Request-Method": "GET",
            },
        )

    # Starlette CORS middleware omits access-control-allow-origin for unauthorized origins
    assert "access-control-allow-origin" not in response.headers


@pytest.mark.asyncio
async def test_cors_rejected_origin_simple_request(default_app: FastAPI) -> None:
    """Verify disallowed origins do not receive access-control-allow-origin on simple requests."""
    transport = ASGITransport(app=default_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(
            "/api/v1/health",
            headers={"Origin": DISALLOWED_ORIGIN},
        )

    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


# ---------------------------------------------------------------------------
# R13.1 CORS PUT method hotfix regression tests
# ---------------------------------------------------------------------------

PRODUCTION_ORIGIN = FABRIC_HOSTING_ORIGIN

_PROD_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
_PROD_HEADERS = ["Authorization", "Content-Type", "Accept", "X-CSRF-Token"]


@pytest.fixture
def production_app() -> FastAPI:
    """Minimal app with the same CORS config that create_app applies in production mode."""
    app = FastAPI()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[PRODUCTION_ORIGIN],
        allow_credentials=True,
        allow_methods=_PROD_METHODS,
        allow_headers=_PROD_HEADERS,
    )

    @app.get("/api/v1/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.put("/api/v1/databricks/connections/{connection_id}/credentials")
    async def update_credentials(connection_id: str) -> dict[str, str]:
        return {"connection_id": connection_id}

    return app


def test_production_cors_method_list_includes_put() -> None:
    """The production allow_methods list in main.py includes PUT."""
    import inspect

    from cloud_recommender import main as main_mod

    source = inspect.getsource(main_mod.create_app)
    assert '"PUT"' in source, "PUT must appear in the production allow_methods list"


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "PATCH", "DELETE"])
async def test_production_cors_allows_all_api_methods(production_app: FastAPI, method: str) -> None:
    """All HTTP methods used by API routes pass CORS preflight in production mode."""
    transport = ASGITransport(app=production_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.options(
            "/api/v1/databricks/connections/test-id/credentials",
            headers={
                "Origin": PRODUCTION_ORIGIN,
                "Access-Control-Request-Method": method,
                "Access-Control-Request-Headers": "content-type,x-csrf-token",
            },
        )

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == PRODUCTION_ORIGIN
    allowed = response.headers.get("access-control-allow-methods", "")
    assert method in allowed


@pytest.mark.asyncio
async def test_production_cors_accepts_csrf_and_content_type_headers(
    production_app: FastAPI,
) -> None:
    """X-CSRF-Token and Content-Type headers pass CORS preflight in production mode."""
    transport = ASGITransport(app=production_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.options(
            "/api/v1/databricks/connections/test-id/credentials",
            headers={
                "Origin": PRODUCTION_ORIGIN,
                "Access-Control-Request-Method": "PUT",
                "Access-Control-Request-Headers": "content-type,x-csrf-token,authorization",
            },
        )

    assert response.status_code == 200
    allowed_headers = response.headers.get("access-control-allow-headers", "").lower()
    assert "content-type" in allowed_headers
    assert "x-csrf-token" in allowed_headers
    assert "authorization" in allowed_headers


@pytest.mark.asyncio
async def test_production_cors_rejects_unauthorized_origin(production_app: FastAPI) -> None:
    """Unauthorized origins receive no CORS headers even for PUT preflight."""
    transport = ASGITransport(app=production_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.options(
            "/api/v1/databricks/connections/test-id/credentials",
            headers={
                "Origin": DISALLOWED_ORIGIN,
                "Access-Control-Request-Method": "PUT",
            },
        )

    assert "access-control-allow-origin" not in response.headers


@pytest.mark.asyncio
async def test_production_cors_rejects_unsupported_method(production_app: FastAPI) -> None:
    """HTTP methods not used by the API are rejected in production CORS preflight."""
    transport = ASGITransport(app=production_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.options(
            "/api/v1/health",
            headers={
                "Origin": PRODUCTION_ORIGIN,
                "Access-Control-Request-Method": "TRACE",
            },
        )

    allowed = response.headers.get("access-control-allow-methods", "")
    assert "TRACE" not in allowed
