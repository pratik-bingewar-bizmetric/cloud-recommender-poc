"""U6.8 — Unified Multi-Cloud AI Intelligence tests (mocked Groq; zero live calls)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from cloud_recommender.core.config import Settings
from cloud_recommender.main import create_app
from cloud_recommender.schemas.aws_ai_recommendations import GroqReadiness
from cloud_recommender.services.ai.unified_ai_intelligence_service import (
    UnifiedAiAnalysisRequest,
    UnifiedAiIntelligenceService,
    UnifiedAiOutputPayload,
    UnifiedAiRecommendationItem,
)


@dataclass
class _FakeGroqResult:
    payload: UnifiedAiOutputPayload
    model: str = "openai/gpt-oss-120b"
    prompt_tokens: int = 410
    completion_tokens: int = 220
    total_tokens: int = 630
    latency_ms: int = 850
    used_fallback_model: bool = False


class _FakeGroqClient:
    def __init__(self) -> None:
        self.calls = 0

    def readiness(self) -> GroqReadiness:
        return GroqReadiness(
            enabled=True,
            key_configured=True,
            model="openai/gpt-oss-120b",
            fallback_model="llama-3.3-70b-versatile",
            ready=True,
            blocking_reasons=[],
            generations_remaining_this_hour=10,
        )

    async def complete_structured(self, **_kwargs: Any) -> Any:
        self.calls += 1
        return _FakeGroqResult(
            payload=UnifiedAiOutputPayload(
                recommendations=[
                    UnifiedAiRecommendationItem(
                        recommendation_id="rec-1",
                        title="Enable warehouse auto-stop",
                        priority="high",
                        confidence="high",
                        executive_summary="Set auto-stop to 5 minutes.",
                        evidence_references=["wh:05ed10a52697a344"],
                        implementation_steps=["Update warehouse auto_stop_mins=5."],
                        risk="low",
                        estimated_monthly_savings_usd=None,
                        is_hypothesis=False,  # Service must force True
                    ),
                    # Duplicate ID must be deduplicated
                    UnifiedAiRecommendationItem(
                        recommendation_id="rec-1",
                        title="Duplicate",
                        priority="low",
                        confidence="low",
                        executive_summary="Duplicate",
                        evidence_references=[],
                        implementation_steps=[],
                        risk="low",
                    ),
                ]
            )
        )


@pytest.mark.asyncio
async def test_unified_ai_approval_cache_dedup_and_isolation() -> None:
    fake = _FakeGroqClient()
    svc = UnifiedAiIntelligenceService(
        settings=Settings(groq_enabled=True, groq_api_key="test-key"),  # type: ignore[arg-type]
        groq_client=fake,  # type: ignore[arg-type]
        max_calls_per_hour=2,
    )

    # 1. Unapproved request never calls Groq
    unapproved = await svc.analyze(
        UnifiedAiAnalysisRequest(
            tenant_id="tenant-a",
            provider="databricks",
            connection_id="databricks-azure-dev",
            workspace_id="642006393507276",
            domain="dbu_optimization",
            evidence={"warehouse_id": "05ed10a52697a344", "secret": "Bearer ghp_123456"},
            approved=False,
        )
    )
    assert unapproved.status == "APPROVAL_REQUIRED"
    assert fake.calls == 0

    # 2. Approved request calls Groq once, deduplicates recs, enforces is_hypothesis=True
    ok = await svc.analyze(
        UnifiedAiAnalysisRequest(
            tenant_id="tenant-a",
            provider="databricks",
            connection_id="databricks-azure-dev",
            workspace_id="642006393507276",
            domain="dbu_optimization",
            evidence={"warehouse_id": "05ed10a52697a344", "secret": "Bearer ghp_123456"},
            approved=True,
        )
    )
    assert ok.status == "READY"
    assert fake.calls == 1
    assert len(ok.recommendations) == 1
    assert ok.recommendations[0].is_hypothesis is True
    assert ok.groq_usage.separated_from_cloud_workload_tokens is True
    assert ok.groq_usage.total_tokens == 630

    # 3. Same fingerprint returns CACHED with 0 new Groq calls & NULL tokens
    cached = await svc.analyze(
        UnifiedAiAnalysisRequest(
            tenant_id="tenant-a",
            provider="databricks",
            connection_id="databricks-azure-dev",
            workspace_id="642006393507276",
            domain="dbu_optimization",
            evidence={"warehouse_id": "05ed10a52697a344", "secret": "Bearer ghp_123456"},
            approved=True,
        )
    )
    assert cached.status == "CACHED"
    assert cached.cache_hit is True
    assert cached.groq_usage.total_tokens is None
    assert fake.calls == 1

    # 4. Tenant isolation: tenant-b cannot see tenant-a history
    assert svc.list_history(tenant_id="tenant-b") == []
    assert len(svc.list_history(tenant_id="tenant-a")) == 1


@pytest.mark.asyncio
async def test_unified_ai_api_requires_explicit_approval() -> None:
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.post(
            "/api/v1/workload-optimization/ai-intelligence/analyze",
            json={
                "provider": "aws",
                "connection_id": "061000b0-3641-4fb7-a3e7-5b26cb9fcdae",
                "domain": "token_economics",
                "evidence": {"spend_usd": "67.956745"},
                "approved": False,
            },
        )
        assert res.status_code == 200
        assert res.json()["status"] == "APPROVAL_REQUIRED"
