"""Phase T1.3C: separate AWS/Bedrock and AWS/BedrockMantle CloudWatch adapters.

Discovery (ListMetrics) and datapoint retrieval (GetMetricData) are distinct steps with distinct
source states. Neither step converts an exception into zero. Datapoint retrieval is chargeable
(GetMetricData is billed per metric requested), so it only runs from an explicitly approved
bounded request, via the existing SigV4 transport (operation_validator enforced in sigv4.py).

Metric semantics (AWS docs, bedrock-runtime and bedrock-mantle monitoring pages):
* AWS/Bedrock publishes token metrics both with and without the ``ModelId`` dimension; an
  unfiltered (no-dimension) query gives complete totals including requests that failed before a
  model was resolved.
* AWS/BedrockMantle is a separate namespace using Inferences / TotalInputTokens /
  TotalOutputTokens (account, project and model levels); the Runtime names do not apply to it.
* CloudWatch retention: 1-minute data 15 days, 5-minute 63 days, 1-hour 455 days, so older
  windows must use a coarser period.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal
from urllib.parse import urlencode

import httpx

from cloud_recommender.services.aws.auth_service import AwsCredentials
from cloud_recommender.services.aws.sigv4 import sign_aws_request
from cloud_recommender.services.aws.sync_approval_service import AwsBudgetGuard

MetricSourceState = Literal[
    "not_queried",
    "approval_required",
    "access_denied",
    "network_failure",
    "provider_error",
    "unsupported_metric",
    "no_descriptors",
    "no_datapoints",
    "partial_data",
    "available",
]

GET_METRIC_DATA_USD_PER_METRIC = Decimal("0.00001")  # $0.01 per 1,000 metrics requested
MAX_QUERIES_PER_REQUEST = 500
MAX_PAGES = 3


@dataclass(frozen=True)
class MetricSpec:
    metric: str
    stat: str


@dataclass(frozen=True)
class NamespaceAdapter:
    key: Literal["bedrock_runtime_metrics", "bedrock_mantle_metrics"]
    namespace: str
    specs: tuple[MetricSpec, ...]
    model_dimension: str  # dimension name used for per-model series


RUNTIME_ADAPTER = NamespaceAdapter(
    key="bedrock_runtime_metrics",
    namespace="AWS/Bedrock",
    specs=(
        MetricSpec("Invocations", "Sum"),
        MetricSpec("InputTokenCount", "Sum"),
        MetricSpec("OutputTokenCount", "Sum"),
        MetricSpec("CacheReadInputTokenCount", "Sum"),
        MetricSpec("CacheWriteInputTokenCount", "Sum"),
        MetricSpec("InvocationLatency", "Average"),
    ),
    model_dimension="ModelId",
)
MANTLE_ADAPTER = NamespaceAdapter(
    key="bedrock_mantle_metrics",
    namespace="AWS/BedrockMantle",
    specs=(
        MetricSpec("Inferences", "Sum"),
        MetricSpec("TotalInputTokens", "Sum"),
        MetricSpec("TotalOutputTokens", "Sum"),
    ),
    model_dimension="Model",
)
ADAPTERS = (RUNTIME_ADAPTER, MANTLE_ADAPTER)


@dataclass
class MetricDiscovery:
    state: MetricSourceState
    descriptor_count: int | None
    evidence: str = ""


@dataclass
class MetricRetrieval:
    adapter_key: str
    region: str
    state: MetricSourceState
    series: dict[str, list[tuple[str, Decimal]]] = field(default_factory=dict)
    datapoint_count: int = 0
    pages: int = 0
    evidence: str = ""


@dataclass(frozen=True)
class MetricRetrievalPlan:
    plan_id: str
    regions: tuple[str, ...]
    namespaces: tuple[str, ...]
    start: datetime
    end: datetime
    period_seconds: int
    models: tuple[str, ...]
    metrics_requested: int
    max_requests: int
    max_pages_per_request: int
    retry_limit: int
    estimated_max_cost_usd: Decimal
    retention_note: str
    requires_explicit_approval: bool = True


def classify_failure(
    exc: BaseException | None, status: int | None, body: str = ""
) -> tuple[MetricSourceState, str]:
    """Map a transport/provider failure to a source state with sanitized evidence (never the request)."""
    if exc is not None and isinstance(exc, httpx.TransportError):
        return "network_failure", f"{type(exc).__name__}"
    code = ""
    if body:
        try:
            for el in ET.fromstring(body).iter():
                if el.tag.endswith("Code") and el.text:
                    code = el.text.strip()[:64]
                    break
        except ET.ParseError:
            code = ""
    if status in (401, 403) or code in {
        "AccessDenied",
        "AccessDeniedException",
        "UnauthorizedOperation",
    }:
        return "access_denied", f"HTTP {status} {code}".strip()
    if (
        code in {"InvalidParameterValue", "InvalidParameterCombination", "ValidationError"}
        and status == 400
    ):
        return "unsupported_metric", f"HTTP {status} {code}"
    return "provider_error", f"HTTP {status} {code}".strip()


def choose_period_seconds(start: datetime, end: datetime, now: datetime) -> int:
    """Coarsest-necessary period honouring CloudWatch retention tiers (60s/15d, 300s/63d, 3600s/455d)."""
    age = now - start
    if age <= timedelta(days=15) and (end - start) <= timedelta(days=1):
        return 60
    if age <= timedelta(days=63):
        return 300
    return 3600


def build_retrieval_plan(
    regions: Sequence[str],
    start: datetime,
    end: datetime,
    *,
    models: Sequence[str] = (),
    adapters: Sequence[NamespaceAdapter] = ADAPTERS,
    now: datetime | None = None,
    plan_id: str = "t13c-cw-getmetricdata",
) -> MetricRetrievalPlan:
    """Exact bounded request/cost plan: one unfiltered query per spec, plus optional per-model series."""
    now = now or datetime.now(UTC)
    if end <= start:
        raise ValueError("end must be after start.")
    period = choose_period_seconds(start, end, now)
    per_region = 0
    for a in adapters:
        per_region += len(a.specs) * (1 + len(models))
    requests = (
        len(regions)
        * len(adapters)
        * max(1, math.ceil(per_region / len(adapters) / MAX_QUERIES_PER_REQUEST))
    )
    metrics = per_region * len(regions)
    return MetricRetrievalPlan(
        plan_id=plan_id,
        regions=tuple(regions),
        namespaces=tuple(a.namespace for a in adapters),
        start=start,
        end=end,
        period_seconds=period,
        models=tuple(models),
        metrics_requested=metrics,
        max_requests=requests * MAX_PAGES,
        max_pages_per_request=MAX_PAGES,
        retry_limit=0,
        estimated_max_cost_usd=GET_METRIC_DATA_USD_PER_METRIC * metrics * MAX_PAGES,
        retention_note=(
            "CloudWatch keeps 60s data 15 days, 300s data 63 days and 3600s data 455 days; "
            f"period {period}s is the finest available for this window. Data older than 455 days is unavailable."
        ),
    )


async def _monitoring_post(
    client: httpx.AsyncClient, creds: AwsCredentials, region: str, params: dict[str, str]
) -> httpx.Response:
    endpoint = f"https://monitoring.{region}.amazonaws.com/"
    body = urlencode(params)
    headers = {"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"}
    signed = sign_aws_request(
        method="POST",
        url=endpoint,
        headers=headers,
        body=body,
        access_key_id=creds.access_key_id,
        secret_access_key=creds.secret_access_key,
        region=region,
        service="monitoring",
        session_token=creds.session_token,
    )
    return await client.post(endpoint, headers=signed, content=body)


async def discover_metrics(
    client: httpx.AsyncClient, creds: AwsCredentials, region: str, adapter: NamespaceAdapter
) -> MetricDiscovery:
    """ListMetrics descriptor discovery. Free; never proves anything about datapoint availability."""
    try:
        resp = await _monitoring_post(
            client,
            creds,
            region,
            {"Action": "ListMetrics", "Version": "2010-08-01", "Namespace": adapter.namespace},
        )
    except Exception as exc:  # noqa: BLE001 - classified, never silently zeroed
        state, ev = classify_failure(exc, None)
        return MetricDiscovery(state, None, ev)
    if resp.status_code != 200:
        state, ev = classify_failure(None, resp.status_code, resp.text)
        return MetricDiscovery(state, None, ev)
    try:
        root = ET.fromstring(resp.text)
    except ET.ParseError:
        return MetricDiscovery("provider_error", None, "Unparseable ListMetrics response")
    names = {el.text for el in root.iter() if el.tag.endswith("MetricName") and el.text}
    if not names:
        return MetricDiscovery(
            "no_descriptors",
            0,
            "No recent descriptors (CloudWatch lists metrics active in roughly the last 2 weeks); "
            "this does not prove older datapoints are absent.",
        )
    return MetricDiscovery(
        "partial_data",
        len(names),
        "Descriptors found; datapoints not retrieved (approval required).",
    )


def _query_params(
    adapter: NamespaceAdapter, models: Sequence[str], start: datetime, end: datetime, period: int
) -> tuple[dict[str, str], dict[str, str]]:
    params = {
        "Action": "GetMetricData",
        "Version": "2010-08-01",
        "StartTime": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "EndTime": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ScanBy": "TimestampAscending",
    }
    labels: dict[str, str] = {}
    idx = 0
    for model in (None, *models):
        for spec in adapter.specs:
            idx += 1
            qid = f"q{idx}"
            pre = f"MetricDataQueries.member.{idx}"
            params[f"{pre}.Id"] = qid
            params[f"{pre}.ReturnData"] = "true"
            params[f"{pre}.MetricStat.Period"] = str(period)
            params[f"{pre}.MetricStat.Stat"] = spec.stat
            params[f"{pre}.MetricStat.Metric.Namespace"] = adapter.namespace
            params[f"{pre}.MetricStat.Metric.MetricName"] = spec.metric
            if model is not None:
                params[f"{pre}.MetricStat.Metric.Dimensions.member.1.Name"] = (
                    adapter.model_dimension
                )
                params[f"{pre}.MetricStat.Metric.Dimensions.member.1.Value"] = model
            labels[qid] = f"{spec.metric}|{model or 'ALL'}"
    return params, labels


def parse_metric_data(
    xml_text: str, labels: dict[str, str]
) -> tuple[dict[str, list[tuple[str, Decimal]]], str | None]:
    root = ET.fromstring(xml_text)
    series: dict[str, list[tuple[str, Decimal]]] = {}
    next_token: str | None = None
    for el in root.iter():
        if el.tag.endswith("NextToken") and el.text:
            next_token = el.text
    for res in root.iter():
        if not res.tag.endswith("}member") and res.tag != "member":
            continue
        qid = next((c.text for c in res if c.tag.endswith("Id")), None)
        if qid not in labels:
            continue
        ts = [m.text or "" for c in res if c.tag.endswith("Timestamps") for m in c]
        vs = [m.text or "" for c in res if c.tag.endswith("Values") for m in c]
        pts = [(t, Decimal(v)) for t, v in zip(ts, vs, strict=False)]
        series.setdefault(labels[qid], []).extend(pts)
    return series, next_token


async def retrieve_datapoints(
    client: httpx.AsyncClient,
    creds: AwsCredentials,
    region: str,
    adapter: NamespaceAdapter,
    plan: MetricRetrievalPlan,
    *,
    approved: bool,
    guard: AwsBudgetGuard | None = None,
) -> MetricRetrieval:
    """Execute the bounded GetMetricData retrieval for one region/namespace. Requires explicit approval."""
    if not approved:
        return MetricRetrieval(
            adapter.key, region, "approval_required", evidence="GetMetricData is chargeable."
        )
    params, labels = _query_params(adapter, plan.models, plan.start, plan.end, plan.period_seconds)
    out = MetricRetrieval(adapter.key, region, "not_queried")
    token: str | None = None
    for _ in range(plan.max_pages_per_request):
        page = dict(params)
        if token:
            page["NextToken"] = token
        if guard is not None:
            try:
                await guard.check_and_reserve(
                    request_type="cloudwatch",
                    count=1,
                    metric_queries=len(labels),
                    estimated_cost=GET_METRIC_DATA_USD_PER_METRIC * len(labels),
                )
            except PermissionError as exc:
                out.state = "partial_data" if out.pages else "not_queried"
                out.evidence = (
                    f"Budget/request limit reached; no further requests sent ({str(exc)[:120]})"
                )
                break
        try:
            resp = await _monitoring_post(client, creds, region, page)
        except Exception as exc:  # noqa: BLE001
            out.state, out.evidence = classify_failure(exc, None)
            return out
        out.pages += 1
        if resp.status_code != 200:
            out.state, out.evidence = classify_failure(None, resp.status_code, resp.text)
            return out
        try:
            series, token = parse_metric_data(resp.text, labels)
        except (ET.ParseError, ArithmeticError):
            out.state, out.evidence = "provider_error", "Unparseable GetMetricData response"
            return out
        for k, v in series.items():
            out.series.setdefault(k, []).extend(v)
        if not token:
            break
    out.datapoint_count = sum(len(v) for v in out.series.values())
    if out.evidence.startswith("Budget/request limit"):
        return out
    if out.datapoint_count == 0:
        out.state = "no_datapoints"
        out.evidence = "Query succeeded; no datapoints in the selected interval (not a proof of zero consumption)."
    elif token:
        out.state = "partial_data"
        out.evidence = "Page budget exhausted before all datapoints were returned."
    else:
        out.state = "available"
    return out
