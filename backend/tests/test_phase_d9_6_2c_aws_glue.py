"""Phase D9.6.2C — AWS Glue Workload Intelligence, Role Governance & Optimization Tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from cloud_recommender.core.config import get_settings
from cloud_recommender.db.models import AwsGlueJobModel, AwsGlueWorkflowModel
from cloud_recommender.db.session import RlsSession, set_tenant_context
from cloud_recommender.schemas.aws_glue import (
    AwsGlueJobItem,
    AwsGlueWorkflowItem,
    AwsGlueWorkflowNode,
)
from cloud_recommender.services.aws.glue_service import (
    AwsGlueIntelligenceService,
    sanitize_glue_arguments,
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


def test_sensitive_argument_redaction_never_exposes_secret_values() -> None:
    raw = {
        "--job-language": "python",
        "--enable-glue-datacatalog": "true",
        "--sfPassword": "SUPER_SECRET_PASSWORD_123",
        "--sfUser": "svc_snowflake",
        "--sfAccount": "xy12345.us-east-1",
        "--url": "jdbc:snowflake://xy12345.snowflakecomputing.com",
        "--customUnknown": "ignored",
    }
    safe, flagged = sanitize_glue_arguments(raw)
    assert safe == {"--enable-glue-datacatalog": "true", "--job-language": "python"}
    assert set(flagged) == {"--sfPassword", "--sfUser", "--sfAccount"}
    serialized = str(safe) + str(flagged)
    assert "SUPER_SECRET_PASSWORD_123" not in serialized
    assert "svc_snowflake" not in serialized


def test_allowlist_permits_read_only_glue_and_blocks_executions() -> None:
    validate_outbound_aws_request(
        method="POST",
        url="https://glue.us-east-1.amazonaws.com/",
        service="glue",
        region="us-east-1",
        headers={"X-Amz-Target": "AWSGlue.GetJobs"},
        body="{}",
    )
    validate_outbound_aws_request(
        method="POST",
        url="https://iam.amazonaws.com/",
        service="iam",
        region="us-east-1",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        body="Action=GetRole&RoleName=glue-visual-ETL&Version=2010-05-08",
    )
    with pytest.raises(PermissionError):
        validate_outbound_aws_request(
            method="POST",
            url="https://glue.us-east-1.amazonaws.com/",
            service="glue",
            region="us-east-1",
            headers={"X-Amz-Target": "AWSGlue.StartJobRun"},
            body="{}",
        )
    with pytest.raises(PermissionError):
        validate_outbound_aws_request(
            method="POST",
            url="https://iam.amazonaws.com/",
            service="iam",
            region="us-east-1",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            body="Action=CreateRole&RoleName=glue-visual-ETL&Version=2010-05-08",
        )


def test_role_governance_workflow_broken_deps_and_python_shell_capabilities() -> None:
    svc = AwsGlueIntelligenceService(get_settings())
    jobs = [
        AwsGlueJobItem(
            job_name="glue-prac-exe-snowflake-procd-python",
            region="us-east-1",
            command_name="pythonshell",
            job_category="python_shell",
            glue_version="3.0",
            max_capacity=0.0625,
            role_name="glue-visual-ETL",
            role_status="ROLE_NOT_FOUND",
            sensitive_argument_keys=["--sfPassword", "--sfUser"],
            run_history_status="EMPTY_RETAINED_HISTORY",
            spark_ui_applicable=False,
        ),
        AwsGlueJobItem(
            job_name="glue-prac-write-to-snowflake",
            region="us-east-1",
            command_name="glueetl",
            job_category="spark_etl",
            glue_version="3.0",
            worker_type="G.1X",
            number_of_workers=2,
            role_name="glue-visual-ETL",
            role_status="ROLE_ACCESS_RESTRICTED",
            run_history_status="EMPTY_RETAINED_HISTORY",
            spark_ui_applicable=True,
        ),
    ]
    workflows = [
        AwsGlueWorkflowItem(
            workflow_name="tpch",
            region="eu-north-1",
            nodes=[
                AwsGlueWorkflowNode(
                    node_type="JOB",
                    name="first_run",
                    region="eu-north-1",
                    reference_status="MISSING_JOB_REFERENCE",
                )
            ],
            broken_dependencies=[
                {
                    "workflow": "tpch",
                    "node_type": "JOB",
                    "missing_job": "first_run",
                    "region": "eu-north-1",
                }
            ],
        )
    ]

    findings = svc._build_governance_findings(jobs=jobs, workflows=workflows)
    f_ids = {f.finding_id for f in findings}
    assert "glue-role-missing-us-east-1-glue-prac-exe-snowflake-procd-python" in f_ids
    assert "glue-role-restricted-us-east-1-glue-prac-write-to-snowflake" in f_ids
    assert "glue-creds-args-us-east-1-glue-prac-exe-snowflake-procd-python" in f_ids
    assert "glue-wf-broken-eu-north-1-tpch-first_run" in f_ids

    recs = svc._build_optimization_recommendations(jobs=jobs)
    pyshell_recs = [r for r in recs if r.job_category == "python_shell"]
    assert pyshell_recs
    assert all(
        "Spark UI" not in r.title and "Spark UI" not in r.advisory_guidance for r in pyshell_recs
    )
    assert all(r.estimated_savings_usd is None for r in recs)

    cost = svc._build_cost_summary("435305479688")
    assert cost.billed_attribution_available is False
    assert cost.actual_billed_spend_usd is None


@pytest.mark.asyncio
async def test_glue_persistence_dedup_regional_and_tenant_isolation(
    db_session: AsyncSession,
) -> None:
    svc = AwsGlueIntelligenceService(get_settings())
    conn_a = str(uuid.uuid4())
    owner_a = f"tenant-a:user-{uuid.uuid4().hex[:6]}"
    owner_b = f"tenant-b:user-{uuid.uuid4().hex[:6]}"
    now = datetime(2026, 12, 4, 0, 0, tzinfo=UTC)

    job = AwsGlueJobItem(
        job_name="glue-prac-etl-job-dev-1",
        region="us-east-1",
        command_name="glueetl",
        job_category="spark_etl",
        glue_version="4.0",
        worker_type="G.1X",
        number_of_workers=2,
        role_name="glue-visual-ETL",
        role_status="ROLE_NOT_FOUND",
        safe_arguments={"--job-language": "python"},
        sensitive_argument_keys=[],
    )
    wf = AwsGlueWorkflowItem(
        workflow_name="tpch",
        region="eu-north-1",
        nodes=[
            AwsGlueWorkflowNode(
                node_type="JOB",
                name="first_run",
                region="eu-north-1",
                reference_status="MISSING_JOB_REFERENCE",
            )
        ],
        broken_dependencies=[
            {
                "workflow": "tpch",
                "node_type": "JOB",
                "missing_job": "first_run",
                "region": "eu-north-1",
            }
        ],
    )

    try:
        for _ in range(2):
            await svc._persist(
                db_session,
                owner_key=owner_a,
                tenant_id="tenant-a",
                connection_id=conn_a,
                account_id="435305479688",
                jobs=[job],
                workflows=[wf],
                synced_at=now,
            )

        job_cnt = await db_session.scalar(
            select(func.count())
            .select_from(AwsGlueJobModel)
            .where(AwsGlueJobModel.connection_id == conn_a)
        )
        wf_cnt = await db_session.scalar(
            select(func.count())
            .select_from(AwsGlueWorkflowModel)
            .where(AwsGlueWorkflowModel.connection_id == conn_a)
        )
        assert job_cnt == 1
        assert wf_cnt == 1

        # Regional isolation: eu-north-1 only returns tpch workflow, not us-east-1 job
        eu_only = await svc._load_persisted(
            db_session,
            owner_key=owner_a,
            connection_id=conn_a,
            account_id="435305479688",
            regions=["eu-north-1"],
        )
        assert eu_only is not None
        assert len(eu_only.jobs) == 0
        assert len(eu_only.workflows) == 1

        # Tenant isolation
        tenant_b = await svc._load_persisted(
            db_session,
            owner_key=owner_b,
            connection_id=conn_a,
            account_id="435305479688",
            regions=["us-east-1", "eu-north-1"],
        )
        assert tenant_b is None
    finally:
        await db_session.execute(
            delete(AwsGlueWorkflowModel).where(AwsGlueWorkflowModel.connection_id == conn_a)
        )
        await db_session.execute(
            delete(AwsGlueJobModel).where(AwsGlueJobModel.connection_id == conn_a)
        )
        await db_session.commit()
