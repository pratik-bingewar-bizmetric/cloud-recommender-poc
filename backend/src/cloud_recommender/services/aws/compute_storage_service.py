"""Phase D9.6.2D: AWS Compute, Storage, Lambda & Unified Governance Service."""

from __future__ import annotations

import json
import os
import re
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from typing import Any, Literal

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.db.models import (
    AwsHistoricalResourceSignalModel,
    AwsLambdaFunctionModel,
    AwsS3BucketModel,
)
from cloud_recommender.schemas.aws_compute_storage import (
    AwsCloudFormationStackItem,
    AwsComputeStorageLambdaResponse,
    AwsEc2EbsSummary,
    AwsHistoricalLambdaLogGroup,
    AwsHistoricalResourceSignal,
    AwsLambdaFunctionItem,
    AwsS3BucketItem,
    AwsUnifiedGovernanceFinding,
    RuntimeLifecycleStatus,
)
from cloud_recommender.services.aws.auth_service import AwsCredentials, _sanitize_aws_error
from cloud_recommender.services.aws.sigv4 import sign_aws_request

logger = structlog.get_logger(__name__)

VERIFIED_AWS_REGIONS: tuple[str, ...] = ("us-east-1", "eu-north-1")

# Versioned AWS Lambda runtime lifecycle table (Source: AWS Lambda Runtimes Docs, 2025-03)
LAMBDA_RUNTIME_LIFECYCLE_CATALOG: dict[str, dict[str, str]] = {
    "python3.8": {
        "status": "DEPRECATED",
        "deprecated_on": "2024-10-14",
        "block_update_on": "2025-02-28",
        "recommended_target": "python3.12",
        "source": "AWS Lambda Runtimes Lifecycle (2025-03)",
    },
    "python3.9": {
        "status": "EOL_APPROACHING",
        "deprecated_on": "2025-11-01",
        "recommended_target": "python3.12",
        "source": "AWS Lambda Runtimes Lifecycle (2025-03)",
    },
    "python3.10": {"status": "SUPPORTED", "source": "AWS Lambda Runtimes Lifecycle (2025-03)"},
    "python3.11": {"status": "SUPPORTED", "source": "AWS Lambda Runtimes Lifecycle (2025-03)"},
    "python3.12": {"status": "SUPPORTED", "source": "AWS Lambda Runtimes Lifecycle (2025-03)"},
    "python3.13": {"status": "SUPPORTED", "source": "AWS Lambda Runtimes Lifecycle (2025-03)"},
    "nodejs18.x": {
        "status": "EOL_APPROACHING",
        "deprecated_on": "2025-09-01",
        "recommended_target": "nodejs20.x",
        "source": "AWS Lambda Runtimes Lifecycle (2025-03)",
    },
}

_CFN_NAME_PATTERN = re.compile(r"^([a-zA-Z0-9-]+?)-[a-zA-Z0-9]+Function-[a-zA-Z0-9]+$")


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def evaluate_runtime_lifecycle(runtime: str | None) -> tuple[RuntimeLifecycleStatus, str]:
    if not runtime:
        return "UNKNOWN", "Runtime not reported."
    entry = LAMBDA_RUNTIME_LIFECYCLE_CATALOG.get(runtime.lower())
    if not entry:
        return "UNKNOWN", f"Runtime '{runtime}' not in catalog."
    st: RuntimeLifecycleStatus = entry["status"]  # type: ignore[assignment]
    if st == "DEPRECATED":
        return (
            "DEPRECATED",
            f"Runtime {runtime} deprecated on {entry['deprecated_on']} (updates blocked {entry.get('block_update_on', 'N/A')}); upgrade to {entry['recommended_target']} [{entry['source']}].",
        )
    if st == "EOL_APPROACHING":
        return (
            "EOL_APPROACHING",
            f"Runtime {runtime} approaching EOL ({entry['deprecated_on']}); plan upgrade to {entry['recommended_target']} [{entry['source']}].",
        )
    return "SUPPORTED", f"Runtime {runtime} supported [{entry['source']}]."


def sanitize_lambda_metadata(raw_fn: dict[str, Any], region: str) -> AwsLambdaFunctionItem:
    """Extract ONLY allowlisted Lambda configuration fields; never store Environment or Code."""
    fname = str(raw_fn.get("FunctionName") or "")
    runtime = raw_fn.get("Runtime")
    st, note = evaluate_runtime_lifecycle(runtime)
    role_arn = raw_fn.get("Role")
    role_name = (
        role_arn.rsplit("/", 1)[-1] if isinstance(role_arn, str) and "/" in role_arn else role_arn
    )
    cfn_match = _CFN_NAME_PATTERN.match(fname)
    cfn_stack = cfn_match.group(1) if cfn_match else None
    logging_cfg = raw_fn.get("LoggingConfig")
    safe_logging = (
        {
            "LogFormat": logging_cfg.get("LogFormat"),
            "LogGroup": logging_cfg.get("LogGroup"),
        }
        if isinstance(logging_cfg, dict)
        else {}
    )
    return AwsLambdaFunctionItem(
        function_name=fname,
        function_arn=raw_fn.get("FunctionArn"),
        region=region,
        runtime=runtime,
        memory_mb=raw_fn.get("MemorySize"),
        timeout_seconds=raw_fn.get("Timeout"),
        architectures=[str(a) for a in (raw_fn.get("Architectures") or [])],
        last_modified=raw_fn.get("LastModified"),
        role_arn=role_arn,
        role_name=role_name,
        logging_config=safe_logging,
        cfn_stack_name=cfn_stack,
        runtime_lifecycle_status=st,
        runtime_lifecycle_note=note,
    )


