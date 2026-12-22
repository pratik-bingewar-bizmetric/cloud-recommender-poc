"""AWS Observability & Network Intelligence Service (Phase D9.6.2A).

Supports read-only, SigV4-authenticated retrieval and PostgreSQL persistence for:
- Multi-region EC2/VPC/ENI/NAT Gateway/VPC Endpoint/Flow Log inventory
- AWS/NATGateway & AWS/PrivateLinkEndpoints CloudWatch metrics
- CloudWatch Logs (dynamic discovery, historical search, strict secret redaction)
- CloudTrail LookupEvents management audit timeline (deduplicated by EventId)
- Amazon Bedrock native metrics & invocation log operational metadata (zero prompts/responses)
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.db.models import AwsCloudTrailEventModel, AwsObservabilityMetricPointModel
from cloud_recommender.schemas.aws_observability import (
    AwsBedrockModelUsageItem,
    AwsBedrockObservabilityResponse,
    AwsCloudTrailEventItem,
    AwsCloudTrailResponse,
    AwsFlowLogStatusItem,
    AwsLogEventItem,
    AwsLogGroupItem,
    AwsLogsResponse,
    AwsLogStreamItem,
    AwsMetricPointOut,
    AwsNatGatewayItem,
    AwsNetworkIntelligenceResponse,
    AwsNetworkMetricSeries,
    AwsNetworkRecommendationItem,
    AwsObservabilityCostPlanResponse,
    AwsVpcEndpointItem,
)
from cloud_recommender.services.aws.auth_service import AwsCredentials, _sanitize_aws_error
from cloud_recommender.services.aws.sigv4 import sign_aws_request

logger = structlog.get_logger(__name__)

VERIFIED_AWS_REGIONS: tuple[str, ...] = ("us-east-1", "eu-north-1")

NAT_METRIC_SPECS: list[tuple[str, str]] = [
    ("BytesInFromSource", "Sum"),
    ("BytesInFromDestination", "Sum"),
    ("BytesOutToSource", "Sum"),
    ("BytesOutToDestination", "Sum"),
    ("ActiveConnectionCount", "Maximum"),
    ("ConnectionAttemptCount", "Sum"),
    ("ConnectionEstablishedCount", "Sum"),
    ("PacketsDropCount", "Sum"),
    ("ErrorPortAllocation", "Sum"),
    ("IdleTimeoutCount", "Sum"),
    ("PeakBytesPerSecond", "Maximum"),
    ("PeakPacketsPerSecond", "Maximum"),
]

PRIVATELINK_METRIC_SPECS: list[tuple[str, str]] = [
    ("BytesProcessed", "Sum"),
    ("ActiveConnections", "Maximum"),
    ("NewConnections", "Sum"),
    ("PacketsDropped", "Sum"),
    ("RstPacketsReceived", "Sum"),
]

_SECRET_REDACTION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(AKIA|ASIA|ABIA|ACCA)[0-9A-Z]{16}"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]+"), "Bearer [REDACTED]"),
    (
        re.compile(
            r"(?i)(password|secret|token|api[_-]?key|authorization)\s*[:=]\s*['\"]?[^\s'\",}]+"
        ),
        r"\1=[REDACTED]",
    ),
    (
        re.compile(
            r"(?i)\"(prompt|messages|completion|response|inputText|outputText)\"\s*:\s*\".*?\""
        ),
        r'"\1":"[REDACTED_PAYLOAD]"',
    ),
)


def redact_log_message(message: str) -> str:
    """Redact secrets, tokens, credentials, prompts, and confidential payloads from log text."""
    cleaned = _sanitize_aws_error(message)
    for pat, repl in _SECRET_REDACTION_PATTERNS:
        cleaned = pat.sub(repl, cleaned)
    return cleaned[:1000]


def _dimensions_hash(dims: dict[str, str]) -> str:
    canonical = json.dumps(dict(sorted(dims.items())), separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def parse_vpc_flow_log_line(line: str) -> dict[str, Any]:
    """Parse standard AWS VPC Flow Log record, handling NODATA and SKIPDATA."""
    parts = line.strip().split()
    if len(parts) < 2:
        return {"status": "UNPARSED", "raw": redact_log_message(line)}
    if "NODATA" in parts:
        return {"status": "NODATA", "interface_id": parts[2] if len(parts) > 2 else None}
    if "SKIPDATA" in parts:
        return {"status": "SKIPDATA", "interface_id": parts[2] if len(parts) > 2 else None}
    if len(parts) >= 14:
        return {
            "status": "OK",
            "version": parts[0],
            "account_id": parts[1],
            "interface_id": parts[2],
            "srcaddr": parts[3],
            "dstaddr": parts[4],
            "srcport": parts[5],
            "dstport": parts[6],
            "protocol": parts[7],
            "packets": int(parts[8]) if parts[8].isdigit() else None,
            "bytes": int(parts[9]) if parts[9].isdigit() else None,
            "action": parts[12],
            "log_status": parts[13],
        }
    return {"status": "PARTIAL", "raw": redact_log_message(line)}


class AwsObservabilityService:
    """SigV4-signed AWS Network, CloudWatch Logs, CloudTrail, and Bedrock Observability service."""

    def __init__(
        self,
        timeout_seconds: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    def _client_kwargs(self, creds: AwsCredentials) -> dict[str, Any]:
        kwargs: dict[str, Any] = {"timeout": self.timeout_seconds}
        if self.transport is not None:
            kwargs["transport"] = self.transport
        if creds.ca_bundle:
            kwargs["verify"] = creds.ca_bundle
        return kwargs

    async def _post_query(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        *,
        service: str,
        region: str,
        params: dict[str, str],
    ) -> str:
        endpoint = f"https://{service}.{region}.amazonaws.com/"
        body = urllib.parse.urlencode(params)
        headers = {"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"}
        signed = sign_aws_request(
            method="POST",
            url=endpoint,
            headers=headers,
            body=body,
            access_key_id=creds.access_key_id,
            secret_access_key=creds.secret_access_key,
            region=region,
            service=service,
            session_token=creds.session_token,
        )
        resp = await client.post(endpoint, headers=signed, content=body)
        if resp.status_code != 200:
            raise RuntimeError(
                f"{service} HTTP {resp.status_code}: {_sanitize_aws_error(resp.text[:240])}"
            )
        return resp.text

    async def _post_json_target(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        *,
        service: str,
        region: str,
        target: str,
        payload: dict[str, Any],
        content_type: str = "application/x-amz-json-1.1",
    ) -> dict[str, Any]:
        endpoint = f"https://{service}.{region}.amazonaws.com/"
        body = json.dumps(payload)
        headers = {"Content-Type": content_type, "X-Amz-Target": target}
        signed = sign_aws_request(
            method="POST",
            url=endpoint,
            headers=headers,
            body=body,
            access_key_id=creds.access_key_id,
            secret_access_key=creds.secret_access_key,
            region=region,
            service=service,
            session_token=creds.session_token,
        )
        resp = await client.post(endpoint, headers=signed, content=body)
        if resp.status_code != 200:
            raise RuntimeError(
                f"{service} {target} HTTP {resp.status_code}: {_sanitize_aws_error(resp.text[:240])}"
            )
        return dict(resp.json())

    # ------------------------------------------------------------------
    # 1. Multi-Region Network Inventory + Metrics + Recommendations
    # ------------------------------------------------------------------

    async def get_network_intelligence(
        self,
        db: AsyncSession,
        creds: AwsCredentials,
        *,
        owner_key: str,
        tenant_id: str,
        connection_id: str,
        regions: list[str] | None = None,
        days: int = 7,
        refresh: bool = False,
    ) -> AwsNetworkIntelligenceResponse:
        target_regions = [r for r in (regions or list(VERIFIED_AWS_REGIONS)) if r]
        if not refresh:
            cached = await self._load_persisted_network(
                db,
                owner_key=owner_key,
                connection_id=connection_id,
                account_id=creds.account_id,
                regions=target_regions,
            )
            if cached is not None:
                return cached

        nat_gateways: list[AwsNatGatewayItem] = []
        vpc_endpoints: list[AwsVpcEndpointItem] = []
        flow_logs: list[AwsFlowLogStatusItem] = []
        eni_count = 0
        unassociated_eni = 0
        limitations: list[str] = []

        end_dt = datetime.now(UTC)
        start_dt = end_dt - timedelta(days=max(1, min(days, 30)))

        async with httpx.AsyncClient(**self._client_kwargs(creds)) as client:
            for reg in target_regions:
                # Describe NAT Gateways
                try:
                    nat_xml = await self._post_query(
                        client,
                        creds,
                        service="ec2",
                        region=reg,
                        params={"Action": "DescribeNatGateways", "Version": "2016-11-15"},
                    )
                    root = ET.fromstring(nat_xml)
                    for item in root.iter():
                        if (
                            _strip_ns(item.tag) == "item"
                            and item.find("./{*}natGatewayId") is not None
                        ):
                            nat_id = item.findtext("./{*}natGatewayId") or ""
                            vpc_id = item.findtext("./{*}vpcId") or ""
                            subnet_id = item.findtext("./{*}subnetId")
                            state = item.findtext("./{*}state") or "unknown"
                            conn_type = item.findtext("./{*}connectivityType") or "public"
                            pub_ip = item.findtext(".//{*}publicIp")
                            metrics = await self._fetch_nat_metrics(
                                client, creds, reg, nat_id, start_dt, end_dt
                            )
                            classification = self._classify_nat_utilization(metrics)
                            nat_gateways.append(
                                AwsNatGatewayItem(
                                    nat_gateway_id=nat_id,
                                    vpc_id=vpc_id,
                                    subnet_id=subnet_id,
                                    region=reg,
                                    state=state,
                                    connectivity_type=conn_type,
                                    public_ip=pub_ip,
                                    utilization_classification=classification,
                                    metrics=metrics,
                                )
                            )
                except Exception as exc:
                    limitations.append(
                        f"NAT Gateway discovery in {reg}: {_sanitize_aws_error(str(exc))}"
                    )

                # Describe VPC Endpoints (Interface vs Gateway)
                try:
                    vpce_xml = await self._post_query(
                        client,
                        creds,
                        service="ec2",
                        region=reg,
                        params={"Action": "DescribeVpcEndpoints", "Version": "2016-11-15"},
                    )
                    root = ET.fromstring(vpce_xml)
                    for item in root.iter():
                        if (
                            _strip_ns(item.tag) == "item"
                            and item.find("./{*}vpcEndpointId") is not None
                        ):
                            vpce_id = item.findtext("./{*}vpcEndpointId") or ""
                            vpc_id = item.findtext("./{*}vpcId") or ""
                            svc_name = item.findtext("./{*}serviceName") or ""
                            ep_type = item.findtext("./{*}vpcEndpointType") or "Gateway"
                            state = item.findtext("./{*}state") or "unknown"
                            is_pl = ep_type.lower() == "interface"
                            metrics = (
                                await self._fetch_privatelink_metrics(
                                    client, creds, reg, vpce_id, vpc_id, svc_name, start_dt, end_dt
                                )
                                if is_pl
                                else []
                            )
                            vpc_endpoints.append(
                                AwsVpcEndpointItem(
                                    vpc_endpoint_id=vpce_id,
                                    vpc_id=vpc_id,
                                    region=reg,
                                    service_name=svc_name,
                                    vpc_endpoint_type=ep_type,
                                    state=state,
                                    is_privatelink_interface=is_pl,
                                    metrics=metrics,
                                )
                            )
                except Exception as exc:
                    limitations.append(
                        f"VPC Endpoint discovery in {reg}: {_sanitize_aws_error(str(exc))}"
                    )

                # Describe Flow Logs
                try:
                    fl_xml = await self._post_query(
                        client,
                        creds,
                        service="ec2",
                        region=reg,
                        params={"Action": "DescribeFlowLogs", "Version": "2016-11-15"},
                    )
                    root = ET.fromstring(fl_xml)
                    for item in root.iter():
                        if (
                            _strip_ns(item.tag) == "item"
                            and item.find("./{*}flowLogId") is not None
                        ):
                            fl_id = item.findtext("./{*}flowLogId") or ""
                            vpc_id = item.findtext("./{*}resourceId") or ""
                            traffic_type = item.findtext("./{*}trafficType") or "ALL"
                            agg = int(item.findtext("./{*}maxAggregationInterval") or "600")
                            fl_status = item.findtext("./{*}flowLogStatus") or "ACTIVE"
                            deliv_status = item.findtext("./{*}deliverLogsStatus")
                            deliv_err = item.findtext("./{*}deliverLogsErrorMessage")
                            lg_name = item.findtext("./{*}logGroupName")
                            fl_item = await self._enrich_flow_log(
                                client,
                                creds,
                                reg,
                                fl_id,
                                vpc_id,
                                traffic_type,
                                agg,
                                fl_status,
                                deliv_status,
                                deliv_err,
                                lg_name,
                            )
                            flow_logs.append(fl_item)
                except Exception as exc:
                    limitations.append(f"VPC Flow Logs in {reg}: {_sanitize_aws_error(str(exc))}")

                # Describe Network Interfaces count
                try:
                    eni_xml = await self._post_query(
                        client,
                        creds,
                        service="ec2",
                        region=reg,
                        params={"Action": "DescribeNetworkInterfaces", "Version": "2016-11-15"},
                    )
                    root = ET.fromstring(eni_xml)
                    for item in root.iter():
                        if (
                            _strip_ns(item.tag) == "item"
                            and item.find("./{*}networkInterfaceId") is not None
                        ):
                            eni_count += 1
                            if (item.findtext("./{*}status") or "").lower() == "available":
                                unassociated_eni += 1
                except Exception as exc:
                    limitations.append(f"ENI discovery in {reg}: {_sanitize_aws_error(str(exc))}")

        # Persist collected metric datapoints idempotently
        all_series = [m for n in nat_gateways for m in n.metrics] + [
            m for e in vpc_endpoints for m in e.metrics
        ]
        await self._persist_metric_series(
            db,
            owner_key=owner_key,
            tenant_id=tenant_id,
            connection_id=connection_id,
            account_id=creds.account_id,
            series_list=all_series,
        )

        recs = self._build_network_recommendations(
            nat_gateways, vpc_endpoints, flow_logs, unassociated_eni
        )
        return AwsNetworkIntelligenceResponse(
            account_id=creds.account_id,
            connection_id=connection_id,
            scanned_regions=target_regions,
            nat_gateways=nat_gateways,
            vpc_endpoints=vpc_endpoints,
            flow_logs=flow_logs,
            network_interfaces_count=eni_count,
            unassociated_eni_count=unassociated_eni,
            recommendations=recs,
            data_source="live_aws_sdk",
            last_synced_at=datetime.now(UTC),
            limitations=limitations,
        )

    async def _fetch_nat_metrics(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        region: str,
        nat_id: str,
        start_dt: datetime,
        end_dt: datetime,
    ) -> list[AwsNetworkMetricSeries]:
        out: list[AwsNetworkMetricSeries] = []
        dims = {"NatGatewayId": nat_id}
        for metric_name, stat in NAT_METRIC_SPECS:
            pts, unit = await self._get_metric_statistics(
                client,
                creds,
                region=region,
                namespace="AWS/NATGateway",
                metric_name=metric_name,
                dimensions=dims,
                statistic=stat,
                start_dt=start_dt,
                end_dt=end_dt,
                period=86400,
            )
            out.append(
                AwsNetworkMetricSeries(
                    resource_id=nat_id,
                    resource_type="AWS::EC2::NatGateway",
                    region=region,
                    namespace="AWS/NATGateway",
                    metric_name=metric_name,
                    dimensions=dims,
                    dimension_scope="gateway",
                    statistic=stat,
                    period_seconds=86400,
                    raw_unit=unit,
                    collection_status="LIVE" if pts else "NO_DATAPOINTS",
                    datapoints=pts,
                )
            )
        return out

    async def _fetch_privatelink_metrics(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        region: str,
        vpce_id: str,
        vpc_id: str,
        service_name: str,
        start_dt: datetime,
        end_dt: datetime,
    ) -> list[AwsNetworkMetricSeries]:
        """Retrieve PrivateLink endpoint-level metrics preserving exact dimensions with spaces."""
        # Use endpoint-level dimensions separately from subnet-level dimensions (never aggregate together)
        ep_dims = {"Endpoint Id": vpce_id, "VPC Id": vpc_id, "Service Name": service_name}
        out: list[AwsNetworkMetricSeries] = []
        for metric_name, stat in PRIVATELINK_METRIC_SPECS:
            pts, unit = await self._get_metric_statistics(
                client,
                creds,
                region=region,
                namespace="AWS/PrivateLinkEndpoints",
                metric_name=metric_name,
                dimensions=ep_dims,
                statistic=stat,
                start_dt=start_dt,
                end_dt=end_dt,
                period=86400,
            )
            sem_note = (
                "AWS PrivateLinkEndpoints reports BytesProcessed with raw Unit=Count (bytes semantics)."
                if metric_name == "BytesProcessed"
                else None
            )
            out.append(
                AwsNetworkMetricSeries(
                    resource_id=vpce_id,
                    resource_type="AWS::EC2::VPCEndpoint",
                    region=region,
                    namespace="AWS/PrivateLinkEndpoints",
                    metric_name=metric_name,
                    dimensions=ep_dims,
                    dimension_scope="endpoint",
                    statistic=stat,
                    period_seconds=86400,
                    raw_unit=unit or ("Count" if metric_name == "BytesProcessed" else "None"),
                    semantic_note=sem_note,
                    collection_status="LIVE" if pts else "NO_DATAPOINTS",
                    datapoints=pts,
                )
            )
        return out

    async def _get_metric_statistics(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        *,
        region: str,
        namespace: str,
        metric_name: str,
        dimensions: dict[str, str],
        statistic: str,
        start_dt: datetime,
        end_dt: datetime,
        period: int,
    ) -> tuple[list[AwsMetricPointOut], str]:
        params: dict[str, str] = {
            "Action": "GetMetricStatistics",
            "Version": "2010-08-01",
            "Namespace": namespace,
            "MetricName": metric_name,
            "StartTime": start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "EndTime": end_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "Period": str(period),
            "Statistics.member.1": statistic,
        }
        for idx, (dk, dv) in enumerate(dimensions.items(), start=1):
            params[f"Dimensions.member.{idx}.Name"] = dk
            params[f"Dimensions.member.{idx}.Value"] = dv
        try:
            xml_text = await self._post_query(
                client, creds, service="monitoring", region=region, params=params
            )
        except Exception:
            return [], "None"

        root = ET.fromstring(xml_text)
        pts: list[AwsMetricPointOut] = []
        raw_unit = "None"
        for member in root.iter():
            if _strip_ns(member.tag) == "member" and member.find("./{*}Timestamp") is not None:
                ts_str = member.findtext("./{*}Timestamp") or ""
                val_str = member.findtext(f"./{{*}}{statistic}")
                unit_str = member.findtext("./{*}Unit") or "None"
                raw_unit = unit_str
                if ts_str:
                    ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                    val = float(val_str) if val_str is not None else None
                    pts.append(
                        AwsMetricPointOut(
                            timestamp=ts, value=val, unit=unit_str, statistic=statistic
                        )
                    )
        pts.sort(key=lambda p: p.timestamp)
        return pts, raw_unit

    async def _enrich_flow_log(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        region: str,
        fl_id: str,
        vpc_id: str,
        traffic_type: str,
        agg: int,
        fl_status: str,
        deliv_status: str | None,
        deliv_err: str | None,
        lg_name: str | None,
    ) -> AwsFlowLogStatusItem:
        ver_state = "DELIVERY_VERIFIED" if deliv_status == "SUCCESS" else "CONFIGURATION_VERIFIED"
        samples: list[dict[str, Any]] = []
        nodata_cnt = 0
        skipdata_cnt = 0
        rejected_cnt: int | None = None
        last_ev: datetime | None = None
        if lg_name:
            try:
                res = await self._post_json_target(
                    client,
                    creds,
                    service="logs",
                    region=region,
                    target="Logs_20140328.FilterLogEvents",
                    payload={"logGroupName": lg_name, "limit": 20},
                )
                evs = res.get("events") or []
                if not evs:
                    ver_state = "NO_RECORDS_IN_PERIOD"
                    rejected_cnt = 0
                else:
                    rejected_cnt = 0
                    for ev in evs:
                        parsed = parse_vpc_flow_log_line(str(ev.get("message") or ""))
                        if parsed.get("status") == "NODATA":
                            nodata_cnt += 1
                        elif parsed.get("status") == "SKIPDATA":
                            skipdata_cnt += 1
                        elif parsed.get("action") == "REJECT":
                            rejected_cnt += 1
                            samples.append(parsed)
                        ts_ms = ev.get("timestamp")
                        if ts_ms:
                            dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=UTC)
                            if last_ev is None or dt > last_ev:
                                last_ev = dt
                    if rejected_cnt > 0:
                        ver_state = "REJECTED_TRAFFIC_OBSERVED"
            except Exception:
                ver_state = "LOG_RETRIEVAL_NOT_YET_VERIFIED"

        return AwsFlowLogStatusItem(
            flow_log_id=fl_id,
            vpc_id=vpc_id,
            region=region,
            traffic_type=traffic_type,
            aggregation_interval_seconds=agg,
            flow_log_status=fl_status,
            deliver_logs_status=deliv_status,
            deliver_logs_error_message=deliv_err,
            log_group_name=lg_name,
            last_observed_event_at=last_ev,
            rejected_events_count=rejected_cnt,
            nodata_count=nodata_cnt,
            skipdata_count=skipdata_cnt,
            verification_state=ver_state,
            sample_records=samples[:5],
        )

    def _classify_nat_utilization(self, metrics: list[AwsNetworkMetricSeries]) -> str:
        bytes_in = next((m for m in metrics if m.metric_name == "BytesInFromSource"), None)
        conns = next((m for m in metrics if m.metric_name == "ActiveConnectionCount"), None)
        if not bytes_in or not bytes_in.datapoints:
            return "NOT_YET_VERIFIED"
        non_zero_days = sum(1 for p in bytes_in.datapoints if (p.value or 0) > 0)
        if non_zero_days == 0 and (not conns or all((p.value or 0) == 0 for p in conns.datapoints)):
            return "IDLE_OBSERVED"
        if non_zero_days < len(bytes_in.datapoints):
            return "INTERMITTENT_ACTIVE"
        return "ACTIVE"

    def _build_network_recommendations(
        self,
        nats: list[AwsNatGatewayItem],
        endpoints: list[AwsVpcEndpointItem],
        flow_logs: list[AwsFlowLogStatusItem],
        unassociated_eni: int,
    ) -> list[AwsNetworkRecommendationItem]:
        recs: list[AwsNetworkRecommendationItem] = []
        for n in nats:
            if n.utilization_classification == "INTERMITTENT_ACTIVE":
                recs.append(
                    AwsNetworkRecommendationItem(
                        recommendation_id=f"net-nat-intermittent-{n.nat_gateway_id}",
                        resource_id=n.nat_gateway_id,
                        resource_type="AWS::EC2::NatGateway",
                        region=n.region,
                        title="Intermittent NAT Gateway Utilization Detected",
                        category="network_efficiency",
                        severity="medium",
                        evidence=f"NAT Gateway {n.nat_gateway_id} ({n.vpc_id}) shows intermittent active traffic across the 7-day window (not fully idle).",
                        action_guidance="Verify owning workloads and route table dependencies before considering consolidation or S3/DynamoDB Gateway endpoint routing.",
                        cost_classification="unquantified_opportunity",
                        requires_dependency_verification=True,
                    )
                )
            drop_series = next((m for m in n.metrics if m.metric_name == "PacketsDropCount"), None)
            if drop_series and any((p.value or 0) > 0 for p in drop_series.datapoints):
                recs.append(
                    AwsNetworkRecommendationItem(
                        recommendation_id=f"net-nat-drops-{n.nat_gateway_id}",
                        resource_id=n.nat_gateway_id,
                        resource_type="AWS::EC2::NatGateway",
                        region=n.region,
                        title="NAT Gateway Packet Drops Observed",
                        category="network_reliability",
                        severity="high",
                        evidence=f"Non-zero PacketsDropCount observed on {n.nat_gateway_id}.",
                        action_guidance="Inspect port allocation errors and burst connection patterns.",
                        cost_classification="unquantified_opportunity",
                    )
                )
        for ep in endpoints:
            if ep.is_privatelink_interface:
                bp = next((m for m in ep.metrics if m.metric_name == "BytesProcessed"), None)
                total_bytes = sum((p.value or 0) for p in bp.datapoints) if bp else 0
                if bp and total_bytes < 50_000_000:
                    recs.append(
                        AwsNetworkRecommendationItem(
                            recommendation_id=f"net-vpce-low-{ep.vpc_endpoint_id}",
                            resource_id=ep.vpc_endpoint_id,
                            resource_type="AWS::EC2::VPCEndpoint",
                            region=ep.region,
                            title="Low-Traffic PrivateLink Interface Endpoint",
                            category="network_efficiency",
                            severity="low",
                            evidence=f"Interface endpoint {ep.vpc_endpoint_id} ({ep.service_name}) processed {int(total_bytes):,} bytes over 7 days.",
                            action_guidance="Confirm dependent services and security requirements with the VPC owner before modifying interface endpoints.",
                            cost_classification="unquantified_opportunity",
                            requires_dependency_verification=True,
                        )
                    )
        if unassociated_eni > 0:
            recs.append(
                AwsNetworkRecommendationItem(
                    recommendation_id="net-eni-unassociated",
                    resource_id="network-interfaces",
                    resource_type="AWS::EC2::NetworkInterface",
                    region="multi-region",
                    title="Unassociated Network Interfaces Require Ownership Review",
                    category="network_hygiene",
                    severity="low",
                    evidence=f"{unassociated_eni} network interface(s) currently in 'available' state.",
                    action_guidance="Verify whether these ENIs are reserved for warm failover or orphaned before cleanup.",
                    cost_classification="unquantified_opportunity",
                    requires_dependency_verification=True,
                )
            )
        for fl in flow_logs:
            if (fl.rejected_events_count or 0) > 0:
                recs.append(
                    AwsNetworkRecommendationItem(
                        recommendation_id=f"net-fl-reject-{fl.flow_log_id}",
                        resource_id=fl.vpc_id,
                        resource_type="AWS::EC2::FlowLog",
                        region=fl.region,
                        title="Rejected Traffic Observed in VPC Flow Logs",
                        category="network_security",
                        severity="info",
                        evidence=f"Flow Log {fl.flow_log_id} observed {fl.rejected_events_count} REJECT record(s) in {fl.log_group_name}.",
                        action_guidance="Review Security Group / NACL rules for unexpected blocked traffic.",
                        cost_classification="unquantified_opportunity",
                    )
                )
        return recs

    # ------------------------------------------------------------------
    # 2. CloudWatch Logs (Dynamic Discovery & Historical Bounded Search)
    # ------------------------------------------------------------------

    async def get_logs(
        self,
        creds: AwsCredentials,
        *,
        connection_id: str,
        regions: list[str] | None = None,
        log_group_name: str | None = None,
        log_stream_name: str | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        search_query: str | None = None,
        next_token: str | None = None,
        limit: int = 50,
    ) -> AwsLogsResponse:
        target_regions = [r for r in (regions or list(VERIFIED_AWS_REGIONS)) if r]
        groups: list[AwsLogGroupItem] = []
        streams: list[AwsLogStreamItem] = []
        events: list[AwsLogEventItem] = []
        restrictions: list[str] = []
        out_next_token: str | None = None

        async with httpx.AsyncClient(**self._client_kwargs(creds)) as client:
            for reg in target_regions:
                try:
                    lg_res = await self._post_json_target(
                        client,
                        creds,
                        service="logs",
                        region=reg,
                        target="Logs_20140328.DescribeLogGroups",
                        payload={"limit": 50},
                    )
                    for g in lg_res.get("logGroups") or []:
                        ct = g.get("creationTime")
                        groups.append(
                            AwsLogGroupItem(
                                log_group_name=str(g.get("logGroupName") or ""),
                                region=reg,
                                retention_in_days=g.get("retentionInDays"),
                                stored_bytes=g.get("storedBytes"),
                                creation_time=datetime.fromtimestamp(ct / 1000.0, tz=UTC)
                                if ct
                                else None,
                            )
                        )
                except Exception as exc:
                    restrictions.append(
                        f"DescribeLogGroups in {reg}: {_sanitize_aws_error(str(exc))}"
                    )

            if log_group_name:
                reg = target_regions[0]
                try:
                    st_res = await self._post_json_target(
                        client,
                        creds,
                        service="logs",
                        region=reg,
                        target="Logs_20140328.DescribeLogStreams",
                        payload={
                            "logGroupName": log_group_name,
                            "orderBy": "LastEventTime",
                            "descending": True,
                            "limit": 20,
                        },
                    )
                    for s in st_res.get("logStreams") or []:
                        le = s.get("lastEventTimestamp")
                        li = s.get("lastIngestionTime")
                        streams.append(
                            AwsLogStreamItem(
                                log_stream_name=str(s.get("logStreamName") or ""),
                                log_group_name=log_group_name,
                                region=reg,
                                last_event_timestamp=datetime.fromtimestamp(le / 1000.0, tz=UTC)
                                if le
                                else None,
                                last_ingestion_time=datetime.fromtimestamp(li / 1000.0, tz=UTC)
                                if li
                                else None,
                            )
                        )

                    filter_payload: dict[str, Any] = {
                        "logGroupName": log_group_name,
                        "limit": max(1, min(limit, 100)),
                    }
                    if log_stream_name:
                        filter_payload["logStreamNames"] = [log_stream_name]
                    if start_time:
                        filter_payload["startTime"] = int(start_time.timestamp() * 1000)
                    if end_time:
                        filter_payload["endTime"] = int(end_time.timestamp() * 1000)
                    if search_query:
                        filter_payload["filterPattern"] = search_query
                    if next_token:
                        filter_payload["nextToken"] = next_token

                    ev_res = await self._post_json_target(
                        client,
                        creds,
                        service="logs",
                        region=reg,
                        target="Logs_20140328.FilterLogEvents",
                        payload=filter_payload,
                    )
                    out_next_token = ev_res.get("nextToken")
                    cutoff_30d = datetime.now(UTC) - timedelta(days=30)
                    for ev in ev_res.get("events") or []:
                        ts_ms = ev.get("timestamp") or 0
                        ing_ms = ev.get("ingestionTime")
                        ts_dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=UTC)
                        msg = redact_log_message(str(ev.get("message") or ""))
                        sev = (
                            "ERROR"
                            if "ERROR" in msg.upper() or "EXCEPTION" in msg.upper()
                            else "WARN"
                            if "WARN" in msg.upper()
                            else "INFO"
                        )
                        events.append(
                            AwsLogEventItem(
                                event_id=ev.get("eventId"),
                                timestamp=ts_dt,
                                ingestion_time=datetime.fromtimestamp(ing_ms / 1000.0, tz=UTC)
                                if ing_ms
                                else None,
                                log_group_name=log_group_name,
                                log_stream_name=str(
                                    ev.get("logStreamName") or log_stream_name or ""
                                ),
                                region=reg,
                                severity=sev,
                                message_redacted=msg,
                                is_historical=ts_dt < cutoff_30d,
                            )
                        )
                except Exception as exc:
                    restrictions.append(
                        f"Log retrieval for {log_group_name}: {_sanitize_aws_error(str(exc))}"
                    )

        return AwsLogsResponse(
            account_id=creds.account_id,
            connection_id=connection_id,
            scanned_regions=target_regions,
            log_groups=groups,
            log_streams=streams,
            events=events,
            next_token=out_next_token,
            access_restrictions=restrictions,
            last_synced_at=datetime.now(UTC),
        )

    # ------------------------------------------------------------------
    # 3. CloudTrail LookupEvents (Management Audit Timeline)
    # ------------------------------------------------------------------

    async def get_cloudtrail_events(
        self,
        db: AsyncSession,
        creds: AwsCredentials,
        *,
        owner_key: str,
        tenant_id: str,
        connection_id: str,
        regions: list[str] | None = None,
        max_results: int = 25,
    ) -> AwsCloudTrailResponse:
        target_regions = [r for r in (regions or list(VERIFIED_AWS_REGIONS)) if r]
        seen_ids: set[str] = set()
        items: list[AwsCloudTrailEventItem] = []

        async with httpx.AsyncClient(**self._client_kwargs(creds)) as client:
            for reg in target_regions:
                try:
                    res = await self._post_json_target(
                        client,
                        creds,
                        service="cloudtrail",
                        region=reg,
                        target="CloudTrail_20131101.LookupEvents",
                        payload={"MaxResults": max(1, min(max_results, 50))},
                    )
                    for ev in res.get("Events") or []:
                        eid = str(ev.get("EventId") or "")
                        if not eid or eid in seen_ids:
                            continue
                        seen_ids.add(eid)
                        raw_ro = ev.get("ReadOnly")
                        ro_bool = (
                            True
                            if str(raw_ro).lower() == "true"
                            else False
                            if str(raw_ro).lower() == "false"
                            else None
                        )
                        cls_val: Literal["read_only", "mutation", "unknown"] = (
                            "read_only"
                            if ro_bool is True
                            else "mutation"
                            if ro_bool is False
                            else "unknown"
                        )
                        ev_time = datetime.fromtimestamp(float(ev.get("EventTime") or 0), tz=UTC)
                        resources = [
                            {
                                "type": str(r.get("ResourceType") or ""),
                                "name": str(r.get("ResourceName") or ""),
                            }
                            for r in (ev.get("Resources") or [])
                        ]
                        item = AwsCloudTrailEventItem(
                            event_id=eid,
                            event_name=str(ev.get("EventName") or ""),
                            event_source=str(ev.get("EventSource") or ""),
                            event_time=ev_time,
                            region=reg,
                            read_only=ro_bool,
                            classification=cls_val,
                            actor=ev.get("Username"),
                            error_code=ev.get("ErrorCode"),
                            resources=resources,
                        )
                        items.append(item)
                        await self._persist_cloudtrail_event(
                            db,
                            owner_key=owner_key,
                            tenant_id=tenant_id,
                            connection_id=connection_id,
                            account_id=creds.account_id,
                            item=item,
                        )
                except Exception as exc:
                    logger.warning(
                        "cloudtrail_lookup_failed", region=reg, error=_sanitize_aws_error(str(exc))
                    )

        await db.commit()
        items.sort(key=lambda x: x.event_time, reverse=True)
        return AwsCloudTrailResponse(
            account_id=creds.account_id,
            connection_id=connection_id,
            scanned_regions=target_regions,
            events=items,
            last_synced_at=datetime.now(UTC),
        )

    # ------------------------------------------------------------------
    # 4. Amazon Bedrock Token Economics (eu-north-1)
    # ------------------------------------------------------------------

    async def get_bedrock_observability(
        self,
        creds: AwsCredentials,
        *,
        connection_id: str,
        region: str = "eu-north-1",
    ) -> AwsBedrockObservabilityResponse:
        log_group = "/aws/bedrock/finops-telemetry"
        log_stream = "aws/bedrock/modelinvocations"
        logging_configured = False
        models_map: dict[str, AwsBedrockModelUsageItem] = {}

        async with httpx.AsyncClient(**self._client_kwargs(creds)) as client:
            try:
                lg_res = await self._post_json_target(
                    client,
                    creds,
                    service="logs",
                    region=region,
                    target="Logs_20140328.DescribeLogGroups",
                    payload={"logGroupNamePrefix": log_group, "limit": 5},
                )
                logging_configured = any(
                    g.get("logGroupName") == log_group for g in (lg_res.get("logGroups") or [])
                )
            except Exception:
                logging_configured = False

            if logging_configured:
                try:
                    ev_res = await self._post_json_target(
                        client,
                        creds,
                        service="logs",
                        region=region,
                        target="Logs_20140328.GetLogEvents",
                        payload={
                            "logGroupName": log_group,
                            "logStreamName": log_stream,
                            "limit": 50,
                            "startFromHead": False,
                        },
                    )
                    for ev in ev_res.get("events") or []:
                        raw_msg = str(ev.get("message") or "")
                        parsed_item = self._extract_bedrock_operational_fields(
                            raw_msg, ev.get("timestamp"), region
                        )
                        if parsed_item is not None:
                            m = models_map.get(parsed_item.model_id)
                            if m is None:
                                models_map[parsed_item.model_id] = parsed_item
                            else:
                                m.requests_count += parsed_item.requests_count
                                m.error_count += parsed_item.error_count
                                if parsed_item.input_tokens is not None:
                                    m.input_tokens = (
                                        m.input_tokens or 0
                                    ) + parsed_item.input_tokens
                                if parsed_item.output_tokens is not None:
                                    m.output_tokens = (
                                        m.output_tokens or 0
                                    ) + parsed_item.output_tokens
                except Exception:
                    pass

        models_list = list(models_map.values())
        usage_observed = len(models_list) > 0
        total_in = sum((m.input_tokens or 0) for m in models_list) if usage_observed else None
        total_out = sum((m.output_tokens or 0) for m in models_list) if usage_observed else None
        total_reqs = sum(m.requests_count for m in models_list)
        total_errs = sum(m.error_count for m in models_list)

        msg = (
            f"Observed {total_reqs} Bedrock invocation(s) in {region}."
            if usage_observed
            else (
                "Amazon Bedrock invocation logging is configured (/aws/bedrock/finops-telemetry), "
                "but genuine model usage has not been observed."
                if logging_configured
                else "Amazon Bedrock invocation logging is not yet configured in this region."
            )
        )
        return AwsBedrockObservabilityResponse(
            account_id=creds.account_id,
            connection_id=connection_id,
            region=region,
            logging_configured=logging_configured,
            log_group_name=log_group,
            log_stream_name=log_stream,
            native_cloudwatch_metrics_available=False,
            usage_observed=usage_observed,
            total_input_tokens=total_in,
            total_output_tokens=total_out,
            total_requests=total_reqs,
            total_errors=total_errs,
            models=models_list,
            status_message=msg,
            limitations=[
                "Native AWS/Bedrock and AWS/BedrockMantle CloudWatch metrics returned empty arrays in eu-north-1.",
                "Raw prompts and model responses are never stored or transmitted.",
                "Databricks Model Serving endpoints are tracked separately and never classified as Amazon Bedrock.",
            ],
            last_synced_at=datetime.now(UTC),
        )

    @staticmethod
    def _extract_bedrock_operational_fields(
        raw_msg: str, ts_ms: int | None, region: str
    ) -> AwsBedrockModelUsageItem | None:
        """Extract ONLY operational metadata from genuine Bedrock invocation logs; ignore validation events."""
        try:
            payload = json.loads(raw_msg)
        except Exception:
            return None
        if not isinstance(payload, dict):
            return None
        # Ignore logging validation / test events
        if (
            payload.get("schemaType") == "ModelInvocationLogTest"
            or payload.get("eventType") == "LoggingValidation"
        ):
            return None
        model_id = payload.get("modelId")
        if not model_id or not isinstance(model_id, str):
            return None
        in_tok = (
            payload.get("input", {}).get("inputTokenCount")
            if isinstance(payload.get("input"), dict)
            else payload.get("inputTokenCount")
        )
        out_tok = (
            payload.get("output", {}).get("outputTokenCount")
            if isinstance(payload.get("output"), dict)
            else payload.get("outputTokenCount")
        )
        lat = payload.get("invocationLatency")
        has_err = bool(payload.get("errorCode") or payload.get("errorMessage"))
        ts_dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=UTC) if ts_ms else None
        return AwsBedrockModelUsageItem(
            model_id=model_id,
            region=region,
            input_tokens=int(in_tok) if isinstance(in_tok, (int, float)) else None,
            output_tokens=int(out_tok) if isinstance(out_tok, (int, float)) else None,
            requests_count=1,
            error_count=1 if has_err else 0,
            avg_latency_ms=float(lat) if isinstance(lat, (int, float)) else None,
            last_observed_at=ts_dt,
        )

    # ------------------------------------------------------------------
    # 5. Persistence & Bounded Cost Governance Plan
    # ------------------------------------------------------------------

    async def _persist_metric_series(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        tenant_id: str,
        connection_id: str,
        account_id: str,
        series_list: list[AwsNetworkMetricSeries],
    ) -> None:
        for s in series_list:
            d_hash = _dimensions_hash(s.dimensions)
            for pt in s.datapoints:
                existing = (
                    (
                        await db.execute(
                            select(AwsObservabilityMetricPointModel).where(
                                AwsObservabilityMetricPointModel.owner_key == owner_key,
                                AwsObservabilityMetricPointModel.connection_id == connection_id,
                                AwsObservabilityMetricPointModel.region == s.region,
                                AwsObservabilityMetricPointModel.resource_id == s.resource_id,
                                AwsObservabilityMetricPointModel.namespace == s.namespace,
                                AwsObservabilityMetricPointModel.metric_name == s.metric_name,
                                AwsObservabilityMetricPointModel.dimensions_hash == d_hash,
                                AwsObservabilityMetricPointModel.bucket_timestamp == pt.timestamp,
                                AwsObservabilityMetricPointModel.statistic == s.statistic,
                            )
                        )
                    )
                    .scalars()
                    .first()
                )
                if existing is None:
                    db.add(
                        AwsObservabilityMetricPointModel(
                            id=uuid.uuid4(),
                            tenant_id=tenant_id,
                            owner_key=owner_key,
                            connection_id=connection_id,
                            account_id=account_id,
                            region=s.region,
                            resource_id=s.resource_id,
                            namespace=s.namespace,
                            metric_name=s.metric_name,
                            dimensions_hash=d_hash,
                            dimensions_json=s.dimensions,
                            bucket_timestamp=pt.timestamp,
                            statistic=s.statistic,
                            unit=pt.unit,
                            value=pt.value,
                            collection_status=s.collection_status,
                        )
                    )
        await db.commit()

    async def _persist_cloudtrail_event(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        tenant_id: str,
        connection_id: str,
        account_id: str,
        item: AwsCloudTrailEventItem,
    ) -> None:
        existing = (
            (
                await db.execute(
                    select(AwsCloudTrailEventModel).where(
                        AwsCloudTrailEventModel.owner_key == owner_key,
                        AwsCloudTrailEventModel.connection_id == connection_id,
                        AwsCloudTrailEventModel.region == item.region,
                        AwsCloudTrailEventModel.event_id == item.event_id,
                    )
                )
            )
            .scalars()
            .first()
        )
        if existing is None:
            db.add(
                AwsCloudTrailEventModel(
                    id=uuid.uuid4(),
                    tenant_id=tenant_id,
                    owner_key=owner_key,
                    connection_id=connection_id,
                    account_id=account_id,
                    region=item.region,
                    event_id=item.event_id,
                    event_name=item.event_name,
                    event_source=item.event_source,
                    event_time=item.event_time,
                    read_only=item.read_only,
                    actor=item.actor,
                    error_code=item.error_code,
                    resources_json=item.resources,
                )
            )

    async def _load_persisted_network(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        connection_id: str,
        account_id: str,
        regions: list[str],
    ) -> AwsNetworkIntelligenceResponse | None:
        rows = (
            (
                await db.execute(
                    select(AwsObservabilityMetricPointModel).where(
                        AwsObservabilityMetricPointModel.owner_key == owner_key,
                        AwsObservabilityMetricPointModel.connection_id == connection_id,
                        AwsObservabilityMetricPointModel.region.in_(regions),
                    )
                )
            )
            .scalars()
            .all()
        )
        if not rows:
            return None

        grouped: dict[tuple[str, str, str, str, str], list[AwsObservabilityMetricPointModel]] = {}
        for r in rows:
            grouped.setdefault(
                (r.region, r.resource_id, r.namespace, r.metric_name, r.statistic), []
            ).append(r)

        nat_map: dict[tuple[str, str], list[AwsNetworkMetricSeries]] = {}
        ep_map: dict[tuple[str, str], list[AwsNetworkMetricSeries]] = {}
        for (reg, res_id, ns, m_name, stat), pts_rows in grouped.items():
            pts_rows.sort(key=lambda x: x.bucket_timestamp)
            series = AwsNetworkMetricSeries(
                resource_id=res_id,
                resource_type="AWS::EC2::NatGateway"
                if ns == "AWS/NATGateway"
                else "AWS::EC2::VPCEndpoint",
                region=reg,
                namespace=ns,
                metric_name=m_name,
                dimensions=dict(pts_rows[0].dimensions_json or {}),
                dimension_scope="gateway" if ns == "AWS/NATGateway" else "endpoint",
                statistic=stat,
                raw_unit=pts_rows[0].unit,
                collection_status="CACHED",
                datapoints=[
                    AwsMetricPointOut(
                        timestamp=p.bucket_timestamp,
                        value=p.value,
                        unit=p.unit,
                        statistic=p.statistic,
                    )
                    for p in pts_rows
                ],
            )
            if ns == "AWS/NATGateway":
                nat_map.setdefault((reg, res_id), []).append(series)
            elif ns == "AWS/PrivateLinkEndpoints":
                ep_map.setdefault((reg, res_id), []).append(series)

        nats = [
            AwsNatGatewayItem(
                nat_gateway_id=res_id,
                vpc_id="",
                region=reg,
                state="available",
                utilization_classification=self._classify_nat_utilization(m_list),
                metrics=m_list,
            )
            for (reg, res_id), m_list in nat_map.items()
        ]
        eps = [
            AwsVpcEndpointItem(
                vpc_endpoint_id=res_id,
                vpc_id=m_list[0].dimensions.get("VPC Id", ""),
                region=reg,
                service_name=m_list[0].dimensions.get("Service Name", ""),
                vpc_endpoint_type="Interface",
                state="available",
                is_privatelink_interface=True,
                metrics=m_list,
            )
            for (reg, res_id), m_list in ep_map.items()
        ]
        recs = self._build_network_recommendations(nats, eps, [], 0)
        return AwsNetworkIntelligenceResponse(
            account_id=account_id,
            connection_id=connection_id,
            scanned_regions=regions,
            nat_gateways=nats,
            vpc_endpoints=eps,
            recommendations=recs,
            data_source="persisted_cache",
            last_synced_at=max(r.collected_at for r in rows),
        )

    @staticmethod
    def get_cost_plan(
        account_id: str, regions: list[str] | None = None
    ) -> AwsObservabilityCostPlanResponse:
        target_regions = regions or list(VERIFIED_AWS_REGIONS)
        return AwsObservabilityCostPlanResponse(
            account_id=account_id,
            regions=target_regions,
            operations=[
                {
                    "api": "ec2:DescribeNatGateways, DescribeVpcEndpoints, DescribeFlowLogs, DescribeNetworkInterfaces",
                    "regions": target_regions,
                    "max_requests": 8,
                    "estimated_charge": "$0.00 (free EC2 read-only describe APIs)",
                },
                {
                    "api": "cloudwatch:GetMetricStatistics (AWS/NATGateway & AWS/PrivateLinkEndpoints)",
                    "regions": target_regions,
                    "max_requests": 17,
                    "estimated_charge": "< $0.001 (free tier covers up to 1M CloudWatch API requests/month)",
                },
                {
                    "api": "logs:DescribeLogGroups, DescribeLogStreams, FilterLogEvents, GetLogEvents",
                    "regions": target_regions,
                    "max_requests": 6,
                    "estimated_charge": "$0.00 (Logs Insights is not used automatically)",
                },
                {
                    "api": "cloudtrail:LookupEvents",
                    "regions": target_regions,
                    "max_requests": 2,
                    "estimated_charge": "$0.00 (management event lookup)",
                },
            ],
            estimated_total_cost_usd="< $0.01 (within AWS Free Tier)",
            requires_explicit_refresh=True,
            notes=[
                "Cached PostgreSQL telemetry is served by default; live AWS calls occur only on explicit refresh.",
                "Cost Explorer and Logs Insights are NOT triggered automatically on page load.",
            ],
        )
