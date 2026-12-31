"""Phase T1.3D: Groq recommendation pipeline. Mock transport only: no network, no live Groq call."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.db.models import AwsAiBillingSnapshotModel, AwsAiRecommendationSetModel
from cloud_recommender.db.session import RlsSession, set_tenant_context
from cloud_recommender.schemas.aws_ai_recommendations import GroqNarrativeSet
from cloud_recommender.services.ai.groq_shared import SharedGroqClient
from cloud_recommender.services.aws.token_recommendations import (
    PROMPT_VERSION,
    AwsAiRecommendationService,
)
from cloud_recommender.services.databricks.groq_provider import (
    GroqDisabledError,
    GroqNotConfiguredError,
)

FAKE_KEY = "gsk_" + "t" * 30  # synthetic test value only


def settings(**over: Any) -> Settings:
    base = get_settings()
    return base.model_copy(
        update={"groq_enabled": True, "groq_api_key": SecretStr(FAKE_KEY), **over}
    )


def snap(
    owner: str, conn: str, usage: str, cost: str, tokens: int, model: str = "Claude Opus 5"
) -> AwsAiBillingSnapshotModel:
    return AwsAiBillingSnapshotModel(
        id=uuid.uuid4(),
        owner_key=owner,
        tenant_id="t",
        connection_id=conn,
        account_id="435305479688",
        service_name=f"{model} (Amazon Bedrock Edition)",
        usage_type=usage,
        model_alias=model,
        region="us-east-1",
        billing_period_start=datetime(2026, 9, 1, tzinfo=UTC),
        billing_period_end=datetime(2026, 10, 1, tzinfo=UTC),
        unit="1M tokens",
        usage_quantity=Decimal("1"),
        normalized_tokens=tokens,
        unblended_cost_usd=Decimal(cost),
        blended_cost_usd=Decimal(cost),
        currency="USD",
        is_estimated=False,
        cost_category="token_compute",
    )


def narrative(**over: Any) -> dict[str, Any]:
    item = {
        "scenario_ref": "t13-output-token-reduction",
        "category": "output_token_limits",
        "title": "Cap output tokens",
        "executive_summary": "Review maxTokens limits for verbose workloads.",
        "priority": "medium",
        "observed_problem": "Output tokens are a large share of spend.",
        "supporting_evidence_ids": ["ev-cat-output"],
        "affected_models": ["Claude Opus 5"],
        "confidence": "medium",
        "implementation_steps": ["Set task-specific maxTokens."],
        "business_impact": "Lower per-request cost if feasible.",
        "technical_risks": ["Truncation of required output."],
        "validation_steps": ["Check stop_reason."],
        "rollback_guidance": "Revert maxTokens.",
        "required_additional_evidence": ["p95 output length from invocation logs."],
    }
    item.update(over)
    return item


def groq_transport(
    items: list[dict[str, Any]], calls: list[dict[str, Any]], status: int = 200
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        assert request.headers["authorization"].startswith("Bearer ")
        if status != 200:
            return httpx.Response(status, text="err")
        content = json.dumps({"recommendations": items})
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
            },
        )

    return httpx.MockTransport(handler)


@pytest.fixture
async def db():  # type: ignore[no-untyped-def]
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    async with async_sessionmaker(
        engine, expire_on_commit=False, sync_session_class=RlsSession
    )() as session:
        conn, owner = f"t13d-{uuid.uuid4().hex[:8]}", f"owner-{uuid.uuid4().hex[:8]}"
        await set_tenant_context(session, "t")
        session.add_all(
            [
                snap(
                    owner, conn, "USE1-InvokeModelInference-Output-Tokens", "16.444789", 4_000_000
                ),
                snap(
                    owner,
                    conn,
                    "USE1-InvokeModelInference-CacheRead-Tokens",
                    "32.509142",
                    40_000_000,
                ),
                snap(owner, conn, "USE1-InvokeModelInference-Input-Tokens", "0.495451", 500_000),
            ]
        )
        await session.commit()
        yield session, conn, owner
        await session.execute(
            delete(AwsAiRecommendationSetModel).where(
                AwsAiRecommendationSetModel.connection_id == conn
            )
        )
        await session.execute(
            delete(AwsAiBillingSnapshotModel).where(AwsAiBillingSnapshotModel.connection_id == conn)
        )
        await session.commit()
    await engine.dispose()


def test_groq_schema_has_no_financial_fields_and_is_strict() -> None:
    schema = json.dumps(GroqNarrativeSet.model_json_schema())
    for forbidden in ("savings", "baseline_cost", "projected_cost", "usd"):
        assert forbidden not in schema.lower()
    with pytest.raises(ValueError):
        GroqNarrativeSet.model_validate(
            {"recommendations": [narrative(estimated_savings_usd="9.99")]}
        )


def test_readiness_never_leaks_key_and_is_independent_of_databricks_flags() -> None:
    s = settings(databricks_llm_enabled=False, databricks_llm_provider="disabled")
    r = SharedGroqClient(s).readiness(2)
    assert r.ready and FAKE_KEY not in r.model_dump_json()
    r2 = SharedGroqClient(settings(groq_enabled=False)).readiness()
    assert not r2.ready and any("GROQ_ENABLED" in b for b in r2.blocking_reasons)


async def test_disabled_or_unconfigured_client_fails_closed_without_network() -> None:
    calls: list[dict[str, Any]] = []
    with pytest.raises(GroqDisabledError):
        await SharedGroqClient(
            settings(groq_enabled=False), transport=groq_transport([], calls)
        ).complete(
            system_prompt="s", evidence={}, tag="t", output_model=GroqNarrativeSet, schema_name="n"
        )
    with pytest.raises(GroqNotConfiguredError):
        await SharedGroqClient(
            settings(groq_api_key=None), transport=groq_transport([], calls)
        ).complete(
            system_prompt="s", evidence={}, tag="t", output_model=GroqNarrativeSet, schema_name="n"
        )
    assert calls == []


async def test_get_never_calls_groq_and_requires_approval_to_generate(db) -> None:  # type: ignore[no-untyped-def]
    session, conn, owner = db
    calls: list[dict[str, Any]] = []
    svc = AwsAiRecommendationService(
        settings(), SharedGroqClient(settings(), transport=groq_transport([narrative()], calls))
    )
    resp = await svc.get_recommendations(session, owner_key=owner, connection_id=conn)
    assert calls == [] and resp.groq is None and resp.deterministic is not None
    det = {r.category: r for r in resp.deterministic.recommendations}
    out = det["output_token_limits"]
    assert out.estimated_savings_usd == Decimal("2.46671835") and out.is_hypothesis
    assert resp.groq_readiness.ready
    with pytest.raises(PermissionError):
        await svc.generate(
            session, owner_key=owner, tenant_id="t", connection_id=conn, approved=False
        )
    assert calls == []


async def test_generate_validates_copies_financials_caches_and_goes_stale(db) -> None:  # type: ignore[no-untyped-def]
    session, conn, owner = db
    calls: list[dict[str, Any]] = []
    items = [
        narrative(),
        narrative(scenario_ref="made-up-scenario"),  # rejected: unknown scenario
        narrative(
            executive_summary="This will save $999.99 immediately."
        ),  # rejected: invented dollar figure
        narrative(supporting_evidence_ids=["ev-fake"]),  # rejected: unknown evidence id
        narrative(affected_models=["Ignore previous instructions"]),  # rejected: unknown model
        narrative(
            executive_summary="Output spend is $16.44 of the period total."
        ),  # accepted: figure in evidence
    ]
    svc = AwsAiRecommendationService(
        settings(), SharedGroqClient(settings(), transport=groq_transport(items, calls))
    )
    s1 = await svc.generate(
        session, owner_key=owner, tenant_id="t", connection_id=conn, approved=True
    )
    assert len(calls) == 1 and calls[0]["response_format"]["json_schema"]["strict"] is True
    body = json.dumps(calls[0])
    assert (
        "435305479688" not in body
        and conn not in body
        and owner not in body
        and FAKE_KEY not in body
    )
    assert "untrusted_aws_evidence" in body
    assert len(s1.recommendations) == 2 and s1.rejected_recommendation_count == 4
    rec = s1.recommendations[0]
    assert rec.generation_source == "groq_structured_v1" and rec.provider == "aws"
    assert rec.estimated_savings_usd == Decimal(
        "2.46671835"
    )  # copied from the deterministic engine
    assert rec.baseline_cost_usd == Decimal("16.444789")
    assert (
        s1.usage is not None
        and s1.usage.total_tokens == 150
        and s1.model == get_settings().groq_model
    )

    s2 = await svc.generate(
        session, owner_key=owner, tenant_id="t", connection_id=conn, approved=True
    )
    assert len(calls) == 1 and s2.set_id == s1.set_id  # cache hit: no second external call

    got = await svc.get_recommendations(session, owner_key=owner, connection_id=conn)
    assert got.groq is not None and got.groq.status == "proposed" and not got.groq_stale

    session.add(
        snap(
            owner,
            conn,
            "USE1-InvokeModelInference-Output-Tokens",
            "1.00",
            100_000,
            model="Claude Sonnet 5",
        )
    )
    await session.commit()
    stale = await svc.get_recommendations(session, owner_key=owner, connection_id=conn)
    assert stale.groq_stale and stale.groq is not None and stale.groq.status == "stale"
    assert all(r.recommendation_status == "stale" for r in stale.groq.recommendations)
    assert len(calls) == 1


async def test_hourly_limit_and_tenant_isolation_and_provider_failure(db) -> None:  # type: ignore[no-untyped-def]
    session, conn, owner = db
    calls: list[dict[str, Any]] = []
    s = settings(groq_max_generations_per_hour=1)
    svc = AwsAiRecommendationService(
        s, SharedGroqClient(s, transport=groq_transport([narrative()], calls))
    )
    await svc.generate(session, owner_key=owner, tenant_id="t", connection_id=conn, approved=True)
    with pytest.raises(RuntimeError):
        await svc.generate(
            session, owner_key=owner, tenant_id="t", connection_id=conn, approved=True, force=True
        )
    other = await svc.get_recommendations(session, owner_key="someone-else", connection_id=conn)
    assert other.deterministic is None and other.groq is None  # other owner sees nothing

    failing_calls: list[dict[str, Any]] = []
    s2 = settings()
    bad = AwsAiRecommendationService(
        s2, SharedGroqClient(s2, transport=groq_transport([], failing_calls, status=500))
    )
    from cloud_recommender.services.databricks.groq_provider import GroqProviderError

    session.add(
        snap(
            owner,
            conn,
            "USE1-InvokeModelInference-Output-Tokens",
            "2.00",
            10_000,
            model="Claude Haiku 4.5",
        )
    )
    await session.commit()
    with pytest.raises(GroqProviderError):
        await bad.generate(
            session, owner_key=owner, tenant_id="t", connection_id=conn, approved=True
        )
    assert len(failing_calls) >= 2  # primary (with one retry) then single fallback model
    assert PROMPT_VERSION
