"""Phase T1.3C — Bedrock CloudWatch adapters: distinct source states, no exception-to-zero, bounded plans.

Uses httpx.MockTransport only: no AWS calls, no credentials of value.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from cloud_recommender.services.aws.auth_service import AwsCredentials
from cloud_recommender.services.aws.bedrock_metrics import (
    MANTLE_ADAPTER,
    RUNTIME_ADAPTER,
    build_retrieval_plan,
    choose_period_seconds,
    classify_failure,
    discover_metrics,
    retrieve_datapoints,
)

CREDS = AwsCredentials(access_key_id="AKIAIOSFODNN7EXAMPLE", secret_access_key="x" * 40)
NOW = datetime(2026, 12, 5, tzinfo=UTC)
START, END = datetime(2026, 9, 1, tzinfo=UTC), datetime(2026, 10, 1, tzinfo=UTC)


def client(handler) -> httpx.AsyncClient:  # type: ignore[no-untyped-def]
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def err_xml(code: str) -> str:
    return f"<ErrorResponse><Error><Type>Sender</Type><Code>{code}</Code><Message>m</Message></Error></ErrorResponse>"


LIST_EMPTY = (
    "<ListMetricsResponse><ListMetricsResult><Metrics/></ListMetricsResult></ListMetricsResponse>"
)
LIST_ONE = (
    "<ListMetricsResponse><ListMetricsResult><Metrics><member><MetricName>InputTokenCount</MetricName>"
    "</member></Metrics></ListMetricsResult></ListMetricsResponse>"
)


async def test_discovery_distinguishes_failures_and_never_returns_zero_on_error() -> None:
    cases = [
        (httpx.Response(403, text=err_xml("AccessDenied")), "access_denied"),
        (httpx.Response(500, text=err_xml("InternalFailure")), "provider_error"),
        (httpx.Response(200, text=LIST_EMPTY), "no_descriptors"),
        (httpx.Response(200, text=LIST_ONE), "partial_data"),
    ]
    for resp, expected in cases:
        async with client(lambda _r, resp=resp: resp) as c:
            d = await discover_metrics(c, CREDS, "us-east-1", RUNTIME_ADAPTER)
        assert d.state == expected
        if expected in ("access_denied", "provider_error"):
            assert d.descriptor_count is None  # unknown, NOT zero

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    async with client(boom) as c:
        d = await discover_metrics(c, CREDS, "eu-north-1", MANTLE_ADAPTER)
    assert d.state == "network_failure" and d.descriptor_count is None


def test_classify_failure_sanitized() -> None:
    assert classify_failure(None, 400, err_xml("InvalidParameterValue"))[0] == "unsupported_metric"
    state, ev = classify_failure(None, 403, err_xml("AccessDenied"))
    assert state == "access_denied" and "AKIA" not in ev


async def test_retrieval_requires_approval_and_makes_no_request_without_it() -> None:
    calls: list[int] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, text="<x/>")

    plan = build_retrieval_plan(["us-east-1"], START, END, now=NOW)
    async with client(handler) as c:
        r = await retrieve_datapoints(c, CREDS, "us-east-1", RUNTIME_ADAPTER, plan, approved=False)
    assert r.state == "approval_required" and calls == []


async def test_retrieval_states_no_datapoints_available_and_denied() -> None:
    plan = build_retrieval_plan(["us-east-1"], START, END, now=NOW)
    empty = "<GetMetricDataResponse><GetMetricDataResult><MetricDataResults/></GetMetricDataResult></GetMetricDataResponse>"
    async with client(lambda _r: httpx.Response(200, text=empty)) as c:
        r = await retrieve_datapoints(c, CREDS, "us-east-1", RUNTIME_ADAPTER, plan, approved=True)
    assert r.state == "no_datapoints" and r.datapoint_count == 0

    data = (
        "<GetMetricDataResponse><GetMetricDataResult><MetricDataResults><member><Id>q2</Id><Label>x</Label>"
        "<Timestamps><member>2026-09-01T00:00:00Z</member></Timestamps><Values><member>1234</member></Values>"
        "<StatusCode>Complete</StatusCode></member></MetricDataResults></GetMetricDataResult></GetMetricDataResponse>"
    )
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = request.content.decode()
        return httpx.Response(200, text=data)

    async with client(handler) as c:
        r = await retrieve_datapoints(c, CREDS, "us-east-1", RUNTIME_ADAPTER, plan, approved=True)
    assert r.state == "available" and r.series["InputTokenCount|ALL"] == [
        ("2026-09-01T00:00:00Z", Decimal("1234"))
    ]
    assert "Action=GetMetricData" in seen["body"] and "AWS%2FBedrock" in seen["body"]
    assert (
        "Dimensions" not in seen["body"]
    )  # unfiltered totals include requests with no resolved ModelId

    async with client(lambda _r: httpx.Response(403, text=err_xml("AccessDenied"))) as c:
        r = await retrieve_datapoints(c, CREDS, "us-east-1", MANTLE_ADAPTER, plan, approved=True)
    assert r.state == "access_denied"


def test_plan_is_exact_bounded_and_retention_aware() -> None:
    plan = build_retrieval_plan(["us-east-1", "eu-north-1"], START, END, now=NOW)
    # Runtime 6 + Mantle 3 unfiltered queries per region, 2 regions
    assert plan.metrics_requested == 18 and plan.period_seconds == 3600
    assert plan.retry_limit == 0 and plan.requires_explicit_approval
    assert plan.estimated_max_cost_usd == Decimal("0.00001") * 18 * 3
    with_models = build_retrieval_plan(["us-east-1"], START, END, models=["m1", "m2"], now=NOW)
    assert with_models.metrics_requested == (6 + 3) * 3
    assert choose_period_seconds(datetime(2026, 12, 4, tzinfo=UTC), NOW, NOW) == 60
    assert choose_period_seconds(datetime(2026, 11, 1, tzinfo=UTC), NOW, NOW) == 300
    with pytest.raises(ValueError):
        build_retrieval_plan(["us-east-1"], END, START)


def test_validator_allows_getmetricdata_but_rejects_mutating_cloudwatch() -> None:
    from cloud_recommender.services.aws.operation_validator import validate_outbound_aws_request

    url = "https://monitoring.us-east-1.amazonaws.com/"
    ok = validate_outbound_aws_request(
        "POST", url, {}, "Action=GetMetricData&Version=2010-08-01", "monitoring", "us-east-1"
    )
    assert ok == "cloudwatch:GetMetricData"
    with pytest.raises(PermissionError):
        validate_outbound_aws_request(
            "POST", url, {}, "Action=PutMetricData&Version=2010-08-01", "monitoring", "us-east-1"
        )
