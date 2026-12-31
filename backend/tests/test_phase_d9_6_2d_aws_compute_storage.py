"""Phase D9.6.2D — AWS Compute, Storage, Lambda & Unified Governance Tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from cloud_recommender.core.config import get_settings
from cloud_recommender.db.models import (
    AwsHistoricalResourceSignalModel,
    AwsLambdaFunctionModel,
    AwsS3BucketModel,
)
from cloud_recommender.db.session import RlsSession, set_tenant_context
from cloud_recommender.schemas.aws_compute_storage import (
    AwsEc2EbsSummary,
    AwsHistoricalLambdaLogGroup,
    AwsHistoricalResourceSignal,
    AwsS3BucketItem,
)
from cloud_recommender.services.aws.compute_storage_service import (
    AwsComputeStorageLambdaService,
    evaluate_runtime_lifecycle,
    sanitize_lambda_metadata,
)
from cloud_recommender.services.aws.operation_validator import validate_outbound_aws_request


@pytest.fixture
async def db_session() -> AsyncSession:  # type: ignore[misc]
    settings = get_settings()
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    session_factory = async_sessionmaker(
        engine, expire_on_commit=False, sync_session_class=RlsSession
    )
    async with session_factory() as session:
        await set_tenant_context(session, "tenant-a")
        yield session
    await engine.dispose()


def test_lambda_metadata_allowlisting_and_runtime_deprecation() -> None:
    st, note = evaluate_runtime_lifecycle("python3.8")
    assert st == "DEPRECATED"
    assert "2024-10-14" in note
    assert "python3.12" in note

    raw_fn = {
        "FunctionName": "databricks-workspace-stack-67091-CopyZipsFunction-zZLdwCbdRCOQ",
        "FunctionArn": "arn:aws:lambda:us-east-1:435305479688:function:databricks-workspace-stack-67091-CopyZipsFunction-zZLdwCbdRCOQ",
        "Runtime": "python3.8",
        "MemorySize": 128,
        "Timeout": 240,
        "Architectures": ["x86_64"],
        "Role": "arn:aws:iam::435305479688:role/stack-role",
        "Environment": {"Variables": {"DB_PASSWORD": "SHOULD_NEVER_APPEAR"}},
        "Code": {"Location": "https://secret-presigned-url"},
    }
    item = sanitize_lambda_metadata(raw_fn, "us-east-1")
    assert item.runtime_lifecycle_status == "DEPRECATED"
    assert item.cfn_stack_name == "databricks-workspace-stack-67091"
    dumped = item.model_dump_json()
    assert "SHOULD_NEVER_APPEAR" not in dumped
    assert "secret-presigned-url" not in dumped


def test_read_only_enforcement_for_s3_ec2_and_lambda() -> None:
    validate_outbound_aws_request(
        method="GET",
        url="https://s3.amazonaws.com/bizmetric-edw?versioning",
        service="s3",
        region="us-east-1",
    )
    validate_outbound_aws_request(
        method="GET",
        url="https://lambda.us-east-1.amazonaws.com/2015-03-31/functions",
        service="lambda",
        region="us-east-1",
    )
    with pytest.raises(PermissionError):
        validate_outbound_aws_request(
            method="POST",
            url="https://ec2.us-east-1.amazonaws.com/",
            service="ec2",
            region="us-east-1",
            body="Action=RunInstances&Version=2016-11-15",
        )


def test_unified_governance_findings_for_deprecated_runtime_and_logs() -> None:
    svc = AwsComputeStorageLambdaService(get_settings())
    fn = sanitize_lambda_metadata(
        {
            "FunctionName": "databricks-s3-ingest-24ae9-databricksApiFunction-XYl6Jk2AKjOJ",
            "Runtime": "python3.8",
            "MemorySize": 128,
            "Timeout": 900,
        },
        "us-east-1",
    )
    ec2_ebs = AwsEc2EbsSummary(
        scanned_regions=["us-east-1", "eu-north-1"],
        cwagent_descriptors_by_region={"us-east-1": 0, "eu-north-1": 0},
    )
    lgs = [
        AwsHistoricalLambdaLogGroup(
            log_group_name="/aws/lambda/old-fn",
            region="us-east-1",
            retention_days=None,
            has_current_function=False,
            classification="HISTORICAL_OR_POSSIBLE_ORPHAN",
        )
    ]
    findings = svc._build_unified_findings(
        ec2_ebs=ec2_ebs,
        lambda_fns=[fn],
        lambda_lgs=lgs,
        now=datetime(2026, 12, 4, 0, 0, tzinfo=UTC),
    )
    ids = {f.finding_id for f in findings}
    assert "gov-lambda-deprecated-python38" in ids
    assert "gov-logs-lambda-indefinite-retention" in ids
    assert "gov-cwagent-unavailable" in ids
    assert all(f.advisory_only for f in findings)


@pytest.mark.asyncio
async def test_compute_storage_persistence_dedup_and_isolation(
    db_session: AsyncSession,
) -> None:
    svc = AwsComputeStorageLambdaService(get_settings())
    conn_a = str(uuid.uuid4())
    owner_a = f"tenant-a:user-{uuid.uuid4().hex[:6]}"
    owner_b = f"tenant-b:user-{uuid.uuid4().hex[:6]}"
    now = datetime(2026, 12, 4, 0, 0, tzinfo=UTC)

    fn = sanitize_lambda_metadata(
        {
            "FunctionName": "databricks-s3-ingest-24ae9-databricksApiFunction-XYl6Jk2AKjOJ",
            "Runtime": "python3.8",
            "MemorySize": 128,
            "Timeout": 900,
        },
        "us-east-1",
    )
    bucket = AwsS3BucketItem(bucket_name="bizmetric-edw", region="us-east-1")
    sig = AwsHistoricalResourceSignal(
        service="ec2",
        region="us-east-1",
        resource_id="i-0abc123456",
        lifecycle_classification="HISTORICAL_METRIC_ONLY",
        descriptor_count=5,
        note="Historical metric-only signal.",
    )

    try:
        for _ in range(2):
            await svc._persist(
                db_session,
                owner_key=owner_a,
                tenant_id="tenant-a",
                connection_id=conn_a,
                account_id="435305479688",
                lambda_fns=[fn],
                s3_buckets=[bucket],
                hist_signals=[sig],
                lambda_lgs=[],
                synced_at=now,
            )

        assert (
            await db_session.scalar(
                select(func.count())
                .select_from(AwsLambdaFunctionModel)
                .where(AwsLambdaFunctionModel.connection_id == conn_a)
            )
            == 1
        )
        assert (
            await db_session.scalar(
                select(func.count())
                .select_from(AwsS3BucketModel)
                .where(AwsS3BucketModel.connection_id == conn_a)
            )
            == 1
        )
        assert (
            await db_session.scalar(
                select(func.count())
                .select_from(AwsHistoricalResourceSignalModel)
                .where(AwsHistoricalResourceSignalModel.connection_id == conn_a)
            )
            == 1
        )

        cached_a = await svc._load_persisted(
            db_session,
            owner_key=owner_a,
            connection_id=conn_a,
            account_id="435305479688",
            regions=["us-east-1", "eu-north-1"],
        )
        assert cached_a is not None
        assert cached_a.data_source == "persisted_cache"
        assert len(cached_a.lambda_functions) == 1
        assert len(cached_a.s3_buckets) == 1
        assert len(cached_a.ec2_ebs.historical_metric_only_resources) == 1

        cached_b = await svc._load_persisted(
            db_session,
            owner_key=owner_b,
            connection_id=conn_a,
            account_id="435305479688",
            regions=["us-east-1", "eu-north-1"],
        )
        assert cached_b is None
    finally:
        await db_session.execute(
            delete(AwsHistoricalResourceSignalModel).where(
                AwsHistoricalResourceSignalModel.connection_id == conn_a
            )
        )
        await db_session.execute(
            delete(AwsS3BucketModel).where(AwsS3BucketModel.connection_id == conn_a)
        )
        await db_session.execute(
            delete(AwsLambdaFunctionModel).where(AwsLambdaFunctionModel.connection_id == conn_a)
        )
        await db_session.commit()
