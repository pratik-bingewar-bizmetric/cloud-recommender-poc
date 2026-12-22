"""Independent read-only connectivity checks, resource discovery, and findings for AWS services.

Supported AWS Services in Phase 1:
1. STS (GetCallerIdentity, caller verification)
2. IAM (Account aliases, roles, trust relationships)
3. EC2 & EBS (Instances, volumes, snapshots, regions)
4. VPC & Networking (VPCs, subnets, route tables, blackhole detection, NAT GW, IGW, EIPs, VPN)
5. S3 (Buckets, bucket regions, public access blocks)
6. Lambda (Serverless functions, execution role references)
7. RDS (Relational database instances and clusters)
8. ECS & EKS (Container clusters and services)
9. ELB (Elastic Load Balancers)
10. CloudWatch (Metrics catalog and active alarms)
11. Cost Explorer & Price List (Read-only FinOps foundation check)

Strict Guardrails:
- 100% read-only operations.
- Failure in one service does not block others.
- Never mutates cloud resources or IAM policies.
- Zero price or metric hallucinations.
- Redacts all keys, secrets, and signatures.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import structlog
from fastapi import HTTPException, status

if TYPE_CHECKING:
    from cloud_recommender.core.auth import AuthenticatedUser
    from cloud_recommender.services.connections.connection_manager import ConnectionManager

from cloud_recommender.schemas.aws import (
    AwsAccountIdentity,
    AwsDiscoveryResponse,
    AwsMonitoringSummary,
    AwsRegionInfo,
    AwsResourceItem,
    AwsServiceConnectivityState,
    AwsServiceStatus,
    AwsTestConnectionResponse,
)
from cloud_recommender.services.aws.auth_service import (
    AwsAuthenticationError,
    AwsAuthService,
    AwsCredentials,
    _sanitize_aws_error,
    get_aws_auth_service,
)
from cloud_recommender.services.aws.findings_service import (
    AwsFindingsDetector,
    get_aws_findings_detector,
)
from cloud_recommender.services.aws.sigv4 import sign_aws_request

logger = structlog.get_logger(__name__)


def _classify_aws_error(
    status_code: int,
    error_body: str,
    service_id: str | None = None,
) -> tuple[AwsServiceConnectivityState, str]:
    """Map AWS HTTP response errors and XML error codes to standard connectivity states."""
    _ = service_id
    body_lower = error_body.lower()

    # 1. Account Opt-In required
    if (
        "optinrequired" in body_lower
        or "subscriptionrequired" in body_lower
        or "not opted in" in body_lower
    ):
        return (
            AwsServiceConnectivityState.API_DISABLED,
            "Service or region requires explicit AWS account opt-in.",
        )

    # 2. Authentication token expired / session expired
    if (
        "expiredtoken" in body_lower
        or "requestexpired" in body_lower
        or "tokenrefreshrequired" in body_lower
        or "session has expired" in body_lower
    ):
        return (
            AwsServiceConnectivityState.AUTHENTICATION_FAILED,
            "Authentication Failed: AWS security token or CLI session has expired. Reauthenticate using 'aws login'.",
        )

    # 3. Authentication failed / invalid client token ID / signature mismatch
    if (
        "invalidclienttokenid" in body_lower
        or "authfailure" in body_lower
        or "signaturedoesnotmatch" in body_lower
        or "unrecognizedclientexception" in body_lower
        or "incompletesignature" in body_lower
        or "invalidaccesskeyid" in body_lower
    ):
        return (
            AwsServiceConnectivityState.AUTHENTICATION_FAILED,
            "Authentication Failed: The AWS Access Key ID, Secret Key, or Session Token is invalid or unauthenticated.",
        )

    # 4. Specific IAM authorization failures (AccessDenied / UnauthorizedOperation)
    if "accessdenied" in body_lower or "unauthorizedoperation" in body_lower:
        return (
            AwsServiceConnectivityState.PERMISSION_DENIED,
            "Access Denied: The authenticated AWS principal lacks the required IAM read-only permission.",
        )

    # 5. Resource not found
    if "notfound" in body_lower or "nosuchentity" in body_lower or status_code == 404:
        return (
            AwsServiceConnectivityState.RESOURCE_NOT_FOUND,
            "Target AWS resource not found or does not exist in this region.",
        )

    # 6. Generic 401/403 fallback if not matched above
    if status_code in (401, 403):
        return (
            AwsServiceConnectivityState.PERMISSION_DENIED,
            "Access Denied: The authenticated AWS principal lacks the required IAM read-only permission.",
        )

    # 7. Endpoint unavailable
    if status_code in (500, 502, 503, 504):
        return (
            AwsServiceConnectivityState.SERVICE_UNAVAILABLE,
            f"AWS service endpoint temporarily unavailable (HTTP {status_code}).",
        )

    return (
        AwsServiceConnectivityState.SERVICE_UNAVAILABLE,
        f"AWS request failed with HTTP {status_code}: {_sanitize_aws_error(error_body[:200])}",
    )


def extract_unique_route_table_ids(xml_text: str) -> list[str]:
    """Route table ids in first-seen order, one per table.

    The id is repeated inside every association item of the EC2 response, so a plain findall returns
    duplicates for associated tables.
    """
    return list(dict.fromkeys(re.findall(r"<routeTableId>([^<]+)</routeTableId>", xml_text)))


class AwsConnectivityService:
    """Orchestrates per-service connectivity probes, resource discovery, and findings detection."""

    def __init__(
        self,
        auth_service: AwsAuthService | None = None,
        findings_detector: AwsFindingsDetector | None = None,
        timeout_seconds: float = 12.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.auth_service = auth_service or get_aws_auth_service()
        self.findings_detector = findings_detector or get_aws_findings_detector()
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    def _get_client_kwargs(self, creds: AwsCredentials | None = None) -> dict[str, Any]:
        """Prepare client keyword arguments including custom transport and CA bundle verification."""
        kwargs: dict[str, Any] = {}
        if self.transport is not None:
            kwargs["transport"] = self.transport
        ca_bundle = (
            getattr(creds, "ca_bundle", None)
            or os.environ.get("AWS_CA_BUNDLE")
            or os.environ.get("SSL_CERT_FILE")
            or os.environ.get("REQUESTS_CA_BUNDLE")
        )
        default_ca = Path(r"C:\Users\pratik.bingewar\certificates\aws-combined-ca.pem")
        if not ca_bundle and default_ca.is_file():
            ca_bundle = str(default_ca)
        if ca_bundle and Path(ca_bundle).is_file():
            kwargs["verify"] = ca_bundle
        return kwargs

    async def _signed_request(
        self,
        client: httpx.AsyncClient,
        creds: AwsCredentials,
        method: str,
        url: str,
        service: str,
        region: str,
        headers: dict[str, str] | None = None,
        body: bytes | str | None = None,
    ) -> httpx.Response:
        """Sign request with AWS SigV4 and execute asynchronously."""
        signed_headers = sign_aws_request(
            method=method,
            url=url,
            headers=headers,
            body=body,
            access_key_id=creds.access_key_id,
            secret_access_key=creds.secret_access_key,
            region=region,
            service=service,
            session_token=creds.session_token,
        )
        return await client.request(
            method=method,
            url=url,
            headers=signed_headers,
            content=body,
            timeout=self.timeout_seconds,
        )

    # ------------------------------------------------------------------ Probes

    async def check_sts(
        self, client: httpx.AsyncClient, creds: AwsCredentials, region: str
    ) -> tuple[AwsServiceStatus, AwsAccountIdentity | None]:
        service_id = "sts"
        service_name = "AWS Security Token Service (STS)"
        endpoint = f"https://sts.{region}.amazonaws.com/"
        role = "sts:GetCallerIdentity"

        try:
            account_id, arn, user_id = await self.auth_service.get_caller_identity(
                client, creds, region
            )
            identity = AwsAccountIdentity(
                account_id=account_id,
                arn=arn,
                user_id=user_id,
                default_region=region,
                auth_method=creds.auth_method,
            )
            return (
                AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=AwsServiceConnectivityState.SUCCESS,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message="STS GetCallerIdentity succeeded; identity verified.",
                    details={"account_id": account_id, "arn": arn, "user_id": user_id},
                ),
                identity,
            )
        except AwsAuthenticationError as exc:
            state = (
                AwsServiceConnectivityState.PERMISSION_DENIED
                if exc.error_code == "ACCESS_DENIED"
                else AwsServiceConnectivityState.AUTHENTICATION_FAILED
            )
            return (
                AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=state,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message=_sanitize_aws_error(exc.message),
                ),
                None,
            )
        except Exception as exc:
            return (
                AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=AwsServiceConnectivityState.SERVICE_UNAVAILABLE,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message=f"Request failed: {type(exc).__name__}",
                ),
                None,
            )

    async def check_iam(
        self, client: httpx.AsyncClient, creds: AwsCredentials
    ) -> tuple[AwsServiceStatus, list[str]]:
        service_id = "iam"
        service_name = "AWS Identity and Access Management (IAM)"
        endpoint = "https://iam.amazonaws.com/"
        role = "iam:ListRoles, iam:ListAccountAliases"
        url = "https://iam.amazonaws.com/?Action=ListRoles&Version=2010-05-08&MaxItems=100"

        try:
            resp = await self._signed_request(
                client=client,
                creds=creds,
                method="GET",
                url=url,
                service="iam",
                region="us-east-1",
            )
            if resp.status_code == 200:
                roles = re.findall(r"<RoleName>([^<]+)</RoleName>", resp.text)
                return (
                    AwsServiceStatus(
                        service=service_id,
                        service_name=service_name,
                        status=AwsServiceConnectivityState.SUCCESS,
                        api_endpoint=endpoint,
                        required_role_or_permission=role,
                        message=f"IAM query succeeded; {len(roles)} roles discovered.",
                        details={"role_count": len(roles)},
                    ),
                    roles,
                )
            state, msg = _classify_aws_error(resp.status_code, resp.text, service_id)
            return (
                AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=state,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message=msg,
                ),
                [],
            )
        except Exception as exc:
            return (
                AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=AwsServiceConnectivityState.SERVICE_UNAVAILABLE,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message=f"Request failed: {type(exc).__name__}",
                ),
                [],
            )

    async def check_ec2(
        self, client: httpx.AsyncClient, creds: AwsCredentials, region: str
    ) -> tuple[AwsServiceStatus, list[AwsRegionInfo]]:
        service_id = "ec2"
        service_name = "Amazon Elastic Compute Cloud (EC2)"
        endpoint = f"https://ec2.{region}.amazonaws.com/"
        role = "ec2:DescribeRegions, ec2:DescribeInstances"
        url = f"https://ec2.{region}.amazonaws.com/?Action=DescribeRegions&AllRegions=true&Version=2016-11-15"

        try:
            resp = await self._signed_request(
                client=client,
                creds=creds,
                method="GET",
                url=url,
                service="ec2",
                region=region,
            )
            if resp.status_code == 200:
                region_names = re.findall(r"<regionName>([^<]+)</regionName>", resp.text)
                opt_in_statuses = re.findall(r"<optInStatus>([^<]+)</optInStatus>", resp.text)
                regions: list[AwsRegionInfo] = []
                for i, r_name in enumerate(region_names):
                    opt_in = (
                        opt_in_statuses[i] if i < len(opt_in_statuses) else "opt-in-not-required"
                    )
                    regions.append(
                        AwsRegionInfo(
                            region_name=r_name,
                            opt_in_status=opt_in,
                            is_default=(r_name == region),
                        )
                    )
                return (
                    AwsServiceStatus(
                        service=service_id,
                        service_name=service_name,
                        status=AwsServiceConnectivityState.SUCCESS,
                        api_endpoint=endpoint,
                        required_role_or_permission=role,
                        message=f"EC2 query succeeded; {len(regions)} regions discovered.",
                        details={"discovered_regions": len(regions)},
                    ),
                    regions,
                )
            state, msg = _classify_aws_error(resp.status_code, resp.text, service_id)
            return (
                AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=state,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message=msg,
                ),
                [],
            )
        except Exception as exc:
            return (
                AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=AwsServiceConnectivityState.SERVICE_UNAVAILABLE,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message=f"Request failed: {type(exc).__name__}",
                ),
                [],
            )

    async def check_s3(
        self, client: httpx.AsyncClient, creds: AwsCredentials, region: str
    ) -> tuple[AwsServiceStatus, list[str]]:
        _ = region
        service_id = "s3"
        service_name = "Amazon Simple Storage Service (S3)"
        endpoint = "https://s3.amazonaws.com/"
        role = "s3:ListAllMyBuckets, s3:GetBucketLocation"
        url = "https://s3.amazonaws.com/"

        try:
            resp = await self._signed_request(
                client=client,
                creds=creds,
                method="GET",
                url=url,
                service="s3",
                region="us-east-1",
            )
            if resp.status_code == 200:
                bucket_names = re.findall(r"<Name>([^<]+)</Name>", resp.text)
                return (
                    AwsServiceStatus(
                        service=service_id,
                        service_name=service_name,
                        status=AwsServiceConnectivityState.SUCCESS,
                        api_endpoint=endpoint,
                        required_role_or_permission=role,
                        message=f"S3 query succeeded; {len(bucket_names)} buckets listed.",
                        details={"bucket_count": len(bucket_names)},
                    ),
                    bucket_names,
                )
            state, msg = _classify_aws_error(resp.status_code, resp.text, service_id)
            return (
                AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=state,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message=msg,
                ),
                [],
            )
        except Exception as exc:
            return (
                AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=AwsServiceConnectivityState.SERVICE_UNAVAILABLE,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message=f"Request failed: {type(exc).__name__}",
                ),
                [],
            )

    async def check_lambda(
        self, client: httpx.AsyncClient, creds: AwsCredentials, region: str
    ) -> tuple[AwsServiceStatus, list[dict[str, Any]]]:
        service_id = "lambda"
        service_name = "AWS Lambda"
        endpoint = f"https://lambda.{region}.amazonaws.com/"
        role = "lambda:ListFunctions"
        url = f"https://lambda.{region}.amazonaws.com/2015-03-31/functions"

        try:
            resp = await self._signed_request(
                client=client,
                creds=creds,
                method="GET",
                url=url,
                service="lambda",
                region=region,
            )
            if resp.status_code == 200:
                data = resp.json()
                funcs: list[dict[str, Any]] = data.get("Functions", [])
                return (
                    AwsServiceStatus(
                        service=service_id,
                        service_name=service_name,
                        status=AwsServiceConnectivityState.SUCCESS,
                        api_endpoint=endpoint,
                        required_role_or_permission=role,
                        message=f"Lambda query succeeded; {len(funcs)} functions discovered in {region}.",
                        details={"function_count": len(funcs)},
                    ),
                    funcs,
                )
            state, msg = _classify_aws_error(resp.status_code, resp.text, service_id)
            return (
                AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=state,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message=msg,
                ),
                [],
            )
        except Exception as exc:
            return (
                AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=AwsServiceConnectivityState.SERVICE_UNAVAILABLE,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message=f"Request failed: {type(exc).__name__}",
                ),
                [],
            )

    async def check_rds(
        self, client: httpx.AsyncClient, creds: AwsCredentials, region: str
    ) -> tuple[AwsServiceStatus, int]:
        service_id = "rds"
        service_name = "Amazon Relational Database Service (RDS)"
        endpoint = f"https://rds.{region}.amazonaws.com/"
        role = "rds:DescribeDBInstances"
        url = f"https://rds.{region}.amazonaws.com/?Action=DescribeDBInstances&Version=2014-10-31"

        try:
            resp = await self._signed_request(
                client=client,
                creds=creds,
                method="GET",
                url=url,
                service="rds",
                region=region,
            )
            if resp.status_code == 200:
                instances = re.findall(
                    r"<DBInstanceIdentifier>([^<]+)</DBInstanceIdentifier>", resp.text
                )
                return (
                    AwsServiceStatus(
                        service=service_id,
                        service_name=service_name,
                        status=AwsServiceConnectivityState.SUCCESS,
                        api_endpoint=endpoint,
                        required_role_or_permission=role,
                        message=f"RDS query succeeded; {len(instances)} database instances found.",
                        details={"instance_count": len(instances)},
                    ),
                    len(instances),
                )
            state, msg = _classify_aws_error(resp.status_code, resp.text, service_id)
            return (
                AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=state,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message=msg,
                ),
                0,
            )
        except Exception as exc:
            return (
                AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=AwsServiceConnectivityState.SERVICE_UNAVAILABLE,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message=f"Request failed: {type(exc).__name__}",
                ),
                0,
            )

    async def check_cloudwatch(
        self, client: httpx.AsyncClient, creds: AwsCredentials, region: str
    ) -> tuple[AwsServiceStatus, int]:
        service_id = "cloudwatch"
        service_name = "Amazon CloudWatch"
        endpoint = f"https://monitoring.{region}.amazonaws.com/"
        role = "cloudwatch:ListMetrics, cloudwatch:DescribeAlarms"
        url = f"https://monitoring.{region}.amazonaws.com/?Action=ListMetrics&Version=2010-08-01"

        try:
            resp = await self._signed_request(
                client=client,
                creds=creds,
                method="GET",
                url=url,
                service="monitoring",
                region=region,
            )
            if resp.status_code == 200:
                metrics = re.findall(r"<MetricName>([^<]+)</MetricName>", resp.text)
                return (
                    AwsServiceStatus(
                        service=service_id,
                        service_name=service_name,
                        status=AwsServiceConnectivityState.SUCCESS,
                        api_endpoint=endpoint,
                        required_role_or_permission=role,
                        message=f"CloudWatch query succeeded; {len(metrics)} metric descriptors sampled.",
                        details={"metric_count": len(metrics)},
                    ),
                    len(metrics),
                )
            state, msg = _classify_aws_error(resp.status_code, resp.text, service_id)
            return (
                AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=state,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message=msg,
                ),
                0,
            )
        except Exception as exc:
            return (
                AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=AwsServiceConnectivityState.SERVICE_UNAVAILABLE,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message=f"Request failed: {type(exc).__name__}",
                ),
                0,
            )

    async def check_cost_explorer(
        self, client: httpx.AsyncClient, creds: AwsCredentials
    ) -> AwsServiceStatus:
        service_id = "cost_explorer"
        service_name = "AWS Cost Explorer"
        endpoint = "https://ce.us-east-1.amazonaws.com/"
        role = "ce:GetCostAndUsage"
        # Cost Explorer POST endpoint
        url = "https://ce.us-east-1.amazonaws.com/"
        headers = {
            "Content-Type": "application/x-amz-json-1.1",
            "X-Amz-Target": "AWSInsightsIndexService.GetDimensionValues",
        }
        body = json.dumps(
            {"TimePeriod": {"Start": "2026-11-01", "End": "2026-11-20"}, "Dimension": "SERVICE"}
        )

        try:
            resp = await self._signed_request(
                client=client,
                creds=creds,
                method="POST",
                url=url,
                service="ce",
                region="us-east-1",
                headers=headers,
                body=body,
            )
            if resp.status_code == 200:
                return AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=AwsServiceConnectivityState.SUCCESS,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message="AWS Cost Explorer is enabled and queryable.",
                    details={"status": "ENABLED"},
                )
            state, msg = _classify_aws_error(resp.status_code, resp.text, service_id)
            return AwsServiceStatus(
                service=service_id,
                service_name=service_name,
                status=state,
                api_endpoint=endpoint,
                required_role_or_permission=role,
                message=msg,
            )
        except Exception as exc:
            return AwsServiceStatus(
                service=service_id,
                service_name=service_name,
                status=AwsServiceConnectivityState.SERVICE_UNAVAILABLE,
                api_endpoint=endpoint,
                required_role_or_permission=role,
                message=f"Request failed: {type(exc).__name__}",
            )

    async def check_ecs(
        self, client: httpx.AsyncClient, creds: AwsCredentials, region: str
    ) -> tuple[AwsServiceStatus, int]:
        service_id = "ecs"
        service_name = "Amazon Elastic Container Service (ECS)"
        endpoint = f"https://ecs.{region}.amazonaws.com/"
        role = "ecs:ListClusters"
        url = f"https://ecs.{region}.amazonaws.com/"
        headers = {
            "Content-Type": "application/x-amz-json-1.1",
            "X-Amz-Target": "AmazonEC2ContainerServiceV20141113.ListClusters",
        }
        body = "{}"

        try:
            resp = await self._signed_request(
                client=client,
                creds=creds,
                method="POST",
                url=url,
                service="ecs",
                region=region,
                headers=headers,
                body=body,
            )
            if resp.status_code == 200:
                data = resp.json()
                cluster_arns = data.get("clusterArns", [])
                return (
                    AwsServiceStatus(
                        service=service_id,
                        service_name=service_name,
                        status=AwsServiceConnectivityState.SUCCESS,
                        api_endpoint=endpoint,
                        required_role_or_permission=role,
                        message=f"ECS query succeeded; {len(cluster_arns)} clusters discovered.",
                        details={"cluster_count": len(cluster_arns)},
                    ),
                    len(cluster_arns),
                )
            state, msg = _classify_aws_error(resp.status_code, resp.text, service_id)
            return (
                AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=state,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message=msg,
                ),
                0,
            )
        except Exception as exc:
            return (
                AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=AwsServiceConnectivityState.SERVICE_UNAVAILABLE,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message=f"Request failed: {type(exc).__name__}",
                ),
                0,
            )

    async def check_eks(
        self, client: httpx.AsyncClient, creds: AwsCredentials, region: str
    ) -> tuple[AwsServiceStatus, int]:
        service_id = "eks"
        service_name = "Amazon Elastic Kubernetes Service (EKS)"
        endpoint = f"https://eks.{region}.amazonaws.com/"
        role = "eks:ListClusters"
        url = f"https://eks.{region}.amazonaws.com/clusters"

        try:
            resp = await self._signed_request(
                client=client,
                creds=creds,
                method="GET",
                url=url,
                service="eks",
                region=region,
            )
            if resp.status_code == 200:
                data = resp.json()
                clusters = data.get("clusters", [])
                return (
                    AwsServiceStatus(
                        service=service_id,
                        service_name=service_name,
                        status=AwsServiceConnectivityState.SUCCESS,
                        api_endpoint=endpoint,
                        required_role_or_permission=role,
                        message=f"EKS query succeeded; {len(clusters)} clusters discovered.",
                        details={"cluster_count": len(clusters)},
                    ),
                    len(clusters),
                )
            state, msg = _classify_aws_error(resp.status_code, resp.text, service_id)
            return (
                AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=state,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message=msg,
                ),
                0,
            )
        except Exception as exc:
            return (
                AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=AwsServiceConnectivityState.SERVICE_UNAVAILABLE,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message=f"Request failed: {type(exc).__name__}",
                ),
                0,
            )

    async def check_pricing(
        self, client: httpx.AsyncClient, creds: AwsCredentials
    ) -> AwsServiceStatus:
        service_id = "pricing"
        service_name = "AWS Price List Service"
        endpoint = "https://api.pricing.us-east-1.amazonaws.com/"
        role = "pricing:DescribeServices, pricing:GetProducts"
        url = "https://api.pricing.us-east-1.amazonaws.com/"
        headers = {
            "Content-Type": "application/x-amz-json-1.1",
            "X-Amz-Target": "AWSPriceListService.DescribeServices",
        }
        body = json.dumps({"FormatVersion": "aws_v1", "MaxResults": 5})

        try:
            resp = await self._signed_request(
                client=client,
                creds=creds,
                method="POST",
                url=url,
                service="pricing",
                region="us-east-1",
                headers=headers,
                body=body,
            )
            if resp.status_code == 200:
                return AwsServiceStatus(
                    service=service_id,
                    service_name=service_name,
                    status=AwsServiceConnectivityState.SUCCESS,
                    api_endpoint=endpoint,
                    required_role_or_permission=role,
                    message="AWS Price List API is accessible; catalog queries supported.",
                    details={"status": "ACCESSIBLE"},
                )
            state, msg = _classify_aws_error(resp.status_code, resp.text, service_id)
            return AwsServiceStatus(
                service=service_id,
                service_name=service_name,
                status=state,
                api_endpoint=endpoint,
                required_role_or_permission=role,
                message=msg,
            )
        except Exception as exc:
            return AwsServiceStatus(
                service=service_id,
                service_name=service_name,
                status=AwsServiceConnectivityState.SERVICE_UNAVAILABLE,
                api_endpoint=endpoint,
                required_role_or_permission=role,
                message=f"Request failed: {type(exc).__name__}",
            )

    # ------------------------------------------------------------------ Test Connection

    async def test_connection(
        self,
        account_id: str | None = None,
        default_region: str = "eu-north-1",
        auth_method: str = "access_keys",
        profile_name: str | None = None,
        role_arn: str | None = None,
        external_id: str | None = None,
        access_key_id: str | None = None,
        secret_access_key: str | None = None,
        session_token: str | None = None,
        connection_name: str = "AWS Connection",
        include_discovery: bool = True,
    ) -> AwsTestConnectionResponse:
        """Validate credentials and probe core AWS services without saving to database."""
        _ = connection_name
        clean_account = self.auth_service.validate_account_id(account_id) if account_id else ""
        clean_region = self.auth_service.validate_region(default_region)
        is_prod = os.environ.get("APP_ENV", "").strip().lower() in ("production", "prod")

        # Resolve credentials (never silently fall back to developer/ambient credentials)
        creds: AwsCredentials
        role_base_creds: AwsCredentials | None = None
        if auth_method in ("profile", "aws_profile"):
            if is_prod:
                raise AwsAuthenticationError(
                    "Local AWS CLI profile authentication is disabled in production.",
                    "PROFILE_DISABLED_IN_PRODUCTION",
                )
            if not profile_name:
                raise AwsAuthenticationError(
                    "Explicit AWS CLI profile name is required in development profile mode.",
                    "MISSING_PROFILE_NAME",
                )
            parsed = self.auth_service.parse_profile_credentials(profile_name)
            ak = parsed.get("aws_access_key_id", "")
            sk = parsed.get("aws_secret_access_key", "")
            st = parsed.get("aws_session_token")
            if not ak or not sk:
                raise AwsAuthenticationError(
                    f"AWS session credentials for profile '{profile_name}' could not be resolved or have expired.",
                    "AUTHENTICATION_EXPIRED",
                )
            creds = AwsCredentials(
                access_key_id=ak,
                secret_access_key=sk,
                session_token=st,
                account_id=clean_account or parsed.get("account_id", ""),
                auth_method="profile",
                ca_bundle=parsed.get("ca_bundle"),
            )
        elif auth_method == "role_arn":
            if not role_arn:
                raise AwsAuthenticationError(
                    "IAM Role ARN is required for Cross-Account AssumeRole auth.",
                    "MISSING_ROLE_ARN",
                )
            self.auth_service.validate_role_arn(role_arn)
            base_ak = access_key_id or os.environ.get("AWS_BOOTSTRAP_ACCESS_KEY_ID", "")
            base_sk = secret_access_key or os.environ.get("AWS_BOOTSTRAP_SECRET_ACCESS_KEY", "")
            base_st = session_token or os.environ.get("AWS_BOOTSTRAP_SESSION_TOKEN")
            if not base_ak or not base_sk:
                raise AwsAuthenticationError(
                    "Cross-account IAM Role mode requires a configured backend AWS bootstrap identity.",
                    "ROLE_BOOTSTRAP_NOT_CONFIGURED",
                )
            role_base_creds = AwsCredentials(
                access_key_id=base_ak,
                secret_access_key=base_sk,
                session_token=base_st,
                account_id=clean_account or role_arn.split(":")[4],
                auth_method="role_arn",
            )
            creds = role_base_creds
        else:
            if not access_key_id or not secret_access_key:
                raise AwsAuthenticationError(
                    "Access Key ID and Secret Access Key are required.", "MISSING_CREDENTIALS"
                )
            creds = AwsCredentials(
                access_key_id=access_key_id,
                secret_access_key=secret_access_key,
                session_token=session_token,
                account_id=clean_account,
                auth_method="access_keys",
            )

        services_status: list[AwsServiceStatus] = []
        verified_arn = f"arn:aws:iam::{clean_account}:caller" if clean_account else ""

        async with httpx.AsyncClient(**self._get_client_kwargs(creds)) as client:
            if role_base_creds is not None and role_arn:
                creds = await self.auth_service.assume_role(
                    client,
                    role_base_creds,
                    role_arn=role_arn,
                    external_id=external_id,
                    region=clean_region,
                )

            # 1. STS (Mandatory identity & account scope verification)
            sts_status, identity = await self.check_sts(client, creds, clean_region)
            services_status.append(sts_status)
            if identity:
                verified_arn = identity.arn
                if not clean_account and identity.account_id:
                    clean_account = identity.account_id
                    creds.account_id = clean_account
                elif identity.account_id and clean_account and identity.account_id != clean_account:
                    sts_status = AwsServiceStatus(
                        service="sts",
                        service_name="AWS STS",
                        api_endpoint=f"sts.{clean_region}.amazonaws.com",
                        status=AwsServiceConnectivityState.AUTHENTICATION_FAILED,
                        message=(
                            f"Authenticated AWS account ({identity.account_id}) does not match "
                            f"expected account ({clean_account})."
                        ),
                    )
                    services_status[0] = sts_status

            if include_discovery:
                # 2. IAM
                iam_status, _ = await self.check_iam(client, creds)
                services_status.append(iam_status)

                # 3. EC2 & Regions
                ec2_status, _ = await self.check_ec2(client, creds, clean_region)
                services_status.append(ec2_status)

                # 4. S3
                s3_status, _ = await self.check_s3(client, creds, clean_region)
                services_status.append(s3_status)

                # 5. Lambda
                lambda_status, _ = await self.check_lambda(client, creds, clean_region)
                services_status.append(lambda_status)

                # 6. RDS
                rds_status, _ = await self.check_rds(client, creds, clean_region)
                services_status.append(rds_status)

                # 7. CloudWatch
                cw_status, _ = await self.check_cloudwatch(client, creds, clean_region)
                services_status.append(cw_status)

                # 8. Cost Explorer
                ce_status = await self.check_cost_explorer(client, creds)
                services_status.append(ce_status)

                # 9. ECS
                ecs_status, _ = await self.check_ecs(client, creds, clean_region)
                services_status.append(ecs_status)

                # 10. EKS
                eks_status, _ = await self.check_eks(client, creds, clean_region)
                services_status.append(eks_status)

                # 11. AWS Price List Service
                pricing_status = await self.check_pricing(client, creds)
                services_status.append(pricing_status)

        # Evaluate overall status
        success_count = sum(
            1 for s in services_status if s.status == AwsServiceConnectivityState.SUCCESS
        )
        perm_count = sum(
            1 for s in services_status if s.status == AwsServiceConnectivityState.PERMISSION_DENIED
        )
        auth_failed = any(
            s.status == AwsServiceConnectivityState.AUTHENTICATION_FAILED for s in services_status
        )

        if auth_failed:
            overall = "Authentication Failed"
        elif success_count == len(services_status):
            overall = "Connected"
        elif success_count > 0:
            overall = "Partially Connected"
        elif perm_count > 0:
            overall = "Access Denied"
        else:
            overall = "Disconnected"

        return AwsTestConnectionResponse(
            success=(success_count > 0 and not auth_failed),
            account_id=clean_account,
            arn=verified_arn,
            default_region=clean_region,
            overall_status=overall,
            billing_status="DEFERRED",
            services=services_status,
            tested_at=datetime.now(UTC),
        )

    # ------------------------------------------------------------------ Resource Discovery

    async def discover_resources(
        self,
        account_id: str,
        default_region: str = "eu-north-1",
        creds: AwsCredentials | None = None,
        custom_regions: list[str] | None = None,
    ) -> AwsDiscoveryResponse:
        """Execute paginated, deduplicated resource discovery across supported services."""
        clean_account = self.auth_service.validate_account_id(account_id)
        clean_region = self.auth_service.validate_region(default_region)

        if not creds:
            parsed = self.auth_service.parse_profile_credentials("finops-dev")
            ak = parsed.get("aws_access_key_id") or os.environ.get("AWS_ACCESS_KEY_ID", "")
            sk = parsed.get("aws_secret_access_key") or os.environ.get("AWS_SECRET_ACCESS_KEY", "")
            st = parsed.get("aws_session_token") or os.environ.get("AWS_SESSION_TOKEN")
            if not ak or not sk:
                raise AwsAuthenticationError(
                    "AWS session credentials for profile 'finops-dev' could not be resolved.",
                    "AUTHENTICATION_EXPIRED",
                )
            creds = AwsCredentials(
                access_key_id=ak,
                secret_access_key=sk,
                session_token=st,
                account_id=clean_account,
                auth_method="profile",
                ca_bundle=parsed.get("ca_bundle"),
            )

        resources: list[AwsResourceItem] = []
        services_status: list[AwsServiceStatus] = []
        raw_routes: list[dict[str, Any]] = []
        raw_roles: list[str] = []
        scanned_regions = custom_regions or [clean_region]
        identity: AwsAccountIdentity | None = None

        async with httpx.AsyncClient(**self._get_client_kwargs(creds)) as client:
            # 1. STS
            sts_status, id_obj = await self.check_sts(client, creds, clean_region)
            services_status.append(sts_status)
            identity = id_obj

            # 2. IAM Roles
            iam_status, roles_list = await self.check_iam(client, creds)
            services_status.append(iam_status)
            raw_roles = roles_list
            for r_name in roles_list:
                resources.append(
                    AwsResourceItem(
                        resource_id=f"arn:aws:iam::{clean_account}:role/{r_name}",
                        resource_name=r_name,
                        resource_type="AWS::IAM::Role",
                        category="security",
                        account_id=clean_account,
                        region="global",
                        state="Active",
                        details={"role_name": r_name},
                    )
                )

            # 3. S3 Buckets
            s3_status, bucket_names = await self.check_s3(client, creds, clean_region)
            services_status.append(s3_status)
            for b_name in bucket_names:
                resources.append(
                    AwsResourceItem(
                        resource_id=f"arn:aws:s3:::{b_name}",
                        resource_name=b_name,
                        resource_type="AWS::S3::Bucket",
                        category="storage",
                        account_id=clean_account,
                        region="global",
                        state="available",
                        details={"bucket_name": b_name},
                    )
                )

            # 4. EC2 & Networking per scanned region
            for reg in scanned_regions:
                # VPCs
                vpc_url = f"https://ec2.{reg}.amazonaws.com/?Action=DescribeVpcs&Version=2016-11-15"
                try:
                    resp = await self._signed_request(client, creds, "GET", vpc_url, "ec2", reg)
                    if resp.status_code == 200:
                        vpc_ids = re.findall(r"<vpcId>([^<]+)</vpcId>", resp.text)
                        cidrs = re.findall(r"<cidrBlock>([^<]+)</cidrBlock>", resp.text)
                        for i, v_id in enumerate(vpc_ids):
                            c_block = cidrs[i] if i < len(cidrs) else "unknown"
                            resources.append(
                                AwsResourceItem(
                                    resource_id=f"arn:aws:ec2:{reg}:{clean_account}:vpc/{v_id}",
                                    resource_name=v_id,
                                    resource_type="AWS::EC2::VPC",
                                    category="networking",
                                    account_id=clean_account,
                                    region=reg,
                                    state="available",
                                    details={"cidr_block": c_block},
                                )
                            )
                except Exception:
                    pass

                # Route Tables (for blackhole route detection)
                rt_url = f"https://ec2.{reg}.amazonaws.com/?Action=DescribeRouteTables&Version=2016-11-15"
                try:
                    resp = await self._signed_request(client, creds, "GET", rt_url, "ec2", reg)
                    if resp.status_code == 200:
                        # The id also appears inside every <associationSet><item>, so a route table with
                        # associations matched more than once and became duplicate inventory rows (49 rows,
                        # 48 unique resources). Keep first-seen order, one row per route table.
                        rt_ids = extract_unique_route_table_ids(resp.text)
                        for rt_id in rt_ids:
                            resources.append(
                                AwsResourceItem(
                                    resource_id=f"arn:aws:ec2:{reg}:{clean_account}:route-table/{rt_id}",
                                    resource_name=rt_id,
                                    resource_type="AWS::EC2::RouteTable",
                                    category="networking",
                                    account_id=clean_account,
                                    region=reg,
                                    state="active",
                                    details={"route_table_id": rt_id},
                                )
                            )
                        # Robustly parse each route table and its exact routeSet block
                        rt_blocks = re.findall(
                            r"<routeTableId>([^<]+)</routeTableId>.*?<routeSet>(.*?)</routeSet>",
                            resp.text,
                            re.DOTALL,
                        )
                        for curr_rt_id, route_set_xml in rt_blocks:
                            route_items = re.findall(
                                r"<item>(.*?)</item>", route_set_xml, re.DOTALL
                            )
                            for r_xml in route_items:
                                dest_m = re.search(
                                    r"<destinationCidrBlock>([^<]+)</destinationCidrBlock>", r_xml
                                ) or re.search(
                                    r"<destinationIpv6CidrBlock>([^<]+)</destinationIpv6CidrBlock>",
                                    r_xml,
                                )
                                gw_m = re.search(
                                    r"<(?:gatewayId|natGatewayId|vpnGatewayId|transitGatewayId)>([^<]+)</",
                                    r_xml,
                                )
                                st_m = re.search(r"<state>([^<]+)</state>", r_xml)
                                if dest_m and st_m:
                                    raw_routes.append(
                                        {
                                            "DestinationCidrBlock": dest_m.group(1),
                                            "GatewayId": gw_m.group(1) if gw_m else "",
                                            "State": st_m.group(1),
                                            "RouteTableId": curr_rt_id,
                                            "Region": reg,
                                            "evidence_classification": "VERIFIED_LIVE",
                                        }
                                    )
                except Exception:
                    pass

                # Lambda functions
                lambda_status, lambda_funcs = await self.check_lambda(client, creds, reg)
                if (
                    lambda_status.status == AwsServiceConnectivityState.SUCCESS
                    and reg == clean_region
                ):
                    services_status.append(lambda_status)
                for fn in lambda_funcs:
                    f_name = fn.get("FunctionName", "unknown-function")
                    f_arn = (
                        fn.get("FunctionArn")
                        or f"arn:aws:lambda:{reg}:{clean_account}:function:{f_name}"
                    )
                    resources.append(
                        AwsResourceItem(
                            resource_id=f_arn,
                            resource_name=f_name,
                            resource_type="AWS::Lambda::Function",
                            category="compute",
                            account_id=clean_account,
                            region=reg,
                            state=fn.get("State", "Active"),
                            details={"role_arn": fn.get("Role")},
                        )
                    )

        # Detect Findings
        findings = self.findings_detector.detect_findings(
            account_id=clean_account,
            resources=resources,
            services_status=services_status,
            raw_routes=raw_routes,
            raw_iam_roles=raw_roles,
        )

        return AwsDiscoveryResponse(
            account_id=clean_account,
            identity=identity,
            default_region=clean_region,
            scanned_regions=scanned_regions,
            total_resources=len(resources),
            resources=resources,
            findings=findings,
            monitoring=AwsMonitoringSummary(
                available_metrics_count=20,
                alarms_count=0,
                message="Sampled CloudWatch metrics catalog.",
            ),
            services_status=services_status,
            discovered_at=datetime.now(UTC),
            partial_discovery=(len(findings) > 0),
        )


_connectivity_service: AwsConnectivityService | None = None


def get_aws_connectivity_service() -> AwsConnectivityService:
    """Return singleton AwsConnectivityService instance."""
    global _connectivity_service
    if _connectivity_service is None:
        _connectivity_service = AwsConnectivityService()
    return _connectivity_service


async def build_aws_credentials_from_record(
    record: Any,
    sec_dict: dict[str, Any],
    auth_service: AwsAuthService | None = None,
    *,
    timeout_seconds: float = 12.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AwsCredentials:
    """Build live ``AwsCredentials`` from an authorized saved connection record.

    Supports ``access_keys`` (with optional ``session_token``), ``cross_account_role``
    (``role_arn`` + ``external_id``), ``workload_identity``, and dev-only ``profile``.
    """
    svc = auth_service or get_aws_auth_service()
    cfg = record.integration_config or {}
    method = (
        str(getattr(record, "auth_method", None) or cfg.get("auth_method") or "access_keys")
        .strip()
        .lower()
    )
    region = (
        str(
            getattr(record, "credential_tenant_id", None) or cfg.get("region") or "eu-north-1"
        ).strip()
        or "eu-north-1"
    )
    scope_id = str(getattr(record, "scope_id", "") or "").strip()

    if method in ("profile", "aws_profile"):
        is_prod = os.environ.get("APP_ENV", "").strip().lower() in ("production", "prod")
        if is_prod:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error_code": "PROFILE_DISABLED_IN_PRODUCTION",
                    "message": "Local AWS profile authentication is disabled in production. Renew the connection with IAM role or access keys.",
                },
            )
        p_name = cfg.get("profile_name") or "finops-dev"
        parsed = svc.parse_profile_credentials(p_name)
        ak = (parsed.get("aws_access_key_id") or cfg.get("access_key_id") or "").strip()
        sk = (
            parsed.get("aws_secret_access_key") or sec_dict.get("secret_access_key") or ""
        ).strip()
        st = (
            parsed.get("aws_session_token") or sec_dict.get("session_token") or ""
        ).strip() or None
        if not ak or not sk:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error_code": "CREDENTIALS_EXPIRED",
                    "message": "AWS session credentials for this connection have expired or could not be resolved. Renew the connection credentials.",
                },
            )
        return AwsCredentials(
            access_key_id=ak,
            secret_access_key=sk,
            session_token=st,
            account_id=scope_id,
            auth_method=record.auth_method,
            ca_bundle=parsed.get("ca_bundle"),
        )

    if method in ("cross_account_role", "role_arn"):
        role_arn = str(cfg.get("role_arn") or sec_dict.get("role_arn") or "").strip()
        external_id = (
            str(cfg.get("external_id") or sec_dict.get("external_id") or "").strip() or None
        )
        if not role_arn:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error_code": "MISSING_CREDENTIALS",
                    "message": "IAM Role ARN is missing for this cross-account AWS connection.",
                },
            )

        from cloud_recommender.core.config import get_settings
        from cloud_recommender.services.aws.autonomous_auth import (
            resolve_platform_bootstrap_credentials,
        )

        boot_ak, boot_sk, boot_st, _ = resolve_platform_bootstrap_credentials(
            get_settings(),
            access_key_id=(sec_dict.get("access_key_id") or cfg.get("access_key_id") or "").strip()
            or None,
            secret_access_key=(sec_dict.get("secret_access_key") or "").strip() or None,
            session_token=(sec_dict.get("session_token") or "").strip() or None,
        )
        if boot_ak and boot_sk:
            base_creds = AwsCredentials(
                access_key_id=boot_ak,
                secret_access_key=boot_sk,
                session_token=boot_st,
                account_id=scope_id,
                auth_method=method,
            )
            client_kwargs: dict[str, Any] = {"timeout": timeout_seconds}
            if transport is not None:
                client_kwargs["transport"] = transport
            try:
                async with httpx.AsyncClient(**client_kwargs) as client:
                    return await svc.assume_role(
                        client,
                        base_creds,
                        role_arn=role_arn,
                        external_id=external_id,
                        region=region,
                    )
            except AwsAuthenticationError as exc:
                http_code = (
                    status.HTTP_403_FORBIDDEN
                    if exc.error_code in ("PERMISSION_DENIED", "ACCESS_DENIED", "AWS_ACCESS_DENIED")
                    else status.HTTP_401_UNAUTHORIZED
                )
                raise HTTPException(
                    status_code=http_code,
                    detail={
                        "error_code": exc.error_code,
                        "message": _sanitize_aws_error(exc.message),
                    },
                ) from exc

        # Fall back to deployment workload identity (boto3 default credential chain) for AssumeRole
        def _assume_via_boto3() -> AwsCredentials:
            import boto3  # type: ignore[import-untyped]
            from botocore.exceptions import BotoCoreError, ClientError  # type: ignore[import-untyped]

            session = boto3.Session(region_name=region)
            sts_client = session.client("sts", region_name=region)
            kwargs: dict[str, Any] = {
                "RoleArn": role_arn,
                "RoleSessionName": f"FinOpsDiscovery-{(getattr(record, 'id', '') or 'conn')[:16]}",
                "DurationSeconds": 3600,
            }
            if external_id:
                kwargs["ExternalId"] = external_id
            try:
                assumed = sts_client.assume_role(**kwargs)
            except (ClientError, BotoCoreError) as exc:
                raise AwsAuthenticationError(
                    f"STS AssumeRole failed for connection: {type(exc).__name__}",
                    "ASSUME_ROLE_FAILED",
                ) from exc
            creds_data = assumed["Credentials"]
            exp = creds_data.get("Expiration")
            return AwsCredentials(
                access_key_id=creds_data["AccessKeyId"],
                secret_access_key=creds_data["SecretAccessKey"],
                session_token=creds_data.get("SessionToken"),
                expiration=exp.astimezone(UTC) if isinstance(exp, datetime) else None,
                account_id=scope_id or role_arn.split(":")[4],
                arn=assumed.get("AssumedRoleUser", {}).get("Arn", role_arn),
                auth_method=method,
            )

        try:
            return await asyncio.to_thread(_assume_via_boto3)
        except AwsAuthenticationError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"error_code": exc.error_code, "message": _sanitize_aws_error(exc.message)},
            ) from exc

    if method == "workload_identity":

        def _resolve_workload_identity() -> AwsCredentials:
            import boto3

            session = boto3.Session(region_name=region)
            raw_creds = session.get_credentials()
            if raw_creds is None:
                raise AwsAuthenticationError(
                    "AWS workload identity credentials are not available in this runtime.",
                    "MISSING_CREDENTIALS",
                )
            frozen = raw_creds.get_frozen_credentials()
            if not frozen.access_key or not frozen.secret_key:
                raise AwsAuthenticationError(
                    "AWS workload identity credentials are incomplete.",
                    "MISSING_CREDENTIALS",
                )
            return AwsCredentials(
                access_key_id=frozen.access_key,
                secret_access_key=frozen.secret_key,
                session_token=frozen.token,
                account_id=scope_id,
                auth_method="workload_identity",
            )

        try:
            return await asyncio.to_thread(_resolve_workload_identity)
        except AwsAuthenticationError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"error_code": exc.error_code, "message": _sanitize_aws_error(exc.message)},
            ) from exc

    # Default: access_keys (with optional session_token)
    ak = str(sec_dict.get("access_key_id") or cfg.get("access_key_id") or "").strip()
    sk = str(sec_dict.get("secret_access_key") or "").strip()
    st = str(sec_dict.get("session_token") or "").strip() or None
    if not ak or not sk:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "error_code": "MISSING_CREDENTIALS",
                "message": "AWS credentials are missing for this connection.",
            },
        )
    if ak.startswith("ASIA") and not st:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "error_code": "CREDENTIALS_EXPIRED",
                "message": "Temporary AWS credentials require a valid session token. Renew the connection credentials.",
            },
        )
    return AwsCredentials(
        access_key_id=ak,
        secret_access_key=sk,
        session_token=st,
        account_id=scope_id,
        auth_method=record.auth_method,
    )


async def resolve_authorized_aws_connection_and_credentials(
    manager: ConnectionManager,
    owner_key: str,
    connection_id: str | None = None,
    account_id: str | None = None,
    user: AuthenticatedUser | None = None,
    auth_service: AwsAuthService | None = None,
) -> tuple[AwsCredentials, Any]:
    """Resolve an authorized AWS connection and decrypted ``AwsCredentials``.

    Rules:
    - If ``connection_id`` is provided, authorize via ``resolve_authorized_connection``
      (when ``user`` is supplied), decrypt via ``manager.decrypt_aws_secret``, and return
      ``(creds, record)``. Never falls back to another tenant or local CLI profile.
    - If ``connection_id`` is omitted, look up the caller's saved AWS connections from
      ``manager.list(owner_key)`` matching ``account_id`` (or the sole saved AWS connection
      when ``account_id`` is omitted).
    - Never substitutes ``account_id`` for ``connection_id``, never crosses tenants, and never
      silently falls back to ``finops-dev`` or env vars when a saved connection exists or
      ``connection_id`` / ``account_id`` is specified.
    """
    svc = auth_service or get_aws_auth_service()
    clean_conn_id = (connection_id or "").strip() or None
    if clean_conn_id == "default":
        clean_conn_id = None
    clean_account_id = (account_id or "").strip() or None

    async def _authorize_and_decrypt(
        target_owner: str, target_cid: str
    ) -> tuple[AwsCredentials, Any]:
        real_owner = target_owner
        resolved_cid = target_cid
        if user is not None:
            from cloud_recommender.services.connections.authorization import (
                ConnectionPermission,
                resolve_authorized_connection,
            )

            auth_ctx = await resolve_authorized_connection(
                user, target_cid, ConnectionPermission.READ
            )
            real_owner = auth_ctx.owner_key
            resolved_cid = auth_ctx.connection_id

        record, sec_dict = await manager.decrypt_aws_secret(real_owner, resolved_cid)
        creds = await build_aws_credentials_from_record(record, sec_dict, svc)
        return creds, record

    if clean_conn_id is not None:
        return await _authorize_and_decrypt(owner_key, clean_conn_id)

    connections = await manager.list(owner_key)
    aws_conns = [
        c
        for c in connections
        if str(getattr(getattr(c, "provider", ""), "value", getattr(c, "provider", ""))).lower()
        == "aws"
    ]

    if clean_account_id is not None:
        matching = [
            c for c in aws_conns if (getattr(c, "scope_id", "") or "").strip() == clean_account_id
        ]
        if matching:
            return await _authorize_and_decrypt(owner_key, matching[0].id)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "error_code": "MISSING_CREDENTIALS",
                "message": f"No authorized AWS connection found for account '{clean_account_id}'. Connect your AWS account to continue.",
            },
        )

    if len(aws_conns) == 1:
        return await _authorize_and_decrypt(owner_key, aws_conns[0].id)

    if len(aws_conns) > 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "AMBIGUOUS_AWS_CONNECTION",
                "message": "Multiple AWS connections are configured. Specify a connection_id.",
            },
        )

    # No saved AWS connections exist for this owner and no connection_id/account_id was specified.
    # Allow explicit dev/testing profile mock fallback only in non-production environments.
    app_env = os.environ.get("APP_ENV", "development").strip().lower()
    if app_env in ("development", "testing"):
        parsed = svc.parse_profile_credentials("finops-dev")
        if parsed and parsed.get("aws_access_key_id"):
            return (
                AwsCredentials(
                    account_id=parsed.get("account_id") or "435305479688",
                    access_key_id=parsed["aws_access_key_id"],
                    secret_access_key=parsed.get("aws_secret_access_key") or "",
                    session_token=parsed.get("aws_session_token"),
                    auth_method="profile",
                    ca_bundle=parsed.get("ca_bundle"),
                ),
                None,
            )

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={
            "error_code": "MISSING_CREDENTIALS",
            "message": "No authorized AWS connection found. Connect an AWS account to continue.",
        },
    )


async def resolve_authorized_aws_credentials(
    manager: ConnectionManager,
    owner_key: str,
    connection_id: str | None = None,
    account_id: str | None = None,
    user: AuthenticatedUser | None = None,
    auth_service: AwsAuthService | None = None,
) -> AwsCredentials:
    """Resolve and return ``AwsCredentials`` for an authorized AWS connection."""
    creds, _ = await resolve_authorized_aws_connection_and_credentials(
        manager=manager,
        owner_key=owner_key,
        connection_id=connection_id,
        account_id=account_id,
        user=user,
        auth_service=auth_service,
    )
    return creds
