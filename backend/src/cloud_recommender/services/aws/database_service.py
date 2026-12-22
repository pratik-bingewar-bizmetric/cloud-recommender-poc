"""Phase D9.6.2B: AWS Database Inventory, Redshift Serverless, CloudWatch & Governance Service."""

from __future__ import annotations

import hashlib
import json
import os
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.db.models import (
    AwsDatabaseRecoveryPointModel,
    AwsDatabaseResourceModel,
    AwsObservabilityMetricPointModel,
)
from cloud_recommender.schemas.aws_databases import (
    AwsDatabaseCostSummary,
    AwsDatabaseGovernanceFinding,
    AwsDatabaseIntelligenceResponse,
    AwsDatabaseRecoveryPointItem,
    AwsDatabaseResourceItem,
    AwsDatabaseServiceRegionStatus,
    AwsRedshiftMetricDescriptor,
    AwsRedshiftMetricPoint,
    AwsRedshiftMetricSeries,
    AwsRedshiftServerlessNamespaceItem,
    AwsRedshiftServerlessWorkgroupItem,
    AwsRedshiftUsageLimitItem,
    DatabaseDiscoveryStatus,
)
from cloud_recommender.services.aws.auth_service import AwsCredentials, _sanitize_aws_error
from cloud_recommender.services.aws.sigv4 import sign_aws_request

logger = structlog.get_logger(__name__)

VERIFIED_AWS_REGIONS: tuple[str, ...] = ("us-east-1", "eu-north-1")

# Redshift Serverless CloudWatch metric specs: (metric_name, default_statistic, unit_semantics)
REDSHIFT_WORKGROUP_METRIC_SPECS: tuple[tuple[str, str, str], ...] = (
    ("ComputeCapacity", "Average", "RPU"),
    ("ComputeSeconds", "Sum", "RPU-seconds consumed (divide by 3600 for RPU-hours)"),
    ("ChargedSeconds", "Sum", "RPU-seconds billed (divide by 3600 for RPU-hours)"),
    ("DatabaseConnections", "Average", "Count"),
)

