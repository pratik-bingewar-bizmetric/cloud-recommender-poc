"""Phase D9.4.2: Regression tests for AWS STS-only validation & ConnectionManager timeout."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from cloud_recommender.schemas.aws import (
    AwsAccountIdentity,
    AwsServiceConnectivityState,
    AwsServiceStatus,
)
from cloud_recommender.services.aws.connectivity_service import AwsConnectivityService


@pytest.mark.asyncio
async def test_aws_validation_separates_sts_auth_from_optional_discovery() -> None:
    svc = AwsConnectivityService()

    sts_ok = AwsServiceStatus(
        service="sts",
        service_name="AWS STS",
        api_endpoint="sts.eu-north-1.amazonaws.com",
        status=AwsServiceConnectivityState.SUCCESS,
        message="STS GetCallerIdentity succeeded; identity verified.",
    )
    ident = AwsAccountIdentity(
        account_id="435305479688",
        arn="arn:aws:iam::435305479688:user/test",
        user_id="AIDATEST",
        default_region="eu-north-1",
        auth_method="access_keys",
    )

    with (
        patch.object(svc, "check_sts", new=AsyncMock(return_value=(sts_ok, ident))) as mock_sts,
        patch.object(svc, "check_cost_explorer", new=AsyncMock()) as mock_ce,
        patch.object(svc, "check_ec2", new=AsyncMock()) as mock_ec2,
    ):
        res = await svc.test_connection(
            account_id="435305479688",
            default_region="eu-north-1",
            auth_method="access_keys",
            access_key_id="AKIAIOSFODNN7EXAMPLE",
            secret_access_key="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
            include_discovery=False,
        )

    assert res.success is True
    assert res.overall_status == "Connected"
    assert len(res.services) == 1
    assert res.services[0].service == "sts"
    mock_sts.assert_awaited_once()
    mock_ce.assert_not_called()
    mock_ec2.assert_not_called()


@pytest.mark.asyncio
async def test_aws_validation_rejects_mismatched_account_id() -> None:
    svc = AwsConnectivityService()

    sts_ok = AwsServiceStatus(
        service="sts",
        service_name="AWS STS",
        api_endpoint="sts.eu-north-1.amazonaws.com",
        status=AwsServiceConnectivityState.SUCCESS,
        message="STS GetCallerIdentity succeeded; identity verified.",
    )
    wrong_ident = AwsAccountIdentity(
        account_id="999999999999",
        arn="arn:aws:iam::999999999999:user/other",
        user_id="AIDAOTHER",
        default_region="eu-north-1",
        auth_method="access_keys",
    )

    with patch.object(svc, "check_sts", new=AsyncMock(return_value=(sts_ok, wrong_ident))):
        res = await svc.test_connection(
            account_id="435305479688",
            default_region="eu-north-1",
            auth_method="access_keys",
            access_key_id="AKIAIOSFODNN7EXAMPLE",
            secret_access_key="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
            include_discovery=False,
        )

    assert res.success is False
    assert res.overall_status == "Authentication Failed"
    assert res.services[0].message is not None
    assert "435305479688" in res.services[0].message
