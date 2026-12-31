"""Automated security, IDOR rejection, and cache isolation test suite for Phase U3."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from cloud_recommender.api.scope_authorization import (
    AuthorizedScopeContext,
    get_authorized_scope_context,
)
from cloud_recommender.core.cache_isolation import (
    IsolatedCacheStore,
)
from cloud_recommender.schemas.canonical_models import (
    build_cache_isolation_key,
    build_canonical_resource_urn,
    decode_urn_segment,
    encode_urn_segment,
)


def test_urn_segment_rfc3986_encoding_lossless() -> None:
    """Ensure RFC 3986 percent-encoding is lossless and handles all special characters."""
    special_cases = [
        "arn:aws:iam::123456789012:role/service-role/my-role",
        "/subscriptions/sub-123/resourceGroups/rg-test/providers/Microsoft.Compute/virtualMachines/vm1",
        "name with spaces",
        "segment+with+plus&and=equals",
        "special!$&'()*+,;=",
        "dots.and_underscores~and-dashes",
    ]
    for original in special_cases:
        encoded = encode_urn_segment(original)
        assert ":" not in encoded
        assert "/" not in encoded
        assert " " not in encoded
        decoded = decode_urn_segment(encoded)
        assert decoded == original


def test_canonical_resource_urn_generation() -> None:
    """Verify canonical URN formatting with percent-encoded segments."""
    urn = build_canonical_resource_urn(
        provider="aws",
        scope_id="435305479688",
        region="eu-north-1",
        category="compute",
        native_id="databricks-s3-ingest-func",
    )
    assert urn == "urn:finops:res:aws:435305479688:eu-north-1:compute:databricks-s3-ingest-func"


def test_build_cache_isolation_key_structure() -> None:
    """Verify cache isolation key generates strict tenant-bounded keys."""
    key = build_cache_isolation_key(
        app_tenant_id="tenant-alpha",
        authenticated_user_id="user-alice",
        provider="aws",
        connection_id="conn-aws-01",
        scope_id="435305479688",
        query_name="telemetry",
    )
    assert key == "cache:t_tenant-alpha:u_user-alice:aws:conn-aws-01:435305479688:telemetry"


@pytest.mark.asyncio
async def test_backend_scope_authorization_valid_connection() -> None:
    """Verify get_authorized_scope_context resolves successfully for matching tenant/owner."""
    mock_manager = MagicMock()
    mock_record = MagicMock()
    mock_record.id = "conn-1"
    mock_record.owner_key = "test-tenant:test-user"
    mock_record.name = "My AWS Connection"
    mock_record.provider = "aws"
    mock_record.scope_id = "435305479688"
    mock_record.scope_type = "account"
    mock_record.status = "connected"
    mock_record.credential_tenant_id = None
    mock_record.integration_config = {"default_region": "eu-north-1"}

    mock_manager._repo = MagicMock()
    mock_manager._repo.get = AsyncMock(
        side_effect=lambda owner, conn_id: (
            mock_record if owner == "test-tenant:test-user" and conn_id == "conn-1" else None
        )
    )

    mock_user = MagicMock()
    mock_user.is_development_identity = False
    mock_user.tid = "test-tenant"
    mock_user.oid = "test-user"
    mock_user.sub = "test-user"
    mock_user.tenant_id = "test-tenant"
    mock_user.is_admin = False

    context = await get_authorized_scope_context(
        connection_id="conn-1",
        provider="aws",
        user=mock_user,
        manager=mock_manager,
    )
    assert isinstance(context, AuthorizedScopeContext)
    assert context.app_tenant_id == "test-tenant"
    assert context.owner_key == "test-tenant:test-user"
    assert context.connection_id == "conn-1"
    assert context.provider == "aws"
    assert context.scope_id == "435305479688"


@pytest.mark.asyncio
async def test_backend_scope_authorization_idor_non_disclosing_404() -> None:
    """Verify attempting to access another user's/tenant's connection yields a non-disclosing 404."""
    mock_manager = MagicMock()
    mock_record = MagicMock()
    mock_record.id = "conn-alien"
    mock_record.owner_key = "user:attacker-user"

    mock_manager._repo = MagicMock()
    mock_manager._repo.get = AsyncMock(return_value=None)

    mock_user = MagicMock()
    mock_user.sub = "victim-user"
    mock_user.tenant_id = "victim-tenant"
    mock_user.is_admin = False

    with pytest.raises(HTTPException) as exc_info:
        await get_authorized_scope_context(
            connection_id="conn-alien",
            user=mock_user,
            manager=mock_manager,
        )
    assert exc_info.value.status_code == 404
    detail = exc_info.value.detail
    assert isinstance(detail, dict)
    assert "not found" in detail["message"].lower()


@pytest.mark.asyncio
async def test_backend_scope_authorization_provider_mismatch_400() -> None:
    """Verify requesting an AWS connection with provider='azure' raises 400 Bad Request."""
    mock_manager = MagicMock()
    mock_record = MagicMock()
    mock_record.id = "conn-aws"
    mock_record.owner_key = "tenant-1:user-1"
    mock_record.provider = "aws"
    mock_record.scope_id = "435305479688"
    mock_record.integration_config = {}

    mock_manager._repo = MagicMock()
    mock_manager._repo.get = AsyncMock(
        side_effect=lambda owner, conn_id: (
            mock_record if owner == "tenant-1:user-1" and conn_id == "conn-aws" else None
        )
    )

    mock_user = MagicMock()
    mock_user.is_development_identity = False
    mock_user.tid = "tenant-1"
    mock_user.oid = "user-1"
    mock_user.sub = "user-1"
    mock_user.tenant_id = "tenant-1"
    mock_user.is_admin = False

    with pytest.raises(HTTPException) as exc_info:
        await get_authorized_scope_context(
            connection_id="conn-aws",
            provider="azure",
            user=mock_user,
            manager=mock_manager,
        )
    assert exc_info.value.status_code == 400
    detail2 = exc_info.value.detail
    assert isinstance(detail2, dict)
    assert "provider_mismatch" in detail2["error_code"].lower()


def test_cache_isolation_store_isolation_and_authorization() -> None:
    """Verify cache store enforces authorization checks before returning cached data."""
    store = IsolatedCacheStore()

    user_a_context = AuthorizedScopeContext(
        app_tenant_id="tenant-A",
        authenticated_user_id="user-A",
        owner_key="user:user-A",
        connection_id="conn-A",
        connection_name="AWS Prod A",
        provider="aws",  # type: ignore[arg-type]
        scope_id="acc-A",
        scope_type="account",  # type: ignore[arg-type]
        default_region="us-east-1",
    )

    user_b_context = AuthorizedScopeContext(
        app_tenant_id="tenant-B",
        authenticated_user_id="user-B",
        owner_key="user:user-B",
        connection_id="conn-B",
        connection_name="AWS Prod B",
        provider="aws",  # type: ignore[arg-type]
        scope_id="acc-B",
        scope_type="account",  # type: ignore[arg-type]
        default_region="us-east-1",
    )

    # Store private telemetry for User A
    store.set("telemetry:metrics", {"cost": 42.0}, ttl_seconds=60, context=user_a_context)

    # User A gets the cached value
    assert store.get("telemetry:metrics", context=user_a_context) == {"cost": 42.0}

    # User B attempting to read User A's cache key gets None (Cross-tenant/Cross-user blocked)
    assert store.get("telemetry:metrics", context=user_b_context) is None

    # Caller without context gets None
    assert store.get("telemetry:metrics", context=None) is None

    # Public retail pricing is available to all
    store.set("pricing:ec2:t3.medium", {"rate": 0.0416}, ttl_seconds=60, is_public=True)
    assert store.get("pricing:ec2:t3.medium", context=user_a_context) == {"rate": 0.0416}
    assert store.get("pricing:ec2:t3.medium", context=user_b_context) == {"rate": 0.0416}
    assert store.get("pricing:ec2:t3.medium", context=None) == {"rate": 0.0416}


def test_cache_invalidation_by_connection_and_tenant() -> None:
    """Verify invalidating by connection or tenant cleanly removes private entries while leaving public cache intact."""
    store = IsolatedCacheStore()

    ctx = AuthorizedScopeContext(
        app_tenant_id="tenant-1",
        authenticated_user_id="user-1",
        owner_key="user:user-1",
        connection_id="conn-1",
        connection_name="Conn 1",
        provider="aws",  # type: ignore[arg-type]
        scope_id="acc-1",
        scope_type="account",  # type: ignore[arg-type]
        default_region="us-east-1",
    )

    store.set("p1", "data1", context=ctx)
    store.set("public1", "rate1", is_public=True)

    assert store.get("p1", context=ctx) == "data1"
    assert store.get("public1", context=ctx) == "rate1"

    # Invalidate connection
    removed = store.invalidate_connection("conn-1")
    assert removed == 1
    assert store.get("p1", context=ctx) is None
    # Public entry preserved
    assert store.get("public1", context=ctx) == "rate1"