REDSHIFT_NAMESPACE_METRIC_SPECS: tuple[tuple[str, str, str], ...] = (
    ("DataStorage", "Average", "Bytes / MB per AWS/Redshift-Serverless unit"),
    ("RedshiftManagedStorageBilledUsedSpace", "Average", "Billed RMS space"),
    ("RedshiftManagedStorageDsUsedSpace", "Average", "RMS DS space"),
    ("TotalTableCount", "Maximum", "Count"),
)


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _dimensions_hash(dims: dict[str, str]) -> str:
    canonical = json.dumps(dict(sorted(dims.items())), separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


def _classify_aws_error(exc: Exception) -> DatabaseDiscoveryStatus:
    msg = str(exc).lower()
    if (
        "accessdenied" in msg
        or "unauthorized" in msg
        or "403" in msg
        or "not in the approved" in msg
    ):
        return "ACCESS_RESTRICTED"
    if "invalidaction" in msg or "unsupported" in msg or "not supported" in msg or "opt-in" in msg:
        return "UNSUPPORTED_REGION"
    return "API_ERROR"


class AwsDatabaseIntelligenceService:
    """Read-only AWS database & Redshift Serverless discovery, monitoring, and governance."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def _client_kwargs(self) -> dict[str, Any]:
        ca_bundle = (
            getattr(self.settings, "ssl_ca_bundle", None)
            or os.getenv("REQUESTS_CA_BUNDLE")
            or os.getenv("SSL_CERT_FILE")
        )
        kwargs: dict[str, Any] = {"timeout": 20.0}
        if ca_bundle and os.path.exists(ca_bundle):
            kwargs["verify"] = ca_bundle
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
        endpoint_service_prefix: str | None = None,
    ) -> dict[str, Any]:
        host_prefix = endpoint_service_prefix or service
        endpoint = f"https://{host_prefix}.{region}.amazonaws.com/"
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
    # Public Entry Point
    # ------------------------------------------------------------------

    async def get_database_intelligence(
        self,
        db: AsyncSession,
        creds: AwsCredentials | None,
        *,
        owner_key: str,
        tenant_id: str,
        connection_id: str,
        account_id: str,
        regions: list[str] | None = None,
        refresh: bool = False,
        include_metrics: bool = False,
    ) -> AwsDatabaseIntelligenceResponse:
        target_regions = [r for r in (regions or list(VERIFIED_AWS_REGIONS)) if r]
        if not refresh:
            cached = await self._load_persisted_intelligence(
                db,
                owner_key=owner_key,
                connection_id=connection_id,
                account_id=account_id,
                regions=target_regions,
            )
            if cached is not None:
                return cached

        if creds is None:
            return AwsDatabaseIntelligenceResponse(
                account_id=account_id,
                connection_id=connection_id,
                scanned_regions=target_regions,
                data_source="persisted_cache",
                cost_summary=self._build_cost_summary(account_id),
                access_restrictions=[
                    "AWS credentials are unavailable; refresh requires active read-only credentials."
                ],
            )

        matrix: list[AwsDatabaseServiceRegionStatus] = []
        other_resources: list[AwsDatabaseResourceItem] = []
        workgroups: list[AwsRedshiftServerlessWorkgroupItem] = []
        namespaces: list[AwsRedshiftServerlessNamespaceItem] = []
        usage_limits: list[AwsRedshiftUsageLimitItem] = []
        recovery_points: list[AwsDatabaseRecoveryPointItem] = []
        snapshots: list[AwsDatabaseRecoveryPointItem] = []
        descriptors: list[AwsRedshiftMetricDescriptor] = []
        metric_series: list[AwsRedshiftMetricSeries] = []
        restrictions: list[str] = []

        async with httpx.AsyncClient(**self._client_kwargs()) as client:
            for reg in target_regions:
                # 1. Non-serverless DB adapters (RDS, Aurora, DocumentDB, DynamoDB, Redshift provisioned, ElastiCache, MemoryDB)
                await self._probe_standard_databases(
                    client,
                    creds,
                    region=reg,
                    matrix=matrix,
                    resources_out=other_resources,
                    restrictions=restrictions,
                )

                # 2. Redshift Serverless (workgroups, namespaces, usage limits, recovery points, snapshots, tags)
                (
                    reg_wgs,
                    reg_nss,
                    reg_limits,
                    reg_rps,
                    reg_snaps,
                ) = await self._probe_redshift_serverless(
                    client,
                    creds,
                    region=reg,
                    matrix=matrix,
                    restrictions=restrictions,
                )
                workgroups.extend(reg_wgs)
                namespaces.extend(reg_nss)
                usage_limits.extend(reg_limits)
                recovery_points.extend(reg_rps)
                snapshots.extend(reg_snaps)

                # 3. CloudWatch Redshift Serverless Metric Descriptors (+ approved datapoints)
                if reg_wgs or reg_nss:
                    reg_desc, reg_series = await self._probe_redshift_cloudwatch(
                        client,
                        creds,
                        region=reg,
                        include_metrics=include_metrics,
                        restrictions=restrictions,
                    )
                    descriptors.extend(reg_desc)
                    metric_series.extend(reg_series)

        charged_present = any(d.metric_name == "ChargedSeconds" for d in descriptors)
        cost_summary = self._build_cost_summary(account_id)
        findings = self._build_governance_findings(
            workgroups=workgroups,
            namespaces=namespaces,
            usage_limits=usage_limits,
            metric_series=metric_series,
            include_metrics=include_metrics,
        )

        now = datetime.now(UTC)
        await self._persist_intelligence(
            db,
            owner_key=owner_key,
            tenant_id=tenant_id,
            connection_id=connection_id,
            account_id=account_id,
            other_resources=other_resources,
            workgroups=workgroups,
            namespaces=namespaces,
            usage_limits=usage_limits,
            recovery_points=recovery_points,
            snapshots=snapshots,
            metric_series=metric_series,
            synced_at=now,
        )

        return AwsDatabaseIntelligenceResponse(
            account_id=account_id,
            connection_id=connection_id,
            scanned_regions=target_regions,
            data_source="live_aws_sdk",
            service_region_matrix=matrix,
            other_database_resources=other_resources,
            redshift_workgroups=workgroups,
            redshift_namespaces=namespaces,
            redshift_usage_limits=usage_limits,
            recovery_points=recovery_points,
            snapshots=snapshots,
            metric_descriptors=descriptors,
            metric_series=metric_series,
            charged_seconds_descriptor_present=charged_present,
            cost_summary=cost_summary,
            governance_findings=findings,
            access_restrictions=restrictions,
            last_synced_at=now,
        )

    # ------------------------------------------------------------------
    # 1. Standard Database Discovery Adapters
    # ------------------------------------------------------------------

    async def _probe_standard_databases(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        *,
        region: str,
        matrix: list[AwsDatabaseServiceRegionStatus],
        resources_out: list[AwsDatabaseResourceItem],
        restrictions: list[str],
    ) -> None:
        # RDS Instances
        await self._probe_query_list(
            client,
            creds,
            service="rds",
            display_service="rds",
            region=region,
            action="DescribeDBInstances",
            version="2014-10-31",
            item_tag="DBInstance",
            id_tag="DBInstanceIdentifier",
            arn_tag="DBInstanceArn",
            status_tag="DBInstanceStatus",
            resource_type="db_instance",
            matrix=matrix,
            resources_out=resources_out,
            restrictions=restrictions,
        )
        # Aurora / RDS Clusters (distinguish docdb vs aurora by Engine if any exist)
        try:
            xml_txt = await self._post_query(
                client,
                creds,
                service="rds",
                region=region,
                params={"Action": "DescribeDBClusters", "Version": "2014-10-31"},
            )
            root = ET.fromstring(xml_txt)
            aurora_cnt = 0
            docdb_cnt = 0
            for elem in root.iter():
                if _strip_ns(elem.tag) == "DBCluster":
                    cid = self._xml_child(elem, "DBClusterIdentifier") or "unknown"
                    eng = (self._xml_child(elem, "Engine") or "").lower()
                    svc_name = "docdb" if "docdb" in eng else "aurora"
                    if svc_name == "docdb":
                        docdb_cnt += 1
                    else:
                        aurora_cnt += 1
                    resources_out.append(
                        AwsDatabaseResourceItem(
                            service=svc_name,
                            resource_type="db_cluster",
                            resource_id=cid,
                            resource_name=cid,
                            resource_arn=self._xml_child(elem, "DBClusterArn"),
                            region=region,
                            status=self._xml_child(elem, "Status") or "unknown",
                            metadata={"engine": eng},
                        )
                    )
            matrix.append(
                AwsDatabaseServiceRegionStatus(
                    service="aurora",
                    region=region,
                    status="DISCOVERED" if aurora_cnt else "NO_RESOURCES_IN_VERIFIED_SCOPE",
                    resource_count=aurora_cnt,
                )
            )
            matrix.append(
                AwsDatabaseServiceRegionStatus(
                    service="docdb",
                    region=region,
                    status="DISCOVERED" if docdb_cnt else "NO_RESOURCES_IN_VERIFIED_SCOPE",
                    resource_count=docdb_cnt,
                )
            )
        except Exception as exc:
            st = _classify_aws_error(exc)
            restrictions.append(f"aurora/docdb DescribeDBClusters in {region}: {exc}")
            matrix.append(
                AwsDatabaseServiceRegionStatus(
                    service="aurora", region=region, status=st, detail=str(exc)
                )
            )
            matrix.append(
                AwsDatabaseServiceRegionStatus(
                    service="docdb", region=region, status=st, detail=str(exc)
                )
            )

        # Redshift Provisioned
        await self._probe_query_list(
            client,
            creds,
            service="redshift",
            display_service="redshift",
            region=region,
            action="DescribeClusters",
            version="2012-12-01",
            item_tag="Cluster",
            id_tag="ClusterIdentifier",
            arn_tag=None,
            status_tag="ClusterStatus",
            resource_type="redshift_cluster",
            matrix=matrix,
            resources_out=resources_out,
            restrictions=restrictions,
        )

        # ElastiCache
        await self._probe_query_list(
            client,
            creds,
            service="elasticache",
            display_service="elasticache",
            region=region,
            action="DescribeCacheClusters",
            version="2015-02-02",
            item_tag="CacheCluster",
            id_tag="CacheClusterId",
            arn_tag="ARN",
            status_tag="CacheClusterStatus",
            resource_type="cache_cluster",
            matrix=matrix,
            resources_out=resources_out,
            restrictions=restrictions,
        )

        # DynamoDB
        try:
            res = await self._post_json_target(
                client,
                creds,
                service="dynamodb",
                region=region,
                target="DynamoDB_20120810.ListTables",
                payload={"Limit": 100},
                content_type="application/x-amz-json-1.0",
            )
            tables = res.get("TableNames") or []
            for t in tables:
                resources_out.append(
                    AwsDatabaseResourceItem(
                        service="dynamodb",
                        resource_type="table",
                        resource_id=str(t),
                        resource_name=str(t),
                        region=region,
                        status="ACTIVE",
                    )
                )
            matrix.append(
                AwsDatabaseServiceRegionStatus(
                    service="dynamodb",
                    region=region,
                    status="DISCOVERED" if tables else "NO_RESOURCES_IN_VERIFIED_SCOPE",
                    resource_count=len(tables),
                )
            )
        except Exception as exc:
            st = _classify_aws_error(exc)
            restrictions.append(f"dynamodb ListTables in {region}: {exc}")
            matrix.append(
                AwsDatabaseServiceRegionStatus(
                    service="dynamodb", region=region, status=st, detail=str(exc)
                )
            )

        # MemoryDB
        try:
            res = await self._post_json_target(
                client,
                creds,
                service="memorydb",
                region=region,
                target="AmazonMemoryDB.DescribeClusters",
                payload={"MaxResults": 50},
                endpoint_service_prefix="memory-db",
            )
            clusters = res.get("Clusters") or []
            for c in clusters:
                cname = str(c.get("Name") or "unknown")
                resources_out.append(
                    AwsDatabaseResourceItem(
                        service="memorydb",
                        resource_type="memorydb_cluster",
                        resource_id=cname,
                        resource_name=cname,
                        resource_arn=c.get("ARN"),
                        region=region,
                        status=str(c.get("Status") or "unknown"),
                    )
                )
            matrix.append(
                AwsDatabaseServiceRegionStatus(
                    service="memorydb",
                    region=region,
                    status="DISCOVERED" if clusters else "NO_RESOURCES_IN_VERIFIED_SCOPE",
                    resource_count=len(clusters),
                )
            )
        except Exception as exc:
            st = _classify_aws_error(exc)
            restrictions.append(f"memorydb DescribeClusters in {region}: {exc}")
            matrix.append(
                AwsDatabaseServiceRegionStatus(
                    service="memorydb", region=region, status=st, detail=str(exc)
                )
            )

    async def _probe_query_list(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        *,
        service: str,
        display_service: str,
        region: str,
        action: str,
        version: str,
        item_tag: str,
        id_tag: str,
        arn_tag: str | None,
        status_tag: str,
        resource_type: str,
        matrix: list[AwsDatabaseServiceRegionStatus],
        resources_out: list[AwsDatabaseResourceItem],
        restrictions: list[str],
    ) -> None:
        try:
            xml_txt = await self._post_query(
                client,
                creds,
                service=service,
                region=region,
                params={"Action": action, "Version": version},
            )
            root = ET.fromstring(xml_txt)
            cnt = 0
            for elem in root.iter():
                if _strip_ns(elem.tag) == item_tag:
                    cnt += 1
                    rid = self._xml_child(elem, id_tag) or "unknown"
                    resources_out.append(
                        AwsDatabaseResourceItem(
                            service=display_service,
                            resource_type=resource_type,
                            resource_id=rid,
                            resource_name=rid,
                            resource_arn=self._xml_child(elem, arn_tag) if arn_tag else None,
                            region=region,
                            status=self._xml_child(elem, status_tag) or "unknown",
                        )
                    )
            matrix.append(
                AwsDatabaseServiceRegionStatus(
                    service=display_service,
                    region=region,
                    status="DISCOVERED" if cnt else "NO_RESOURCES_IN_VERIFIED_SCOPE",
                    resource_count=cnt,
                )
            )
        except Exception as exc:
            st = _classify_aws_error(exc)
            restrictions.append(f"{display_service} {action} in {region}: {exc}")
            matrix.append(
                AwsDatabaseServiceRegionStatus(
                    service=display_service, region=region, status=st, detail=str(exc)
                )
            )

    @staticmethod
    def _xml_child(elem: ET.Element, name: str) -> str | None:
        for ch in elem:
            if _strip_ns(ch.tag) == name and ch.text:
                return ch.text.strip()
        return None

    # ------------------------------------------------------------------
    # 2. Redshift Serverless Discovery
    # ------------------------------------------------------------------

    async def _probe_redshift_serverless(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        *,
        region: str,
        matrix: list[AwsDatabaseServiceRegionStatus],
        restrictions: list[str],
    ) -> tuple[
        list[AwsRedshiftServerlessWorkgroupItem],
        list[AwsRedshiftServerlessNamespaceItem],
        list[AwsRedshiftUsageLimitItem],
        list[AwsDatabaseRecoveryPointItem],
        list[AwsDatabaseRecoveryPointItem],
    ]:
        wgs: list[AwsRedshiftServerlessWorkgroupItem] = []
        nss: list[AwsRedshiftServerlessNamespaceItem] = []
        limits: list[AwsRedshiftUsageLimitItem] = []
        rps: list[AwsDatabaseRecoveryPointItem] = []
        snaps: list[AwsDatabaseRecoveryPointItem] = []

        try:
            wg_resp = await self._post_json_target(
                client,
                creds,
                service="redshift-serverless",
                region=region,
                target="RedshiftServerless.ListWorkgroups",
                payload={"maxResults": 50},
            )
            raw_wgs = wg_resp.get("workgroups") or []
            for rw in raw_wgs:
                wg_name = str(rw.get("workgroupName") or "")
                detail = rw
                if wg_name:
                    try:
                        gw = await self._post_json_target(
                            client,
                            creds,
                            service="redshift-serverless",
                            region=region,
                            target="RedshiftServerless.GetWorkgroup",
                            payload={"workgroupName": wg_name},
                        )
                        detail = gw.get("workgroup") or rw
                    except Exception as exc:
                        restrictions.append(
                            f"redshift-serverless GetWorkgroup({wg_name}) in {region}: {exc}"
                        )

                cfg_map = {
                    str(p.get("parameterKey")): str(p.get("parameterValue"))
                    for p in (detail.get("configParameters") or [])
                    if isinstance(p, dict)
                }
                wg_arn = detail.get("workgroupArn")
                tags = await self._fetch_rs_tags(client, creds, region=region, resource_arn=wg_arn)
                wgs.append(
                    AwsRedshiftServerlessWorkgroupItem(
                        workgroup_id=str(detail.get("workgroupId") or wg_name),
                        workgroup_name=wg_name,
                        workgroup_arn=wg_arn,
                        namespace_name=detail.get("namespaceName"),
                        region=region,
                        status=str(detail.get("status") or "UNKNOWN"),
                        base_capacity_rpu=detail.get("baseCapacity"),
                        max_capacity_rpu=detail.get("maxCapacity"),
                        publicly_accessible=detail.get("publiclyAccessible"),
                        enhanced_vpc_routing=detail.get("enhancedVpcRouting"),
                        require_ssl=(cfg_map.get("require_ssl", "").lower() == "true")
                        if "require_ssl" in cfg_map
                        else None,
                        enable_user_activity_logging=(
                            cfg_map.get("enable_user_activity_logging", "").lower() == "true"
                        )
                        if "enable_user_activity_logging" in cfg_map
                        else None,
                        tags=tags,
                    )
                )

            ns_resp = await self._post_json_target(
                client,
                creds,
                service="redshift-serverless",
                region=region,
                target="RedshiftServerless.ListNamespaces",
                payload={"maxResults": 50},
            )
            raw_nss = ns_resp.get("namespaces") or []
            for rn in raw_nss:
                ns_name = str(rn.get("namespaceName") or "")
                detail = rn
                if ns_name:
                    try:
                        gn = await self._post_json_target(
                            client,
                            creds,
                            service="redshift-serverless",
                            region=region,
                            target="RedshiftServerless.GetNamespace",
                            payload={"namespaceName": ns_name},
                        )
                        detail = gn.get("namespace") or rn
                    except Exception as exc:
                        restrictions.append(
                            f"redshift-serverless GetNamespace({ns_name}) in {region}: {exc}"
                        )
                ns_arn = detail.get("namespaceArn")
                tags = await self._fetch_rs_tags(client, creds, region=region, resource_arn=ns_arn)
                # Strip adminPasswordSecretArn and adminUsername intentionally (never exposed)
                nss.append(
                    AwsRedshiftServerlessNamespaceItem(
                        namespace_id=str(detail.get("namespaceId") or ns_name),
                        namespace_name=ns_name,
                        namespace_arn=ns_arn,
                        region=region,
                        status=str(detail.get("status") or "UNKNOWN"),
                        db_name=detail.get("dbName"),
                        kms_key_id=detail.get("kmsKeyId"),
                        log_exports=[str(x) for x in (detail.get("logExports") or [])],
                        tags=tags,
                    )
                )

            if wgs or nss:
                try:
                    ul_resp = await self._post_json_target(
                        client,
                        creds,
                        service="redshift-serverless",
                        region=region,
                        target="RedshiftServerless.ListUsageLimits",
                        payload={"maxResults": 50},
                    )
                    for ul in ul_resp.get("usageLimits") or []:
                        limits.append(
                            AwsRedshiftUsageLimitItem(
                                usage_limit_id=str(ul.get("usageLimitId") or ""),
                                resource_arn=ul.get("resourceArn"),
                                usage_type=ul.get("usageType"),
                                amount_rpu_hours=ul.get("amount"),
                                period=ul.get("period"),
                                breach_action=ul.get("breachAction"),
                            )
                        )
                except Exception as exc:
                    restrictions.append(f"redshift-serverless ListUsageLimits in {region}: {exc}")

                try:
                    rp_resp = await self._post_json_target(
                        client,
                        creds,
                        service="redshift-serverless",
                        region=region,
                        target="RedshiftServerless.ListRecoveryPoints",
                        payload={"maxResults": 100},
                    )
                    for rp in rp_resp.get("recoveryPoints") or []:
                        rps.append(
                            AwsDatabaseRecoveryPointItem(
                                service="redshift-serverless",
                                region=region,
                                namespace_name=rp.get("namespaceName"),
                                item_type="recovery_point",
                                item_id=str(rp.get("recoveryPointId") or ""),
                                created_time=self._parse_ts(rp.get("recoveryPointCreateTime")),
                                total_size_mb=rp.get("totalSizeInMegaBytes"),
                            )
                        )
                except Exception as exc:
                    restrictions.append(
                        f"redshift-serverless ListRecoveryPoints in {region}: {exc}"
                    )

                try:
                    sn_resp = await self._post_json_target(
                        client,
                        creds,
                        service="redshift-serverless",
                        region=region,
                        target="RedshiftServerless.ListSnapshots",
                        payload={"maxResults": 100},
                    )
                    for sn in sn_resp.get("snapshots") or []:
                        snaps.append(
                            AwsDatabaseRecoveryPointItem(
                                service="redshift-serverless",
                                region=region,
                                namespace_name=sn.get("namespaceName"),
                                item_type="snapshot",
                                item_id=str(sn.get("snapshotName") or sn.get("snapshotArn") or ""),
                                status=sn.get("status"),
                                created_time=self._parse_ts(sn.get("snapshotCreateTime")),
                                total_size_mb=sn.get("totalBackupSizeInMegaBytes"),
                            )
                        )
                except Exception as exc:
                    restrictions.append(f"redshift-serverless ListSnapshots in {region}: {exc}")

            total_rs = len(wgs) + len(nss)
            matrix.append(
                AwsDatabaseServiceRegionStatus(
                    service="redshift-serverless",
                    region=region,
                    status="DISCOVERED" if total_rs else "NO_RESOURCES_IN_VERIFIED_SCOPE",
                    resource_count=total_rs,
                )
            )
        except Exception as exc:
            st = _classify_aws_error(exc)
            restrictions.append(f"redshift-serverless in {region}: {exc}")
            matrix.append(
                AwsDatabaseServiceRegionStatus(
                    service="redshift-serverless", region=region, status=st, detail=str(exc)
                )
            )
        return wgs, nss, limits, rps, snaps

    async def _fetch_rs_tags(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        *,
        region: str,
        resource_arn: str | None,
    ) -> list[dict[str, str]]:
        if not resource_arn:
            return []
        try:
            resp = await self._post_json_target(
                client,
                creds,
                service="redshift-serverless",
                region=region,
                target="RedshiftServerless.ListTagsForResource",
                payload={"resourceArn": resource_arn},
            )
            return [
                {"key": str(t.get("key") or ""), "value": str(t.get("value") or "")}
                for t in (resp.get("tags") or [])
                if isinstance(t, dict)
            ]
        except Exception:
            return []

    @staticmethod
    def _parse_ts(val: Any) -> datetime | None:
        if val is None:
            return None
        if isinstance(val, (int, float)):
            return datetime.fromtimestamp(float(val), tz=UTC)
        try:
            return datetime.fromisoformat(str(val).replace("Z", "+00:00"))
        except Exception:
            return None

    # ------------------------------------------------------------------
    # 3. CloudWatch Monitoring (AWS/Redshift-Serverless)
    # ------------------------------------------------------------------

    async def _probe_redshift_cloudwatch(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        *,
        region: str,
        include_metrics: bool,
        restrictions: list[str],
    ) -> tuple[list[AwsRedshiftMetricDescriptor], list[AwsRedshiftMetricSeries]]:
        descriptors: list[AwsRedshiftMetricDescriptor] = []
        series_out: list[AwsRedshiftMetricSeries] = []
        try:
            xml_txt = await self._post_query(
                client,
                creds,
                service="monitoring",
                region=region,
                params={
                    "Action": "ListMetrics",
                    "Version": "2010-08-01",
                    "Namespace": "AWS/Redshift-Serverless",
                },
            )
            root = ET.fromstring(xml_txt)
            for m in root.iter():
                if _strip_ns(m.tag) != "member":
                    continue
                m_name = self._xml_child(m, "MetricName")
                if not m_name:
                    continue
                dims: dict[str, str] = {}
                for dm in m.iter():
                    if _strip_ns(dm.tag) == "member":
                        dn = self._xml_child(dm, "Name")
                        dv = self._xml_child(dm, "Value")
                        if dn and dv:
                            dims[dn] = dv
                if not dims:
                    continue
                scope: Literal["workgroup", "namespace", "database"] = (
                    "database"
                    if "DatabaseName" in dims
                    else "workgroup"
                    if "Workgroup" in dims
                    else "namespace"
                )
                descriptors.append(
                    AwsRedshiftMetricDescriptor(
                        metric_name=m_name, dimensions=dims, dimension_scope=scope
                    )
                )
        except Exception as exc:
            restrictions.append(
                f"cloudwatch ListMetrics(AWS/Redshift-Serverless) in {region}: {exc}"
            )

        if not include_metrics:
            for d in descriptors:
                rid = d.dimensions.get("Workgroup") or d.dimensions.get("Namespace") or "unknown"
                series_out.append(
                    AwsRedshiftMetricSeries(
                        resource_id=rid,
                        region=region,
                        metric_name=d.metric_name,
                        dimensions=d.dimensions,
                        dimension_scope=d.dimension_scope,
                        statistic="Sum"
                        if d.metric_name in ("ComputeSeconds", "ChargedSeconds")
                        else "Average",
                        collection_status="APPROVAL_REQUIRED",
                        semantic_note="Explicit metric retrieval approval (include_metrics=true) required before fetching datapoints.",
                    )
                )
            return descriptors, series_out

        end_dt = datetime.now(UTC)
        start_dt = end_dt - timedelta(days=7)
        spec_lookup = {
            m: (stat, note)
            for m, stat, note in (
                *REDSHIFT_WORKGROUP_METRIC_SPECS,
                *REDSHIFT_NAMESPACE_METRIC_SPECS,
            )
        }

        for d in descriptors:
            stat, sem_note = spec_lookup.get(d.metric_name, ("Average", ""))
            rid = d.dimensions.get("Workgroup") or d.dimensions.get("Namespace") or "unknown"
            pts, unit = await self._get_metric_statistics(
                client,
                creds,
                region=region,
                metric_name=d.metric_name,
                dimensions=d.dimensions,
                statistic=stat,
                start_dt=start_dt,
                end_dt=end_dt,
            )
            series_out.append(
                AwsRedshiftMetricSeries(
                    resource_id=rid,
                    region=region,
                    metric_name=d.metric_name,
                    dimensions=d.dimensions,
                    dimension_scope=d.dimension_scope,
                    statistic=stat,
                    raw_unit=unit,
                    semantic_note=sem_note or None,
                    collection_status="LIVE" if pts else "NO_DATAPOINTS",
                    datapoints=pts,
                )
            )
        return descriptors, series_out

    async def _get_metric_statistics(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        *,
        region: str,
        metric_name: str,
        dimensions: dict[str, str],
        statistic: str,
        start_dt: datetime,
        end_dt: datetime,
    ) -> tuple[list[AwsRedshiftMetricPoint], str | None]:
        params: dict[str, str] = {
            "Action": "GetMetricStatistics",
            "Version": "2010-08-01",
            "Namespace": "AWS/Redshift-Serverless",
            "MetricName": metric_name,
            "StartTime": start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "EndTime": end_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "Period": "86400",
            "Statistics.member.1": statistic,
        }
        for idx, (k, v) in enumerate(dimensions.items(), start=1):
            params[f"Dimensions.member.{idx}.Name"] = k
            params[f"Dimensions.member.{idx}.Value"] = v
        try:
            xml_txt = await self._post_query(
                client, creds, service="monitoring", region=region, params=params
            )
        except Exception:
            return [], None

        root = ET.fromstring(xml_txt)
        pts: list[AwsRedshiftMetricPoint] = []
        raw_unit: str | None = None
        for dp in root.iter():
            if _strip_ns(dp.tag) != "member":
                continue
            ts_str = self._xml_child(dp, "Timestamp")
            val_str = self._xml_child(dp, statistic)
            if not ts_str or val_str is None:
                continue
            u = self._xml_child(dp, "Unit")
            if u:
                raw_unit = u
            val = float(val_str)
            rpu_hrs = (
                round(val / 3600.0, 4)
                if metric_name in ("ComputeSeconds", "ChargedSeconds")
                else None
            )
            pts.append(
                AwsRedshiftMetricPoint(
                    timestamp=datetime.fromisoformat(ts_str.replace("Z", "+00:00")),
                    value=val,
                    rpu_hours_equivalent=rpu_hrs,
                    unit=u,
                    statistic=statistic,
                )
            )
        pts.sort(key=lambda p: p.timestamp)
        return pts, raw_unit

    # ------------------------------------------------------------------
    # 4. Financial Intelligence & Advisory Governance
    # ------------------------------------------------------------------

    @staticmethod
    def _build_cost_summary(account_id: str) -> AwsDatabaseCostSummary:
        return AwsDatabaseCostSummary(
            account_id=account_id,
            billed_attribution_available=False,
            cost_source="persisted_cost_explorer_snapshot",
            attribution_notes=[
                "No live Cost Explorer query was executed automatically (requires explicit approval).",
                "Redshift Serverless billed cost is NOT estimated as baseCapacity * 24h.",
                "Recovery point sizes are NOT summed as independently billed storage.",
            ],
        )

    @staticmethod
    def _build_governance_findings(
        *,
        workgroups: list[AwsRedshiftServerlessWorkgroupItem],
        namespaces: list[AwsRedshiftServerlessNamespaceItem],
        usage_limits: list[AwsRedshiftUsageLimitItem],
        metric_series: list[AwsRedshiftMetricSeries],
        include_metrics: bool,
    ) -> list[AwsDatabaseGovernanceFinding]:
        findings: list[AwsDatabaseGovernanceFinding] = []
        for wg in workgroups:
            if not wg.tags:
                findings.append(
                    AwsDatabaseGovernanceFinding(
                        finding_id=f"db-tags-wg-{wg.workgroup_name}",
                        service="redshift-serverless",
                        resource_id=wg.workgroup_name,
                        region=wg.region,
                        category="cost_allocation_tags",
                        severity="medium",
                        title="Missing Cost Allocation Tags on Redshift Serverless Workgroup",
                        evidence=f"Workgroup '{wg.workgroup_name}' has 0 tags.",
                        advisory_guidance="Recommend adding Owner, Environment, and CostCenter tags through approved IaC/change management.",
                    )
                )
            if wg.publicly_accessible:
                findings.append(
                    AwsDatabaseGovernanceFinding(
                        finding_id=f"db-sec-public-{wg.workgroup_name}",
                        service="redshift-serverless",
                        resource_id=wg.workgroup_name,
                        region=wg.region,
                        category="security_configuration",
                        severity="high",
                        title="Redshift Serverless Workgroup Is Publicly Accessible",
                        evidence=f"Workgroup '{wg.workgroup_name}' has publiclyAccessible=true (enhancedVpcRouting={wg.enhanced_vpc_routing}).",
                        advisory_guidance="Review security group ingress rules and consider private VPC-only access if external endpoints are not required.",
                    )
                )

        for ns in namespaces:
            if not ns.tags:
                findings.append(
                    AwsDatabaseGovernanceFinding(
                        finding_id=f"db-tags-ns-{ns.namespace_name}",
                        service="redshift-serverless",
                        resource_id=ns.namespace_name,
                        region=ns.region,
                        category="cost_allocation_tags",
                        severity="medium",
                        title="Missing Cost Allocation Tags on Redshift Serverless Namespace",
                        evidence=f"Namespace '{ns.namespace_name}' has 0 tags.",
                        advisory_guidance="Apply consistent cost allocation tags to associate storage and recovery point spend.",
                    )
                )
            if not ns.log_exports:
                findings.append(
                    AwsDatabaseGovernanceFinding(
                        finding_id=f"db-audit-logs-{ns.namespace_name}",
                        service="redshift-serverless",
                        resource_id=ns.namespace_name,
                        region=ns.region,
                        category="audit_logging",
                        severity="medium",
                        title="Redshift Serverless Audit Log Exports Not Configured",
                        evidence=f"Namespace '{ns.namespace_name}' has logExports=[].",
                        advisory_guidance="Enable userlog/connectionlog exports to CloudWatch Logs via approved change workflow if audit visibility is required.",
                    )
                )

        if workgroups and not usage_limits:
            findings.append(
                AwsDatabaseGovernanceFinding(
                    finding_id="db-usage-limits-missing",
                    service="redshift-serverless",
                    resource_id=workgroups[0].workgroup_name,
                    region=workgroups[0].region,
                    category="spend_guardrail",
                    severity="medium",
                    title="No Redshift Serverless Usage Limits Configured",
                    evidence="ListUsageLimits returned 0 configured limits.",
                    advisory_guidance="Configure an RPU-hours usage limit (not RPU-seconds) with alert/log breach action to prevent unexpected compute spikes.",
                )
            )

        if workgroups and (
            not include_metrics or all(s.collection_status != "LIVE" for s in metric_series)
        ):
            findings.append(
                AwsDatabaseGovernanceFinding(
                    finding_id="db-telemetry-pending",
                    service="redshift-serverless",
                    resource_id=workgroups[0].workgroup_name,
                    region=workgroups[0].region,
                    category="telemetry_coverage",
                    severity="info",
                    title="Redshift Serverless Metric Datapoints Pending Approval / No Activity",
                    evidence="CloudWatch metric descriptors discovered; datapoints require explicit metric retrieval approval or had no recent activity.",
                    advisory_guidance="Approve CloudWatch GetMetricStatistics retrieval to inspect ComputeSeconds and ChargedSeconds (RPU-hours).",
                )
            )
        return findings

    # ------------------------------------------------------------------
    # 5. PostgreSQL Persistence & Cache Retrieval
    # ------------------------------------------------------------------

    async def _persist_intelligence(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        tenant_id: str,
        connection_id: str,
        account_id: str,
        other_resources: list[AwsDatabaseResourceItem],
        workgroups: list[AwsRedshiftServerlessWorkgroupItem],
        namespaces: list[AwsRedshiftServerlessNamespaceItem],
        usage_limits: list[AwsRedshiftUsageLimitItem],
        recovery_points: list[AwsDatabaseRecoveryPointItem],
        snapshots: list[AwsDatabaseRecoveryPointItem],
        metric_series: list[AwsRedshiftMetricSeries],
        synced_at: datetime,
    ) -> None:
        # Persist workgroups & namespaces as distinct associated resources
        for wg in workgroups:
            await self._upsert_resource(
                db,
                owner_key=owner_key,
                tenant_id=tenant_id,
                connection_id=connection_id,
                account_id=account_id,
                region=wg.region,
                service="redshift-serverless",
                resource_type="workgroup",
                resource_id=wg.workgroup_name,
                resource_name=wg.workgroup_name,
                resource_arn=wg.workgroup_arn,
                parent_resource_id=wg.namespace_name,
                status=wg.status,
                discovery_status="DISCOVERED",
                metadata=wg.model_dump(mode="json", exclude={"tags"}),
                tags=wg.tags,
                synced_at=synced_at,
            )
        for ns in namespaces:
            await self._upsert_resource(
                db,
                owner_key=owner_key,
                tenant_id=tenant_id,
                connection_id=connection_id,
                account_id=account_id,
                region=ns.region,
                service="redshift-serverless",
                resource_type="namespace",
                resource_id=ns.namespace_name,
                resource_name=ns.namespace_name,
                resource_arn=ns.namespace_arn,
                parent_resource_id=None,
                status=ns.status,
                discovery_status="DISCOVERED",
                metadata={
                    **ns.model_dump(mode="json", exclude={"tags"}),
                    "usage_limits": [u.model_dump(mode="json") for u in usage_limits],
                },
                tags=ns.tags,
                synced_at=synced_at,
            )
        for res in other_resources:
            await self._upsert_resource(
                db,
                owner_key=owner_key,
                tenant_id=tenant_id,
                connection_id=connection_id,
                account_id=account_id,
                region=res.region,
                service=res.service,
                resource_type=res.resource_type,
                resource_id=res.resource_id,
                resource_name=res.resource_name,
                resource_arn=res.resource_arn,
                parent_resource_id=res.parent_resource_id,
                status=res.status,
                discovery_status="DISCOVERED",
                metadata=res.metadata,
                tags=res.tags,
                synced_at=synced_at,
            )
        for rp in (*recovery_points, *snapshots):
            existing_rp = (
                (
                    await db.execute(
                        select(AwsDatabaseRecoveryPointModel).where(
                            AwsDatabaseRecoveryPointModel.owner_key == owner_key,
                            AwsDatabaseRecoveryPointModel.connection_id == connection_id,
                            AwsDatabaseRecoveryPointModel.region == rp.region,
                            AwsDatabaseRecoveryPointModel.service == rp.service,
                            AwsDatabaseRecoveryPointModel.item_type == rp.item_type,
                            AwsDatabaseRecoveryPointModel.item_id == rp.item_id,
                        )
                    )
                )
                .scalars()
                .first()
            )
            if existing_rp is None:
                db.add(
                    AwsDatabaseRecoveryPointModel(
                        id=uuid.uuid4(),
                        tenant_id=tenant_id,
                        owner_key=owner_key,
                        connection_id=connection_id,
                        account_id=account_id,
                        region=rp.region,
                        service=rp.service,
                        namespace_name=rp.namespace_name,
                        item_type=rp.item_type,
                        item_id=rp.item_id,
                        status=rp.status,
                        created_time=rp.created_time,
                        total_size_mb=rp.total_size_mb,
                        last_synced_at=synced_at,
                    )
                )
            else:
                existing_rp.total_size_mb = rp.total_size_mb
                existing_rp.status = rp.status
                existing_rp.last_synced_at = synced_at

        # Persist LIVE CloudWatch metric datapoints into AwsObservabilityMetricPointModel
        for s in metric_series:
            if not s.datapoints:
                continue
            d_hash = _dimensions_hash(s.dimensions)
            for pt in s.datapoints:
                existing_pt = (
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
                if existing_pt is None:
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

    async def _upsert_resource(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        tenant_id: str,
        connection_id: str,
        account_id: str,
        region: str,
        service: str,
        resource_type: str,
        resource_id: str,
        resource_name: str,
        resource_arn: str | None,
        parent_resource_id: str | None,
        status: str,
        discovery_status: str,
        metadata: dict[str, Any],
        tags: list[dict[str, str]],
        synced_at: datetime,
    ) -> None:
        existing = (
            (
                await db.execute(
                    select(AwsDatabaseResourceModel).where(
                        AwsDatabaseResourceModel.owner_key == owner_key,
                        AwsDatabaseResourceModel.connection_id == connection_id,
                        AwsDatabaseResourceModel.region == region,
                        AwsDatabaseResourceModel.service == service,
                        AwsDatabaseResourceModel.resource_type == resource_type,
                        AwsDatabaseResourceModel.resource_id == resource_id,
                    )
                )
            )
            .scalars()
            .first()
        )
        if existing is None:
            db.add(
                AwsDatabaseResourceModel(
                    id=uuid.uuid4(),
                    tenant_id=tenant_id,
                    owner_key=owner_key,
                    connection_id=connection_id,
                    account_id=account_id,
                    region=region,
                    service=service,
                    resource_type=resource_type,
                    resource_id=resource_id,
                    resource_name=resource_name,
                    resource_arn=resource_arn,
                    parent_resource_id=parent_resource_id,
                    status=status,
                    discovery_status=discovery_status,
                    metadata_json=metadata,
                    tags_json=tags,
                    last_synced_at=synced_at,
                )
            )
        else:
            existing.status = status
            existing.metadata_json = metadata
            existing.tags_json = tags
            existing.last_synced_at = synced_at

    async def _load_persisted_intelligence(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        connection_id: str,
        account_id: str,
        regions: list[str],
    ) -> AwsDatabaseIntelligenceResponse | None:
        rows = (
            (
                await db.execute(
                    select(AwsDatabaseResourceModel).where(
                        AwsDatabaseResourceModel.owner_key == owner_key,
                        AwsDatabaseResourceModel.connection_id == connection_id,
                        AwsDatabaseResourceModel.region.in_(regions),
                    )
                )
            )
            .scalars()
            .all()
        )
        if not rows:
            return None

        workgroups: list[AwsRedshiftServerlessWorkgroupItem] = []
        namespaces: list[AwsRedshiftServerlessNamespaceItem] = []
        other_resources: list[AwsDatabaseResourceItem] = []
        usage_limits: list[AwsRedshiftUsageLimitItem] = []

        for r in rows:
            if r.service == "redshift-serverless" and r.resource_type == "workgroup":
                meta = dict(r.metadata_json or {})
                meta["tags"] = r.tags_json or []
                workgroups.append(AwsRedshiftServerlessWorkgroupItem(**meta))
            elif r.service == "redshift-serverless" and r.resource_type == "namespace":
                meta = dict(r.metadata_json or {})
                for ul in meta.pop("usage_limits", []) or []:
                    usage_limits.append(AwsRedshiftUsageLimitItem(**ul))
                meta["tags"] = r.tags_json or []
                namespaces.append(AwsRedshiftServerlessNamespaceItem(**meta))
            else:
                other_resources.append(
                    AwsDatabaseResourceItem(
                        service=r.service,
                        resource_type=r.resource_type,
                        resource_id=r.resource_id,
                        resource_name=r.resource_name,
                        resource_arn=r.resource_arn,
                        parent_resource_id=r.parent_resource_id,
                        region=r.region,
                        status=r.status,
                        tags=r.tags_json or [],
                        metadata=r.metadata_json or {},
                    )
                )

        rp_rows = (
            (
                await db.execute(
                    select(AwsDatabaseRecoveryPointModel).where(
                        AwsDatabaseRecoveryPointModel.owner_key == owner_key,
                        AwsDatabaseRecoveryPointModel.connection_id == connection_id,
                        AwsDatabaseRecoveryPointModel.region.in_(regions),
                    )
                )
            )
            .scalars()
            .all()
        )
        rps: list[AwsDatabaseRecoveryPointItem] = []
        snaps: list[AwsDatabaseRecoveryPointItem] = []
        for rp in rp_rows:
            item = AwsDatabaseRecoveryPointItem(
                service=rp.service,
                region=rp.region,
                namespace_name=rp.namespace_name,
                item_type="recovery_point" if rp.item_type == "recovery_point" else "snapshot",
                item_id=rp.item_id,
                status=rp.status,
                created_time=rp.created_time,
                total_size_mb=rp.total_size_mb,
            )
            if item.item_type == "recovery_point":
                rps.append(item)
            else:
                snaps.append(item)

        metric_rows = (
            (
                await db.execute(
                    select(AwsObservabilityMetricPointModel).where(
                        AwsObservabilityMetricPointModel.owner_key == owner_key,
                        AwsObservabilityMetricPointModel.connection_id == connection_id,
                        AwsObservabilityMetricPointModel.namespace == "AWS/Redshift-Serverless",
                        AwsObservabilityMetricPointModel.region.in_(regions),
                    )
                )
            )
            .scalars()
            .all()
        )
        grouped: dict[tuple[str, str, str, str], AwsRedshiftMetricSeries] = {}
        for m in metric_rows:
            k = (m.region, m.resource_id, m.metric_name, m.dimensions_hash)
            if k not in grouped:
                dims = m.dimensions_json or {}
                scope: Literal["workgroup", "namespace", "database"] = (
                    "database"
                    if "DatabaseName" in dims
                    else "workgroup"
                    if "Workgroup" in dims
                    else "namespace"
                )
                grouped[k] = AwsRedshiftMetricSeries(
                    resource_id=m.resource_id,
                    region=m.region,
                    metric_name=m.metric_name,
                    dimensions=dims,
                    dimension_scope=scope,
                    statistic=m.statistic,
                    raw_unit=m.unit,
                    collection_status="LIVE",
                    datapoints=[],
                )
            rpu_hrs = (
                round(m.value / 3600.0, 4)
                if (m.value is not None and m.metric_name in ("ComputeSeconds", "ChargedSeconds"))
                else None
            )
            grouped[k].datapoints.append(
                AwsRedshiftMetricPoint(
                    timestamp=m.bucket_timestamp,
                    value=m.value,
                    rpu_hours_equivalent=rpu_hrs,
                    unit=m.unit,
                    statistic=m.statistic,
                )
            )

        series_list = list(grouped.values())
        findings = self._build_governance_findings(
            workgroups=workgroups,
            namespaces=namespaces,
            usage_limits=usage_limits,
            metric_series=series_list,
            include_metrics=bool(series_list),
        )
        return AwsDatabaseIntelligenceResponse(
            account_id=account_id,
            connection_id=connection_id,
            scanned_regions=regions,
            data_source="persisted_cache",
            other_database_resources=other_resources,
            redshift_workgroups=workgroups,
            redshift_namespaces=namespaces,
            redshift_usage_limits=usage_limits,
            recovery_points=rps,
            snapshots=snaps,
            metric_series=series_list,
            charged_seconds_descriptor_present=any(
                s.metric_name == "ChargedSeconds" for s in series_list
            ),
            cost_summary=self._build_cost_summary(account_id),
            governance_findings=findings,
            last_synced_at=max(r.last_synced_at for r in rows),
        )
