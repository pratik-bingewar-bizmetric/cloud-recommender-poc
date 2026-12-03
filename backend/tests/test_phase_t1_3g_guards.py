"""Phase T1.3G: server-side limits (CloudWatch budget, Groq single attempt/input cap, role gate). No network."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr

from cloud_recommender.core.auth import ROLE_FINOPS_ADMIN, AuthenticatedUser, require_roles
from cloud_recommender.core.config import get_settings
from cloud_recommender.schemas.aws_ai_recommendations import GroqNarrativeSet
from cloud_recommender.services.ai.groq_shared import SharedGroqClient
from cloud_recommender.services.aws.auth_service import AwsCredentials
from cloud_recommender.services.aws.bedrock_metrics import (
    RUNTIME_ADAPTER,
    build_retrieval_plan,
    retrieve_datapoints,
)
from cloud_recommender.services.aws.sync_approval_service import AwsBudgetGuard
from cloud_recommender.services.aws.token_recommendations import (
    estimate_groq_cost,
    estimate_input_tokens,
)
from cloud_recommender.services.databricks.groq_provider import GroqProviderError

CREDS = AwsCredentials(access_key_id="AKIAIOSFODNN7EXAMPLE", secret_access_key="x" * 40)


async def test_cloudwatch_budget_stops_pagination_and_reports_partial_not_zero() -> None:
    calls: list[int] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        calls.append(1)
        body = (
            "<GetMetricDataResponse><GetMetricDataResult><MetricDataResults><member><Id>q2</Id>"
            "<Timestamps><member>2026-09-18T00:00:00Z</member></Timestamps><Values><member>5</member></Values>"
            "</member></MetricDataResults><NextToken>more</NextToken></GetMetricDataResult></GetMetricDataResponse>"
        )
        return httpx.Response(200, text=body)

    plan = build_retrieval_plan(
        ["us-east-1"],
        datetime(2026, 9, 1, tzinfo=UTC),
        datetime(2026, 12, 3, tzinfo=UTC),
        now=datetime(2026, 12, 4, tzinfo=UTC),
    )
    guard = AwsBudgetGuard(
        max_requests=1, approved_budget_usd=Decimal("0.05"), max_metric_queries=1000
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        r = await retrieve_datapoints(
            c, CREDS, "us-east-1", RUNTIME_ADAPTER, plan, approved=True, guard=guard
        )
    assert len(calls) == 1 and guard.executed_requests == 1 and guard.executed_metric_queries == 6
    assert r.state == "partial_data" and "limit" in r.evidence.lower() and r.datapoint_count == 1
    assert guard.executed_cost == Decimal("0.00006")


def _client(status: int, calls: list[dict[str, Any]]) -> SharedGroqClient:
    s = get_settings().model_copy(
        update={"groq_enabled": True, "groq_api_key": SecretStr("gsk_" + "z" * 30)}
    )

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        return httpx.Response(status, text="boom")

    return SharedGroqClient(s, transport=httpx.MockTransport(handler))


async def test_single_attempt_means_one_request_no_retry_no_fallback() -> None:
    calls: list[dict[str, Any]] = []
    with pytest.raises(GroqProviderError):
        await _client(500, calls).complete(
            system_prompt="s",
            evidence={},
            tag="t",
            output_model=GroqNarrativeSet,
            schema_name="n",
            single_attempt=True,
        )
    assert len(calls) == 1 and calls[0]["model"] == get_settings().groq_model
    calls2: list[dict[str, Any]] = []
    with pytest.raises(GroqProviderError):
        await _client(500, calls2).complete(
            system_prompt="s", evidence={}, tag="t", output_model=GroqNarrativeSet, schema_name="n"
        )
    assert len(calls2) == 4  # default: primary x2 (one retry) + fallback x2


def test_input_cap_estimate_and_cost_estimate_are_conservative() -> None:
    assert estimate_input_tokens("x" * 300, {"a": "y" * 300}) > 200
    cost = estimate_groq_cost("openai/gpt-oss-120b", 2426, 2519)
    assert cost == Decimal("0.00258907")  # (2426*0.33 + 2519*0.71) / 1e6
    assert estimate_groq_cost("unknown-model", 1, 1) is None


async def test_chargeable_operations_require_admin_role_server_side() -> None:
    dep = require_roles(ROLE_FINOPS_ADMIN)
    reader = AuthenticatedUser(
        sub="u", oid=str(uuid.uuid4()), tid="t", roles=["Reader"], is_authenticated=True
    )
    admin = AuthenticatedUser(
        sub="u", oid=str(uuid.uuid4()), tid="t", roles=[ROLE_FINOPS_ADMIN], is_authenticated=True
    )
    with pytest.raises(HTTPException) as exc:
        dep(user=reader)
    assert exc.value.status_code == 403
    assert dep(user=admin) is admin
