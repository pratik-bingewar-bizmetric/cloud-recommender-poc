"""Phase 05.8-D.1: Authentication, Groq complete_structured & External ID Persistence regression tests."""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from pydantic import BaseModel, SecretStr

from cloud_recommender.api.routes.connections import _resolve_authoritative_external_id
from cloud_recommender.core.auth import AuthenticatedUser
from cloud_recommender.core.config import Settings
from cloud_recommender.db.repositories.connection_repo import (
    InMemoryConnectionRepository,
    StoredConnection,
)
from cloud_recommender.services.ai.groq_shared import SharedGroqClient
from cloud_recommender.services.aws.autonomous_auth import (
    generate_unique_external_id,
    resolve_platform_bootstrap_credentials,
)
from cloud_recommender.services.billing.azure_historical_service import (
    analyze_azure_spending_with_ai,
)


class _DummyAiSchema(BaseModel):
    executive_summary: str


@pytest.mark.asyncio
async def test_shared_groq_client_complete_structured_compatibility() -> None:
    """Verify SharedGroqClient.complete_structured works for all callers with zero paid calls."""

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": json.dumps({"executive_summary": "Verified OK"})}}
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )

    settings = Settings(
        groq_enabled=True,
        groq_api_key=SecretStr("gsk_synthetic_test_key_0000000000000000000000"),
        groq_model="openai/gpt-oss-120b",
        groq_fallback_model="openai/gpt-oss-20b",
    )
    client = SharedGroqClient(settings=settings, transport=httpx.MockTransport(handler))
    res = await client.complete_structured(
        system_prompt="Analyze billing",
        user_prompt="Evidence JSON",
        schema=_DummyAiSchema,
    )
    assert res.model == "openai/gpt-oss-120b"
    assert res.payload.executive_summary == "Verified OK"  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_azure_spending_ai_graceful_fallback_never_500(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify analyze_azure_spending_with_ai catches Groq errors and preserves period metadata."""
    fake_summary = SimpleNamespace(
        record_count=3,
        applied_start_month="2026-09",
        applied_end_month="2026-11",
        source_checksum="chk-1",
        currency="USD",
        total_actual_cost=120.5,
        provider_subscription_total=120.5,
        provider_service_breakdown=[],
        average_completed_monthly_cost=40.17,
        highest_month=None,
        lowest_month=None,
        forecast_metric=None,
        monthly_series=[],
        anomalies=[],
    )
    monkeypatch.setattr(
        "cloud_recommender.services.billing.azure_historical_service.get_azure_historical_summary",
        AsyncMock(return_value=fake_summary),
    )

    def failing_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="Groq temporarily unavailable")

    settings = Settings(
        groq_enabled=True,
        groq_api_key=SecretStr("gsk_synthetic_test_key_0000000000000000000000"),
        groq_model="openai/gpt-oss-120b",
        groq_fallback_model="openai/gpt-oss-20b",
    )
    monkeypatch.setattr(
        "cloud_recommender.services.billing.azure_historical_service.SharedGroqClient",
        lambda settings=None: SharedGroqClient(
            settings=settings, transport=httpx.MockTransport(failing_handler)
        ),
    )

    out = await analyze_azure_spending_with_ai(
        MagicMock(),
        owner_key="tenant-a:user-1",
        connection_id="conn-az-1",
        subscription_id="11111111-1111-1111-1111-111111111111",
        date_preset="last_3_completed",
        approved=True,
        settings=settings,
    )
    assert out.status == "DISABLED"
    assert out.applied_start_month == "2026-09"
    assert out.applied_end_month == "2026-11"
    assert "deterministic billing analytics" in (out.message or "")


def test_aws_default_region_and_bootstrap_identity_resolution() -> None:
    """Verify typed aws_default_region and explicit bootstrap source identity."""
    settings = Settings(
        aws_bootstrap_access_key_id=SecretStr("AKIASYNTHETICBOOTSTRAP"),
        aws_bootstrap_secret_access_key=SecretStr("synthetic-bootstrap-secret"),
    )
    assert settings.aws_default_region == "eu-north-1"
    ak, sk, st, mode = resolve_platform_bootstrap_credentials(settings)
    assert ak == "AKIASYNTHETICBOOTSTRAP"
    assert sk == "synthetic-bootstrap-secret"
    assert st is None
    assert mode == "iam_bootstrap_env"


@pytest.mark.asyncio
async def test_authoritative_external_id_persists_across_refresh_and_restart() -> None:
    """Verify ExternalId stays identical across draft refresh/restart and saved connection lifecycle."""
    secret = b"0123456789abcdef0123456789abcdef"
    draft_1 = generate_unique_external_id(
        "tenant-a:u1", "default", hmac_secret=secret, generation=1
    )
    draft_2 = generate_unique_external_id(
        "tenant-a:u1", "default", hmac_secret=secret, generation=1
    )
    other_tenant = generate_unique_external_id(
        "tenant-b:u2", "default", hmac_secret=secret, generation=1
    )
    assert draft_1 == draft_2
    assert draft_1 != other_tenant

    # Saved connection must always return its persisted external_id unless rotate=True
    repo = InMemoryConnectionRepository()
    cid = str(uuid.uuid4())
    await repo.add(
        StoredConnection(
            id=cid,
            owner_key="tenant-a:u1",
            provider="aws",
            auth_method="cross_account_role",
            name="AWS Cross Account",
            scope_id="123456789012",
            external_id=draft_1,
        )
    )
    from cloud_recommender.core.secret_vault import CredentialCipher, KeyRing
    from cloud_recommender.services.connections.connection_manager import ConnectionManager

    mgr = ConnectionManager(
        repo=repo,
        cipher_factory=lambda: CredentialCipher(KeyRing(active_kid="k1", keys={"k1": secret})),
        settings=Settings(),
    )
    user = AuthenticatedUser(sub="u1", oid="u1", tid="tenant-a", name="Tester")
    res_a = await _resolve_authoritative_external_id(
        user=user, settings=Settings(), manager=mgr, connection_id=cid, rotate=False
    )
    res_b = await _resolve_authoritative_external_id(
        user=user, settings=Settings(), manager=mgr, connection_id=cid, rotate=False
    )
    res_rot = await _resolve_authoritative_external_id(
        user=user, settings=Settings(), manager=mgr, connection_id=cid, rotate=True
    )
    assert res_a.external_id == draft_1
    assert res_b.external_id == draft_1
    assert res_rot.external_id != draft_1