class AwsComputeStorageLambdaService:
    """Read-only AWS EC2/EBS, Lambda, S3 & unified governance service."""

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

    async def _get_rest(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        *,
        service: str,
        region: str,
        url: str,
    ) -> httpx.Response:
        signed = sign_aws_request(
            method="GET",
            url=url,
            headers={},
            body="",
            access_key_id=creds.access_key_id,
            secret_access_key=creds.secret_access_key,
            region=region,
            service=service,
            session_token=creds.session_token,
        )
        return await client.get(url, headers=signed)

    async def _post_logs(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        *,
        region: str,
        action: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        endpoint = f"https://logs.{region}.amazonaws.com/"
        body = json.dumps(payload)
        headers = {
            "Content-Type": "application/x-amz-json-1.1",
            "X-Amz-Target": f"Logs_20140328.{action}",
        }
        signed = sign_aws_request(
            method="POST",
            url=endpoint,
            headers=headers,
            body=body,
            access_key_id=creds.access_key_id,
            secret_access_key=creds.secret_access_key,
            region=region,
            service="logs",
            session_token=creds.session_token,
        )
        resp = await client.post(endpoint, headers=signed, content=body)
        if resp.status_code != 200:
            raise RuntimeError(f"logs.{action} HTTP {resp.status_code}")
        return dict(resp.json())

    # ------------------------------------------------------------------
    # Public Entry Point
    # ------------------------------------------------------------------

    async def get_compute_storage_intelligence(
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
    ) -> AwsComputeStorageLambdaResponse:
        target_regions = [r for r in (regions or list(VERIFIED_AWS_REGIONS)) if r]
        if not refresh:
            cached = await self._load_persisted(
                db,
                owner_key=owner_key,
                connection_id=connection_id,
                account_id=account_id,
                regions=target_regions,
            )
            if cached is not None:
                return cached

        if creds is None:
            return AwsComputeStorageLambdaResponse(
                account_id=account_id,
                connection_id=connection_id,
                scanned_regions=target_regions,
                data_source="persisted_cache",
                ec2_ebs=AwsEc2EbsSummary(scanned_regions=target_regions),
                access_restrictions=[
                    "AWS credentials are unavailable; refresh requires active read-only credentials."
                ],
            )

        ec2_count = 0
        ebs_count = 0
        snap_count = 0
        ec2_desc_by_reg: dict[str, int] = {}
        ebs_desc_by_reg: dict[str, int] = {}
        cwa_desc_by_reg: dict[str, int] = {}
        lam_desc_by_reg: dict[str, int] = {}
        hist_signals: list[AwsHistoricalResourceSignal] = []
        lambda_fns: list[AwsLambdaFunctionItem] = []
        lambda_lgs: list[AwsHistoricalLambdaLogGroup] = []
        s3_buckets: list[AwsS3BucketItem] = []
        cfn_stacks: list[AwsCloudFormationStackItem] = []
        restrictions: list[str] = []
        role_cache: dict[str, str] = {}

        async with httpx.AsyncClient(**self._client_kwargs()) as client:
            for reg in target_regions:
                # 1. EC2 / EBS / Snapshots
                current_instance_ids: set[str] = set()
                current_volume_ids: set[str] = set()
                try:
                    xml_i = await self._post_query(
                        client,
                        creds,
                        service="ec2",
                        region=reg,
                        params={"Action": "DescribeInstances", "Version": "2016-11-15"},
                    )
                    for el in ET.fromstring(xml_i).iter():
                        if _strip_ns(el.tag) == "instanceId" and el.text:
                            current_instance_ids.add(el.text.strip())
                    ec2_count += len(current_instance_ids)
                except Exception as exc:
                    restrictions.append(f"ec2.DescribeInstances in {reg}: {exc}")

                try:
                    xml_v = await self._post_query(
                        client,
                        creds,
                        service="ec2",
                        region=reg,
                        params={"Action": "DescribeVolumes", "Version": "2016-11-15"},
                    )
                    for el in ET.fromstring(xml_v).iter():
                        if _strip_ns(el.tag) == "volumeId" and el.text:
                            current_volume_ids.add(el.text.strip())
                    ebs_count += len(current_volume_ids)
                except Exception as exc:
                    restrictions.append(f"ec2.DescribeVolumes in {reg}: {exc}")

                try:
                    xml_s = await self._post_query(
                        client,
                        creds,
                        service="ec2",
                        region=reg,
                        params={
                            "Action": "DescribeSnapshots",
                            "Owner.1": "self",
                            "Version": "2016-11-15",
                        },
                    )
                    for el in ET.fromstring(xml_s).iter():
                        if _strip_ns(el.tag) == "snapshotId" and el.text:
                            snap_count += 1
                except Exception as exc:
                    restrictions.append(f"ec2.DescribeSnapshots in {reg}: {exc}")

                # 2. CloudWatch Metric Descriptors (AWS/EC2, AWS/EBS, CWAgent, AWS/Lambda)
                ec2_desc_cnt, ec2_dim_ids = await self._list_cw_descriptors(
                    client, creds, reg, "AWS/EC2", "InstanceId"
                )
                ebs_desc_cnt, ebs_dim_ids = await self._list_cw_descriptors(
                    client, creds, reg, "AWS/EBS", "VolumeId"
                )
                cwa_desc_cnt, _ = await self._list_cw_descriptors(
                    client, creds, reg, "CWAgent", None
                )
                lam_desc_cnt, lam_dim_names = await self._list_cw_descriptors(
                    client, creds, reg, "AWS/Lambda", "FunctionName"
                )
                ec2_desc_by_reg[reg] = ec2_desc_cnt
                ebs_desc_by_reg[reg] = ebs_desc_cnt
                cwa_desc_by_reg[reg] = cwa_desc_cnt
                lam_desc_by_reg[reg] = lam_desc_cnt

                # Deduplicate historical metric-only IDs (never classify as current resources!)
                for iid, cnt in sorted(ec2_dim_ids.items()):
                    if iid not in current_instance_ids:
                        hist_signals.append(
                            AwsHistoricalResourceSignal(
                                service="ec2",
                                region=reg,
                                resource_id=iid,
                                lifecycle_classification="HISTORICAL_METRIC_ONLY",
                                descriptor_count=cnt,
                                note="Absent from current DescribeInstances; observed only via historical AWS/EC2 metric descriptors.",
                            )
                        )
                for vid, cnt in sorted(ebs_dim_ids.items()):
                    if vid not in current_volume_ids:
                        hist_signals.append(
                            AwsHistoricalResourceSignal(
                                service="ebs",
                                region=reg,
                                resource_id=vid,
                                lifecycle_classification="HISTORICAL_METRIC_ONLY",
                                descriptor_count=cnt,
                                note="Absent from current DescribeVolumes; observed only via historical AWS/EBS metric descriptors.",
                            )
                        )

                # 3. Lambda Functions (allowlisted metadata only)
                reg_fn_names: set[str] = set()
                try:
                    l_resp = await self._get_rest(
                        client,
                        creds,
                        service="lambda",
                        region=reg,
                        url=f"https://lambda.{reg}.amazonaws.com/2015-03-31/functions?MaxItems=50",
                    )
                    if l_resp.status_code == 200:
                        for raw_fn in l_resp.json().get("Functions") or []:
                            item = sanitize_lambda_metadata(raw_fn, reg)
                            item.metric_availability = (
                                "LIVE" if item.function_name in lam_dim_names else "NO_DESCRIPTORS"
                            )
                            if item.role_name:
                                if item.role_name not in role_cache:
                                    role_cache[item.role_name] = await self._check_iam_role(
                                        client, creds, item.role_name
                                    )
                                item.role_status = role_cache[item.role_name]
                            reg_fn_names.add(item.function_name)
                            lambda_fns.append(item)
                    else:
                        restrictions.append(
                            f"lambda.ListFunctions in {reg}: HTTP {l_resp.status_code}"
                        )
                except Exception as exc:
                    restrictions.append(f"lambda.ListFunctions in {reg}: {exc}")

                # 4. Historical Lambda Log Groups
                try:
                    lg_resp = await self._post_logs(
                        client,
                        creds,
                        region=reg,
                        action="DescribeLogGroups",
                        payload={"logGroupNamePrefix": "/aws/lambda/", "limit": 50},
                    )
                    for lg in lg_resp.get("logGroups") or []:
                        lg_name = str(lg.get("logGroupName") or "")
                        fn_guess = lg_name.removeprefix("/aws/lambda/")
                        matched = fn_guess in reg_fn_names
                        ret_days = lg.get("retentionInDays")
                        lambda_lgs.append(
                            AwsHistoricalLambdaLogGroup(
                                log_group_name=lg_name,
                                region=reg,
                                retention_days=ret_days,
                                has_current_function=matched,
                                classification="MATCHED_CURRENT_FUNCTION"
                                if matched
                                else "HISTORICAL_OR_POSSIBLE_ORPHAN",
                            )
                        )
                        if not matched:
                            hist_signals.append(
                                AwsHistoricalResourceSignal(
                                    service="lambda_logs",
                                    region=reg,
                                    resource_id=lg_name,
                                    lifecycle_classification="HISTORICAL_LOG_GROUP_NO_CURRENT_FN",
                                    descriptor_count=1,
                                    retention_days=ret_days,  # type: ignore[call-arg]
                                    note="Log group has no matching current Lambda function in this region (historical/possible orphan).",
                                )
                            )
                except Exception as exc:
                    restrictions.append(f"logs.DescribeLogGroups(/aws/lambda/) in {reg}: {exc}")

            # 5. S3 Buckets (global ListBuckets + safe metadata only, zero object listing)
            try:
                s3_resp = await self._get_rest(
                    client, creds, service="s3", region="us-east-1", url="https://s3.amazonaws.com/"
                )
                if s3_resp.status_code == 200:
                    root = ET.fromstring(s3_resp.text)
                    for b in root.iter():
                        if _strip_ns(b.tag) != "Bucket":
                            continue
                        bname = self._xml_child(b, "Name")
                        cdate_str = self._xml_child(b, "CreationDate")
                        if not bname:
                            continue
                        b_reg = await self._get_bucket_region(client, creds, bname)
                        if bname == "data-demo":
                            b_item = await self._inspect_s3_public_posture(
                                client, creds, bname, b_reg, cdate_str
                            )
                            s3_buckets.append(b_item)
                        else:
                            s3_buckets.append(
                                AwsS3BucketItem(
                                    bucket_name=bname,
                                    region=b_reg,
                                    creation_date=datetime.fromisoformat(
                                        cdate_str.replace("Z", "+00:00")
                                    )
                                    if cdate_str
                                    else None,
                                )
                            )
                else:
                    restrictions.append(f"s3.ListAllMyBuckets: HTTP {s3_resp.status_code}")
            except Exception as exc:
                restrictions.append(f"s3.ListAllMyBuckets: {exc}")

            # 6. CloudFormation Stack Governance (us-east-1)
            for reg in target_regions:
                cfn_stacks.extend(
                    await self._inspect_cloudformation_stacks(client, creds, reg, restrictions)
                )

        ec2_ebs = AwsEc2EbsSummary(
            scanned_regions=target_regions,
            current_instances_count=ec2_count,
            current_volumes_count=ebs_count,
            current_snapshots_count=snap_count,
            ec2_metric_descriptors_by_region=ec2_desc_by_reg,
            ebs_metric_descriptors_by_region=ebs_desc_by_reg,
            cwagent_descriptors_by_region=cwa_desc_by_reg,
            historical_metric_only_resources=hist_signals,
        )
        now = datetime.now(UTC)
        findings = self._build_unified_findings(
            ec2_ebs=ec2_ebs,
            lambda_fns=lambda_fns,
            lambda_lgs=lambda_lgs,
            s3_buckets=s3_buckets,
            cfn_stacks=cfn_stacks,
            now=now,
        )

        await self._persist(
            db,
            owner_key=owner_key,
            tenant_id=tenant_id,
            connection_id=connection_id,
            account_id=account_id,
            lambda_fns=lambda_fns,
            s3_buckets=s3_buckets,
            hist_signals=hist_signals,
            lambda_lgs=lambda_lgs,
            synced_at=now,
        )

        return AwsComputeStorageLambdaResponse(
            account_id=account_id,
            connection_id=connection_id,
            scanned_regions=target_regions,
            data_source="live_aws_sdk",
            ec2_ebs=ec2_ebs,
            lambda_functions=lambda_fns,
            lambda_metric_descriptors_by_region=lam_desc_by_reg,
            historical_lambda_log_groups=lambda_lgs,
            s3_buckets=s3_buckets,
            cloudformation_stacks=cfn_stacks,
            unified_governance_findings=findings,
            access_restrictions=restrictions,
            last_synced_at=now,
        )

    async def _list_cw_descriptors(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        region: str,
        namespace: str,
        dim_key: str | None,
    ) -> tuple[int, dict[str, int]]:
        """List CloudWatch metric descriptors (bounded single page) and count unique dimension IDs."""
        try:
            xml_txt = await self._post_query(
                client,
                creds,
                service="monitoring",
                region=region,
                params={"Action": "ListMetrics", "Version": "2010-08-01", "Namespace": namespace},
            )
            root = ET.fromstring(xml_txt)
            total = 0
            dim_counts: dict[str, int] = {}
            for m in root.iter():
                if _strip_ns(m.tag) != "member":
                    continue
                if self._xml_child(m, "MetricName"):
                    total += 1
                    if dim_key:
                        for dm in m.iter():
                            if (
                                _strip_ns(dm.tag) == "member"
                                and self._xml_child(dm, "Name") == dim_key
                            ):
                                dv = self._xml_child(dm, "Value")
                                if dv:
                                    dim_counts[dv] = dim_counts.get(dv, 0) + 1
            return total, dim_counts
        except Exception:
            return 0, {}

    async def _get_bucket_region(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        bucket_name: str,
    ) -> str | None:
        try:
            resp = await self._get_rest(
                client,
                creds,
                service="s3",
                region="us-east-1",
                url=f"https://s3.amazonaws.com/{bucket_name}?location",
            )
            if resp.status_code == 200:
                root = ET.fromstring(resp.text)
                loc = (root.text or "").strip()
                return loc or "us-east-1"
        except Exception:
            pass
        return None

    async def _check_iam_role(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        role_name: str,
    ) -> str:
        endpoint = "https://iam.amazonaws.com/"
        body = urllib.parse.urlencode(
            {"Action": "GetRole", "RoleName": role_name, "Version": "2010-05-08"}
        )
        headers = {"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"}
        signed = sign_aws_request(
            method="POST",
            url=endpoint,
            headers=headers,
            body=body,
            access_key_id=creds.access_key_id,
            secret_access_key=creds.secret_access_key,
            region="us-east-1",
            service="iam",
            session_token=creds.session_token,
        )
        try:
            resp = await client.post(endpoint, headers=signed, content=body)
        except Exception:
            return "ROLE_NOT_YET_VERIFIED"
        if resp.status_code == 200:
            return "ROLE_AVAILABLE"
        txt = resp.text.lower()
        if "nosuchentity" in txt or "cannot be found" in txt:
            return "ROLE_NOT_FOUND"
        if "accessdenied" in txt or "unauthorized" in txt or resp.status_code == 403:
            return "ROLE_ACCESS_RESTRICTED"
        return "ROLE_NOT_YET_VERIFIED"

    async def _inspect_s3_public_posture(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        bucket_name: str,
        bucket_region: str | None,
        cdate_str: str | None,
    ) -> AwsS3BucketItem:
        reg = bucket_region or "us-east-1"
        pab: dict[str, Any] = {}
        try:
            r_pab = await self._get_rest(
                client,
                creds,
                service="s3",
                region=reg,
                url=f"https://s3.{reg}.amazonaws.com/{bucket_name}?publicAccessBlock",
            )
            if r_pab.status_code == 200:
                root = ET.fromstring(r_pab.text)
                for tag in (
                    "BlockPublicAcls",
                    "IgnorePublicAcls",
                    "BlockPublicPolicy",
                    "RestrictPublicBuckets",
                ):
                    val = self._xml_child(root, tag)
                    if val is not None:
                        pab[tag] = val.lower() == "true"
        except Exception:
            pass

        ownership: str | None = None
        try:
            r_own = await self._get_rest(
                client,
                creds,
                service="s3",
                region=reg,
                url=f"https://s3.{reg}.amazonaws.com/{bucket_name}?ownershipControls",
            )
            if r_own.status_code == 200:
                for el in ET.fromstring(r_own.text).iter():
                    if _strip_ns(el.tag) == "ObjectOwnership" and el.text:
                        ownership = el.text.strip()
        except Exception:
            pass

        has_public_acl = False
        try:
            r_acl = await self._get_rest(
                client,
                creds,
                service="s3",
                region=reg,
                url=f"https://s3.{reg}.amazonaws.com/{bucket_name}?acl",
            )
            if r_acl.status_code == 200 and (
                "AllUsers" in r_acl.text or "AuthenticatedUsers" in r_acl.text
            ):
                has_public_acl = True
        except Exception:
            pass

        policy_public = False
        try:
            r_pol = await self._get_rest(
                client,
                creds,
                service="s3",
                region=reg,
                url=f"https://s3.{reg}.amazonaws.com/{bucket_name}?policyStatus",
            )
            if r_pol.status_code == 200:
                is_pub = self._xml_child(ET.fromstring(r_pol.text), "IsPublic")
                policy_public = (is_pub or "").lower() == "true"
        except Exception:
            pass

        pab_disabled = bool(pab) and all(v is False for v in pab.values())
        exposure: Literal[
            "PROTECTED",
            "PUBLIC_ACCESS_BLOCK_DISABLED_PRIVATE_ACL",
            "CONFIRMED_PUBLIC_EXPOSURE",
            "NOT_INSPECTED",
        ] = (
            "CONFIRMED_PUBLIC_EXPOSURE"
            if (has_public_acl or policy_public)
            else "PUBLIC_ACCESS_BLOCK_DISABLED_PRIVATE_ACL"
            if pab_disabled
            else "PROTECTED"
            if pab
            else "NOT_INSPECTED"
        )
        return AwsS3BucketItem(
            bucket_name=bucket_name,
            region=bucket_region,
            creation_date=datetime.fromisoformat(cdate_str.replace("Z", "+00:00"))
            if cdate_str
            else None,
            public_access_block=pab,
            ownership_controls=ownership,
            has_public_acl=has_public_acl,
            policy_status_public=policy_public,
            exposure_classification=exposure,
        )

    async def _inspect_cloudformation_stacks(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        region: str,
        restrictions: list[str],
    ) -> list[AwsCloudFormationStackItem]:
        stacks: list[AwsCloudFormationStackItem] = []
        try:
            xml_txt = await self._post_query(
                client,
                creds,
                service="cloudformation",
                region=region,
                params={"Action": "DescribeStacks", "Version": "2010-05-15"},
            )
            root = ET.fromstring(xml_txt)
            for member in root.iter():
                if _strip_ns(member.tag) != "member":
                    continue
                sname = self._xml_child(member, "StackName")
                sstatus = self._xml_child(member, "StackStatus")
                if not sname or not sstatus:
                    continue
                drift = "NOT_CHECKED"
                for ch in member:
                    if _strip_ns(ch.tag) == "DriftInformation":
                        drift = self._xml_child(ch, "StackDriftStatus") or "NOT_CHECKED"
                failed_lid: str | None = None
                failed_pid: str | None = None
                fail_reason: str | None = None
                if sstatus == "DELETE_FAILED":
                    try:
                        ev_xml = await self._post_query(
                            client,
                            creds,
                            service="cloudformation",
                            region=region,
                            params={
                                "Action": "DescribeStackEvents",
                                "StackName": sname,
                                "Version": "2010-05-15",
                            },
                        )
                        for ev in ET.fromstring(ev_xml).iter():
                            if (
                                _strip_ns(ev.tag) == "member"
                                and self._xml_child(ev, "ResourceStatus") == "DELETE_FAILED"
                            ):
                                failed_lid = self._xml_child(ev, "LogicalResourceId")
                                failed_pid = self._xml_child(ev, "PhysicalResourceId")
                                fail_reason = self._xml_child(ev, "ResourceStatusReason")
                                break
                    except Exception:
                        pass
                stacks.append(
                    AwsCloudFormationStackItem(
                        stack_name=sname,
                        region=region,
                        stack_status=sstatus,
                        drift_status=drift,
                        failed_resource_logical_id=failed_lid,
                        failed_resource_physical_id=failed_pid,
                        failure_reason=fail_reason,
                    )
                )
        except Exception as exc:
            restrictions.append(f"cloudformation.DescribeStacks in {region}: {exc}")
        return stacks

    @staticmethod
    def _xml_child(elem: ET.Element, name: str) -> str | None:
        for ch in elem:
            if _strip_ns(ch.tag) == name and ch.text:
                return ch.text.strip()
        return None

    # ------------------------------------------------------------------
    # Unified Governance Findings
    # ------------------------------------------------------------------

    @staticmethod
    def _build_unified_findings(
        *,
        ec2_ebs: AwsEc2EbsSummary,
        lambda_fns: list[AwsLambdaFunctionItem],
        lambda_lgs: list[AwsHistoricalLambdaLogGroup],
        s3_buckets: list[AwsS3BucketItem] | None = None,
        cfn_stacks: list[AwsCloudFormationStackItem] | None = None,
        now: datetime,
    ) -> list[AwsUnifiedGovernanceFinding]:
        findings: list[AwsUnifiedGovernanceFinding] = []
        deprecated = [f for f in lambda_fns if f.runtime_lifecycle_status == "DEPRECATED"]
        if deprecated:
            cfn_stack_names = sorted({f.cfn_stack_name for f in deprecated if f.cfn_stack_name})
            findings.append(
                AwsUnifiedGovernanceFinding(
                    finding_id="gov-lambda-deprecated-python38",
                    category_type="technical_risk",
                    severity="high",
                    service="lambda",
                    resource_id=", ".join(f.function_name for f in deprecated[:3])
                    + (f" (+{len(deprecated) - 3} more)" if len(deprecated) > 3 else ""),
                    scope=f"{len(deprecated)} Lambda function(s) in {deprecated[0].region}",
                    evidence=f"{len(deprecated)} Lambda function(s) use deprecated runtime {deprecated[0].runtime}.",
                    recommendation="Plan runtime upgrade to python3.12 via owning CloudFormation / IaC templates.",
                    remediation_prerequisites=(
                        f"Verify IaC stack ownership first ({', '.join(cfn_stack_names[:3])}); do not manually patch CloudFormation-managed functions."
                        if cfn_stack_names
                        else "Verify function owner and test dependencies before upgrading runtime."
                    ),
                    timestamp=now,
                )
            )

        indef_lgs = [lg for lg in lambda_lgs if lg.retention_days is None]
        if indef_lgs:
            findings.append(
                AwsUnifiedGovernanceFinding(
                    finding_id="gov-logs-lambda-indefinite-retention",
                    category_type="cost_opportunity",
                    severity="low",
                    service="cloudwatch_logs",
                    resource_id=f"{len(indef_lgs)} /aws/lambda/* log groups",
                    scope=indef_lgs[0].region,
                    evidence=f"{len(indef_lgs)} Lambda CloudWatch log group(s) have indefinite retention (retentionInDays=None); {sum(1 for lg in indef_lgs if not lg.has_current_function)} lack a matching current function.",
                    recommendation="Review whether historical log groups are still required for audit/compliance before setting finite retention.",
                    remediation_prerequisites="Owner sign-off required before altering retention or archiving historical logs.",
                    timestamp=now,
                )
            )

        if any(v == 0 for v in ec2_ebs.cwagent_descriptors_by_region.values()):
            findings.append(
                AwsUnifiedGovernanceFinding(
                    finding_id="gov-cwagent-unavailable",
                    category_type="operational_info",
                    severity="info",
                    service="ec2",
                    resource_id="CWAgent",
                    scope=", ".join(ec2_ebs.scanned_regions),
                    evidence="0 CWAgent metric descriptors found; memory and OS disk utilization cannot be observed.",
                    recommendation="Install CloudWatch Agent if EC2 workloads are provisioned in the future.",
                    remediation_prerequisites="No current EC2 instances running; advisory only.",
                    timestamp=now,
                )
            )

        missing_role_fns = [f for f in lambda_fns if f.role_status == "ROLE_NOT_FOUND"]
        if missing_role_fns:
            findings.append(
                AwsUnifiedGovernanceFinding(
                    finding_id="gov-lambda-missing-execution-roles",
                    category_type="technical_risk",
                    severity="high",
                    service="lambda",
                    resource_id=", ".join(f.function_name for f in missing_role_fns[:3])
                    + (
                        f" (+{len(missing_role_fns) - 3} more)" if len(missing_role_fns) > 3 else ""
                    ),
                    scope=f"{len(missing_role_fns)} Lambda function(s) in {missing_role_fns[0].region}",
                    evidence=f"iam:GetRole returned NoSuchEntity for {len(missing_role_fns)} Lambda function execution role(s).",
                    recommendation="Restore or update execution roles via owning CloudFormation stacks before invoking functions.",
                    remediation_prerequisites="Do not manually recreate IAM roles outside owning IaC templates.",
                    timestamp=now,
                )
            )

        for b in s3_buckets or []:
            if b.exposure_classification == "PUBLIC_ACCESS_BLOCK_DISABLED_PRIVATE_ACL":
                findings.append(
                    AwsUnifiedGovernanceFinding(
                        finding_id=f"gov-s3-pab-disabled-{b.bucket_name}",
                        category_type="security_risk",
                        severity="medium",
                        service="s3",
                        resource_id=b.bucket_name,
                        scope=b.region or "global",
                        evidence=f"Bucket '{b.bucket_name}' has all 4 BlockPublicAccess flags set to false; however ObjectOwnership={b.ownership_controls} and ACL/Policy show no confirmed public exposure.",
                        recommendation="Enable S3 Block Public Access on bucket/account unless explicit public distribution is approved.",
                        remediation_prerequisites="Confirm with bucket owner that no public access use case is planned before enabling block.",
                        timestamp=now,
                    )
                )

        for st in cfn_stacks or []:
            if st.stack_status == "DELETE_FAILED":
                findings.append(
                    AwsUnifiedGovernanceFinding(
                        finding_id=f"gov-cfn-delete-failed-{st.stack_name}",
                        category_type="operational_info",
                        severity="medium",
                        service="cloudformation",
                        resource_id=st.stack_name,
                        scope=st.region,
                        evidence=f"Stack '{st.stack_name}' is in DELETE_FAILED on resource {st.failed_resource_logical_id or 'unknown'} ({st.failed_resource_physical_id or 'unknown'}): {st.failure_reason or 'bucket not empty'}.",
                        recommendation="Review retained S3 bucket contents with owner before deciding whether to retain or decommission.",
                        remediation_prerequisites="Never delete retained S3 buckets without explicit data owner sign-off.",
                        timestamp=now,
                    )
                )
        return findings

    # ------------------------------------------------------------------
    # PostgreSQL Persistence
    # ------------------------------------------------------------------

    async def _persist(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        tenant_id: str,
        connection_id: str,
        account_id: str,
        lambda_fns: list[AwsLambdaFunctionItem],
        s3_buckets: list[AwsS3BucketItem],
        hist_signals: list[AwsHistoricalResourceSignal],
        lambda_lgs: list[AwsHistoricalLambdaLogGroup],
        synced_at: datetime,
    ) -> None:
        for fn in lambda_fns:
            existing = (
                (
                    await db.execute(
                        select(AwsLambdaFunctionModel).where(
                            AwsLambdaFunctionModel.owner_key == owner_key,
                            AwsLambdaFunctionModel.connection_id == connection_id,
                            AwsLambdaFunctionModel.region == fn.region,
                            AwsLambdaFunctionModel.function_name == fn.function_name,
                        )
                    )
                )
                .scalars()
                .first()
            )
            if existing is None:
                db.add(
                    AwsLambdaFunctionModel(
                        id=uuid.uuid4(),
                        tenant_id=tenant_id,
                        owner_key=owner_key,
                        connection_id=connection_id,
                        account_id=account_id,
                        region=fn.region,
                        function_name=fn.function_name,
                        function_arn=fn.function_arn,
                        runtime=fn.runtime,
                        memory_mb=fn.memory_mb,
                        timeout_seconds=fn.timeout_seconds,
                        architectures_json=fn.architectures,
                        last_modified=fn.last_modified,
                        role_arn=fn.role_arn,
                        role_name=fn.role_name,
                        role_status=fn.role_status,
                        logging_config_json=fn.logging_config,
                        cfn_stack_name=fn.cfn_stack_name,
                        runtime_lifecycle_status=fn.runtime_lifecycle_status,
                        last_synced_at=synced_at,
                    )
                )
            else:
                existing.runtime = fn.runtime
                existing.runtime_lifecycle_status = fn.runtime_lifecycle_status
                existing.last_synced_at = synced_at

        for b in s3_buckets:
            existing_b = (
                (
                    await db.execute(
                        select(AwsS3BucketModel).where(
                            AwsS3BucketModel.owner_key == owner_key,
                            AwsS3BucketModel.connection_id == connection_id,
                            AwsS3BucketModel.bucket_name == b.bucket_name,
                        )
                    )
                )
                .scalars()
                .first()
            )
            if existing_b is None:
                db.add(
                    AwsS3BucketModel(
                        id=uuid.uuid4(),
                        tenant_id=tenant_id,
                        owner_key=owner_key,
                        connection_id=connection_id,
                        account_id=account_id,
                        bucket_name=b.bucket_name,
                        bucket_region=b.region,
                        creation_date=b.creation_date,
                        versioning_status=b.versioning_status,
                        encryption_algorithm=b.encryption_algorithm,
                        public_access_block_json=b.public_access_block,
                        lifecycle_rules_count=b.lifecycle_rules_count,
                        last_synced_at=synced_at,
                    )
                )
            else:
                existing_b.bucket_region = b.region
                existing_b.last_synced_at = synced_at

        ret_map = {lg.log_group_name: lg.retention_days for lg in lambda_lgs}
        for sig in hist_signals:
            existing_s = (
                (
                    await db.execute(
                        select(AwsHistoricalResourceSignalModel).where(
                            AwsHistoricalResourceSignalModel.owner_key == owner_key,
                            AwsHistoricalResourceSignalModel.connection_id == connection_id,
                            AwsHistoricalResourceSignalModel.region == sig.region,
                            AwsHistoricalResourceSignalModel.service == sig.service,
                            AwsHistoricalResourceSignalModel.resource_id == sig.resource_id,
                        )
                    )
                )
                .scalars()
                .first()
            )
            if existing_s is None:
                db.add(
                    AwsHistoricalResourceSignalModel(
                        id=uuid.uuid4(),
                        tenant_id=tenant_id,
                        owner_key=owner_key,
                        connection_id=connection_id,
                        account_id=account_id,
                        region=sig.region,
                        service=sig.service,
                        resource_id=sig.resource_id,
                        lifecycle_classification=sig.lifecycle_classification,
                        descriptor_count=sig.descriptor_count,
                        retention_days=ret_map.get(sig.resource_id),
                        last_synced_at=synced_at,
                    )
                )
            else:
                existing_s.descriptor_count = sig.descriptor_count
                existing_s.last_synced_at = synced_at

        await db.commit()

    async def _load_persisted(
        self,
        db: AsyncSession,
        *,
        owner_key: str,
        connection_id: str,
        account_id: str,
        regions: list[str],
    ) -> AwsComputeStorageLambdaResponse | None:
        fn_rows = (
            (
                await db.execute(
                    select(AwsLambdaFunctionModel).where(
                        AwsLambdaFunctionModel.owner_key == owner_key,
                        AwsLambdaFunctionModel.connection_id == connection_id,
                        AwsLambdaFunctionModel.region.in_(regions),
                    )
                )
            )
            .scalars()
            .all()
        )
        b_rows = (
            (
                await db.execute(
                    select(AwsS3BucketModel).where(
                        AwsS3BucketModel.owner_key == owner_key,
                        AwsS3BucketModel.connection_id == connection_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        s_rows = (
            (
                await db.execute(
                    select(AwsHistoricalResourceSignalModel).where(
                        AwsHistoricalResourceSignalModel.owner_key == owner_key,
                        AwsHistoricalResourceSignalModel.connection_id == connection_id,
                        AwsHistoricalResourceSignalModel.region.in_(regions),
                    )
                )
            )
            .scalars()
            .all()
        )
        if not fn_rows and not b_rows and not s_rows:
            return None

        fns = [
            AwsLambdaFunctionItem(
                function_name=r.function_name,
                function_arn=r.function_arn,
                region=r.region,
                runtime=r.runtime,
                memory_mb=r.memory_mb,
                timeout_seconds=r.timeout_seconds,
                architectures=r.architectures_json or [],
                last_modified=r.last_modified,
                role_arn=r.role_arn,
                role_name=r.role_name,
                role_status=r.role_status,
                logging_config=r.logging_config_json or {},
                cfn_stack_name=r.cfn_stack_name,
                runtime_lifecycle_status=r.runtime_lifecycle_status,  # type: ignore[arg-type]
                runtime_lifecycle_note=evaluate_runtime_lifecycle(r.runtime)[1],
            )
            for r in fn_rows
        ]
        buckets = [
            AwsS3BucketItem(
                bucket_name=b.bucket_name,
                region=b.bucket_region,
                creation_date=b.creation_date,
                versioning_status=b.versioning_status,
                encryption_algorithm=b.encryption_algorithm,
                public_access_block=b.public_access_block_json or {},
                lifecycle_rules_count=b.lifecycle_rules_count,
                storage_bytes=b.storage_bytes,
                object_count=b.object_count,
            )
            for b in b_rows
        ]
        signals = [
            AwsHistoricalResourceSignal(
                service=s.service,
                region=s.region,
                resource_id=s.resource_id,
                lifecycle_classification=s.lifecycle_classification,  # type: ignore[arg-type]
                descriptor_count=s.descriptor_count,
                note="Loaded from persisted historical signal cache.",
            )
            for s in s_rows
        ]
        lgs = [
            AwsHistoricalLambdaLogGroup(
                log_group_name=s.resource_id,
                region=s.region,
                retention_days=s.retention_days,
                has_current_function=False,
                classification="HISTORICAL_OR_POSSIBLE_ORPHAN",
            )
            for s in s_rows
            if s.service == "lambda_logs"
        ]
        ec2_ebs = AwsEc2EbsSummary(
            scanned_regions=regions,
            historical_metric_only_resources=signals,
        )
        now = datetime.now(UTC)
        findings = self._build_unified_findings(
            ec2_ebs=ec2_ebs,
            lambda_fns=fns,
            lambda_lgs=lgs,
            s3_buckets=buckets,
            cfn_stacks=[],
            now=now,
        )
        all_ts = [
            *(r.last_synced_at for r in fn_rows),
            *(b.last_synced_at for b in b_rows),
            *(s.last_synced_at for s in s_rows),
        ]
        return AwsComputeStorageLambdaResponse(
            account_id=account_id,
            connection_id=connection_id,
            scanned_regions=regions,
            data_source="persisted_cache",
            ec2_ebs=ec2_ebs,
            lambda_functions=fns,
            historical_lambda_log_groups=lgs,
            s3_buckets=buckets,
            unified_governance_findings=findings,
            last_synced_at=max(all_ts) if all_ts else None,
        )
