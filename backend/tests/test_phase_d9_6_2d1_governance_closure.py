"""Phase D9.6.2D.1 + D9.6.2E — Security Hardening, MemoryDB Endpoint & Governance Closure Tests."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from cloud_recommender.core.config import get_settings
from cloud_recommender.schemas.aws_compute_storage import (
    AwsCloudFormationStackItem,
    AwsEc2EbsSummary,
    AwsLambdaFunctionItem,
    AwsS3BucketItem,
)
from cloud_recommender.services.aws.compute_storage_service import AwsComputeStorageLambdaService
from cloud_recommender.services.aws.operation_validator import (
    APPROVED_AWS_READ_ONLY_ACTIONS,
    validate_outbound_aws_request,
)


def test_no_wildcard_actions_in_allowlist_and_memorydb_endpoint_valid() -> None:
    assert all("*" not in action for action in APPROVED_AWS_READ_ONLY_ACTIONS)
    validate_outbound_aws_request(
        method="POST",
        url="https://memory-db.us-east-1.amazonaws.com/",
        service="memorydb",
        region="us-east-1",
        headers={"X-Amz-Target": "AmazonMemoryDB.DescribeClusters"},
        body="{}",
    )
    validate_outbound_aws_request(
        method="POST",
        url="https://cloudformation.us-east-1.amazonaws.com/",
        service="cloudformation",
        region="us-east-1",
        body="Action=DescribeStacks&Version=2010-05-15",
    )
    validate_outbound_aws_request(
        method="GET",
        url="https://s3.us-east-1.amazonaws.com/data-demo?ownershipControls",
        service="s3",
        region="us-east-1",
    )


@pytest.mark.parametrize(
    "method,url,service,headers,body",
    [
        (
            "POST",
            "https://glue.us-east-1.amazonaws.com/",
            "glue",
            {"X-Amz-Target": "AWSGlue.StartJobRun"},
            "{}",
        ),
        (
            "POST",
            "https://glue.us-east-1.amazonaws.com/",
            "glue",
            {"X-Amz-Target": "AWSGlue.UpdateJob"},
            "{}",
        ),
        (
            "POST",
            "https://lambda.us-east-1.amazonaws.com/2015-03-31/functions/fn/invocations",
            "lambda",
            {},
            "{}",
        ),
        (
            "PUT",
            "https://lambda.us-east-1.amazonaws.com/2015-03-31/functions/fn/configuration",
            "lambda",
            {},
            "{}",
        ),
        ("POST", "https://iam.amazonaws.com/", "iam", {}, "Action=CreateRole&Version=2010-05-08"),
        (
            "POST",
            "https://logs.us-east-1.amazonaws.com/",
            "logs",
            {"X-Amz-Target": "Logs_20140328.DeleteLogGroup"},
            "{}",
        ),
        (
            "POST",
            "https://logs.us-east-1.amazonaws.com/",
            "logs",
            {"X-Amz-Target": "Logs_20140328.PutRetentionPolicy"},
            "{}",
        ),
        (
            "POST",
            "https://ec2.us-east-1.amazonaws.com/",
            "ec2",
            {},
            "Action=RunInstances&Version=2016-11-15",
        ),
        (
            "POST",
            "https://ec2.us-east-1.amazonaws.com/",
            "ec2",
            {},
            "Action=CreateFlowLogs&Version=2016-11-15",
        ),
        (
            "POST",
            "https://cloudformation.us-east-1.amazonaws.com/",
            "cloudformation",
            {},
            "Action=UpdateStack&Version=2010-05-15",
        ),
        (
            "POST",
            "https://cloudformation.us-east-1.amazonaws.com/",
            "cloudformation",
            {},
            "Action=DeleteStack&Version=2010-05-15",
        ),
        ("PUT", "https://s3.us-east-1.amazonaws.com/data-demo?policy", "s3", {}, "{}"),
        ("DELETE", "https://s3.us-east-1.amazonaws.com/data-demo", "s3", {}, ""),
        (
            "POST",
            "https://redshift-serverless.us-east-1.amazonaws.com/",
            "redshift-serverless",
            {"X-Amz-Target": "RedshiftServerless.UpdateWorkgroup"},
            "{}",
        ),
    ],
)
def test_prohibited_mutations_rejected(
    method: str,
    url: str,
    service: str,
    headers: dict[str, str],
    body: str,
) -> None:
    with pytest.raises(PermissionError):
        validate_outbound_aws_request(
            method=method,
            url=url,
            service=service,
            region="us-east-1",
            headers=headers,
            body=body,
        )


def test_closure_governance_findings_for_lambda_roles_s3_pab_and_cfn_delete_failed() -> None:
    svc = AwsComputeStorageLambdaService(get_settings())
    fn = AwsLambdaFunctionItem(
        function_name="databricks-s3-ingest-24ae9-databricksApiFunction-XYl6Jk2AKjOJ",
        region="us-east-1",
        runtime="python3.8",
        role_status="ROLE_NOT_FOUND",
        runtime_lifecycle_status="DEPRECATED",
    )
    bucket = AwsS3BucketItem(
        bucket_name="data-demo",
        region="us-east-1",
        ownership_controls="BucketOwnerEnforced",
        has_public_acl=False,
        policy_status_public=False,
        exposure_classification="PUBLIC_ACCESS_BLOCK_DISABLED_PRIVATE_ACL",
    )
    stack = AwsCloudFormationStackItem(
        stack_name="databricks-workspace-stack-0dade",
        region="us-east-1",
        stack_status="DELETE_FAILED",
        drift_status="NOT_CHECKED",
        failed_resource_logical_id="workspaceS3Bucket",
        failed_resource_physical_id="databricks-workspace-stack-0dade-bucket",
        failure_reason="The bucket you tried to delete is not empty",
    )
    findings = svc._build_unified_findings(
        ec2_ebs=AwsEc2EbsSummary(scanned_regions=["us-east-1", "eu-north-1"]),
        lambda_fns=[fn],
        lambda_lgs=[],
        s3_buckets=[bucket],
        cfn_stacks=[stack],
        now=datetime(2026, 12, 4, 0, 30, tzinfo=UTC),
    )
    ids = {f.finding_id for f in findings}
    assert "gov-lambda-missing-execution-roles" in ids
    assert "gov-s3-pab-disabled-data-demo" in ids
    assert "gov-cfn-delete-failed-databricks-workspace-stack-0dade" in ids
    assert all(f.advisory_only for f in findings)
