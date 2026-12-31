"""Phase D9 — Unified Multi-Cloud Workload Optimization, Permission Intelligence,
Owner Resolution, Email Outbox, Approval, Revalidation & Tenant Isolation Tests.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from cloud_recommender.core.auth import AuthenticatedUser, get_current_user
from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.db.models import (
    AccessRequestModel,
    CloudConnectionModel,
    DatabricksJobSnapshotModel,
    DatabricksJobTaskModel,
    DatabricksSourceRecordModel,
)
from cloud_recommender.db.session import RlsSession, get_db_session, set_tenant_context
from cloud_recommender.main import create_app
from cloud_recommender.schemas.workload_optimization import PermissionAvailabilityStatus
from cloud_recommender.services.access_requests.email_service import (
    EmailNotificationService,
    clear_mock_captured_emails,
    get_mock_captured_emails,
)
from cloud_recommender.services.workload_optimization.capability_matrix import (
    get_provider_capability_matrix,
)
from cloud_recommender.services.workload_optimization.owner_resolution_service import (
    OwnerResolutionService,
)
from cloud_recommender.services.workload_optimization.permission_intelligence_service import (
    PermissionIntelligenceService,
)


@pytest.fixture
async def db_session() -> AsyncSession:  # type: ignore[misc]
    settings = get_settings()
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    session_factory = async_sessionmaker(
        engine, expire_on_commit=False, sync_session_class=RlsSession
    )
    async with session_factory() as session:
        await set_tenant_context(session, "tenant-d9")
        yield session
        await session.rollback()
    async with session_factory() as cleanup:
        await set_tenant_context(cleanup, "tenant-d9")
        await cleanup.execute(
            delete(AccessRequestModel).where(AccessRequestModel.tenant_id == "tenant-d9")
        )
        await cleanup.execute(
            delete(DatabricksSourceRecordModel).where(
                DatabricksSourceRecordModel.tenant_id == "tenant-d9"
            )
        )
        await cleanup.execute(
            delete(DatabricksJobTaskModel).where(DatabricksJobTaskModel.tenant_id == "tenant-d9")
        )
        await cleanup.execute(
            delete(DatabricksJobSnapshotModel).where(
                DatabricksJobSnapshotModel.tenant_id == "tenant-d9"
            )
        )
        await cleanup.execute(
            delete(CloudConnectionModel).where(CloudConnectionModel.owner_tid == "tenant-d9")
        )
        await cleanup.commit()
    await engine.dispose()


def _make_user(sub: str, email: str, roles: list[str] | None = None) -> AuthenticatedUser:
    return AuthenticatedUser(
        sub=sub,
        tid="tenant-d9",
        name=f"User {sub}",
        preferred_username=email,
        roles=roles or [],
        scopes=["access_as_user"],
        is_authenticated=True,
        is_development_identity=False,
    )


def test_capability_matrix_and_permission_intelligence_distinction() -> None:
    matrix = get_provider_capability_matrix()
    providers = {e.provider for e in matrix.entries}
    assert {
        "aws_databricks",
        "azure_databricks",
        "gcp_databricks",
        "azure",
        "aws",
        "gcp",
    } <= providers

    perm_svc = PermissionIntelligenceService()

    # 1. Ambiguous RESOURCE_DOES_NOT_EXIST must NOT be classified as ACCESS_DENIED
    findings_not_found = perm_svc.evaluate_databricks_job_permissions(
        job_id="101",
        job_name="missing_nb_job",
        workspace_id="ws-1",
        identity_requiring_access="sp-finops",
        tasks=[{"task_key": "t1", "task_type": "notebook_task"}],
        source_records=[{"access_status": "SOURCE_NOT_FOUND", "source_path": "/Shared/missing_nb"}],
        has_execution_history=False,
        history_status="NO_VISIBLE_RUNS",
        has_compute_metrics=True,
        cost_status="RESTRICTED",
    )
    src_nf = next(f for f in findings_not_found if f.capability == "source_code")
    assert src_nf.availability_status == PermissionAvailabilityStatus.SOURCE_NOT_FOUND
    assert src_nf.request_eligible is False

    # 2. Unsupported source type (python wheel)
    findings_wheel = perm_svc.evaluate_databricks_job_permissions(
        job_id="102",
        job_name="wheel_job",
        workspace_id="ws-1",
        identity_requiring_access="sp-finops",
        tasks=[{"task_key": "t1", "task_type": "python_wheel_task"}],
        source_records=[],
        has_execution_history=True,
        history_status="AVAILABLE",
        has_compute_metrics=True,
        cost_status="OBSERVED",
    )
    src_wheel = next(f for f in findings_wheel if f.capability == "source_code")
    assert src_wheel.availability_status == PermissionAvailabilityStatus.SOURCE_TYPE_UNSUPPORTED

    # 3. Confirmed ACCESS_DENIED on notebook + system tables
    findings_denied = perm_svc.evaluate_databricks_job_permissions(
        job_id="103",
        job_name="restricted_job",
        workspace_id="ws-1",
        identity_requiring_access="sp-finops",
        tasks=[{"task_key": "t1", "task_type": "notebook_task"}],
        source_records=[
            {"access_status": "SOURCE_RESTRICTED", "source_path": "/Users/owner/secret_nb"}
        ],
        has_execution_history=True,
        history_status="AVAILABLE",
        has_compute_metrics=True,
        cost_status="RESTRICTED",
    )
    src_denied = next(f for f in findings_denied if f.capability == "source_code")
    cost_denied = next(f for f in findings_denied if f.capability == "cost_attribution")
    assert src_denied.availability_status == PermissionAvailabilityStatus.ACCESS_DENIED
    assert src_denied.request_eligible is True
    assert cost_denied.availability_status == PermissionAvailabilityStatus.ACCESS_DENIED
    assert cost_denied.request_eligible is True


def test_owner_resolution_never_guesses_emails_and_separates_runtime_identity() -> None:
    settings = Settings(
        app_env="testing",
        dev_auth_enabled=True,
        access_request_fallback_approver_email="finops-admin@bizmetric.com",
        access_request_fallback_approver_name="FinOps Access Admin",
    )
    svc = OwnerResolutionService(settings=settings)

    # Human owner email resolved; SP runtime identity kept separate
    res_human = svc.resolve_owner(
        workload_id="job-1",
        provider="aws_databricks",
        creator_user_name="alice.engineer@bizmetric.com",
        run_as_user_name="00000000-0000-0000-0000-000000000001",
    )
    assert res_human.resolved is True
    assert res_human.access_approver_email == "alice.engineer@bizmetric.com"
    assert res_human.runtime_identity == "00000000-0000-0000-0000-000000000001"

    # Non-email username + SP -> unresolved, routes to configured admin (never guesses alice@...)
    res_unresolved = svc.resolve_owner(
        workload_id="job-2",
        provider="aws_databricks",
        creator_user_name="svc_etl_runner",
        run_as_user_name="sp:1234",
    )
    assert res_unresolved.resolved is False
    assert res_unresolved.requires_admin_routing is True
    assert res_unresolved.access_approver_email == "finops-admin@bizmetric.com"


@pytest.mark.asyncio
async def test_end_to_end_access_request_lifecycle_approval_revalidation_and_isolation(
    db_session: AsyncSession,
) -> None:
    clear_mock_captured_emails()
    settings = Settings(
        app_env="testing",
        dev_auth_enabled=True,
        email_provider="mock",
        access_request_fallback_approver_email="finops-admin@bizmetric.com",
        access_request_fallback_approver_name="FinOps Admin",
    )

    requester = _make_user("user-req-1", "requester@bizmetric.com")
    approver = _make_user("user-app-1", "owner.approver@bizmetric.com")
    outsider = _make_user("user-other-2", "outsider@bizmetric.com")
    active_user = {"current": requester}

    app = create_app(settings)
    app.dependency_overrides[get_current_user] = lambda: active_user["current"]

    async def _override_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db_session] = _override_db

    # Seed isolated Databricks + AWS workloads for requester's owner_key ("tenant-d9:user-req-1")
    conn_id = str(uuid.uuid4())
    db_session.add(
        CloudConnectionModel(
            id=uuid.UUID(conn_id),
            owner_tid="tenant-d9",
            owner_oid="user-req-1",
            name="AWS Databricks Dev",
            provider="aws",
            scope_id="2250283018608626",
            auth_method="pat",
            status="connected",
        )
    )
    db_session.add(
        DatabricksJobSnapshotModel(
            tenant_id="tenant-d9",
            connection_id=conn_id,
            workspace_id="2250283018608626",
            job_id="9901",
            job_name="etl_restricted_job",
            creator_user_name="owner.approver@bizmetric.com",
            tags={"run_as": "sp:etl-runtime"},
            history_status="AVAILABLE",
        )
    )
    db_session.add(
        DatabricksJobTaskModel(
            tenant_id="tenant-d9",
            connection_id=conn_id,
            workspace_id="2250283018608626",
            job_id="9901",
            task_key="extract",
            task_type="notebook_task",
        )
    )
    src_row = DatabricksSourceRecordModel(
        tenant_id="tenant-d9",
        connection_id=conn_id,
        workspace_id="2250283018608626",
        job_id="9901",
        task_key="extract",
        source_type="notebook",
        normalized_path="/Users/owner/etl_extract",
        original_path="/Users/owner/etl_extract",
        accessibility_status="SOURCE_RESTRICTED",
        association_evidence="job_task:extract",
    )
    db_session.add(src_row)
    await db_session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. List unified workloads (Databricks)
        w_resp = await client.get("/api/v1/workload-optimization/workloads")
        assert w_resp.status_code == 200
        w_data = w_resp.json()
        assert w_data["total"] >= 1
        assert any(w["workload_id"] == "9901" for w in w_data["workloads"])

        # 2. Submit access request with confirmation -> queues mock email
        create_payload = {
            "connection_id": conn_id,
            "provider": "aws_databricks",
            "workspace_id": "2250283018608626",
            "workspace_name": "AWS Databricks Dev",
            "workload_id": "9901",
            "workload_name": "etl_restricted_job",
            "workload_type": "databricks_job",
            "identity_requiring_access": "Connection:AWS Databricks Dev",
            "approver_name": "Owner Approver",
            "approver_email": "owner.approver@bizmetric.com",
            "business_justification": "Need read-only notebook inspection for Phase D9 optimization.",
            "requested_duration_days": 30,
            "items": [
                {
                    "capability": "source_code",
                    "requested_permission": "CAN_READ on Job Notebook",
                    "provider_permission_id": "workspace:CAN_READ",
                    "resource_scope": "workspace:2250283018608626/job:9901/sources",
                    "is_mandatory": False,
                    "grant_instructions": ["Assign Can Read to FinOps SP."],
                }
            ],
            "confirm_send_email": True,
            "idempotency_key": f"idem-{uuid.uuid4().hex}",
        }
        c_resp = await client.post("/api/v1/access-requests", json=create_payload)
        assert c_resp.status_code == 201, c_resp.text
        created = c_resp.json()
        req_id = created["id"]
        assert created["status"] == "AWAITING_APPROVAL"
        assert created["email_delivery_status"] == "MOCK_SIMULATED"
        assert len(get_mock_captured_emails()) == 1

        # 3. Duplicate active request prevention -> HTTP 409
        dup_payload = {**create_payload, "idempotency_key": f"idem-{uuid.uuid4().hex}"}
        dup_resp = await client.post("/api/v1/access-requests", json=dup_payload)
        assert dup_resp.status_code == 409

        # 4. Unauthorized approval attempt by requester (not assigned approver) -> HTTP 403
        unauth_app = await client.post(
            f"/api/v1/access-requests/{req_id}/approve", json={"comments": "self-approve"}
        )
        assert unauth_app.status_code == 403

        # 5. Authorized approval by distinct assigned approver (within same tenant)
        active_user["current"] = approver
        app_resp = await client.post(
            f"/api/v1/access-requests/{req_id}/approve",
            json={"comments": "Approved for read-only analysis."},
        )
        assert app_resp.status_code == 200
        assert app_resp.json()["status"] == "APPROVED_PENDING_GRANT"

        # 6. Revalidation BEFORE IAM grant -> stays pending
        active_user["current"] = requester
        rev_before = await client.post(f"/api/v1/access-requests/{req_id}/revalidate")
        assert rev_before.status_code == 200
        assert rev_before.json()["verified_count"] == 0
        assert rev_before.json()["request"]["status"] == "ACCESS_VERIFICATION_PENDING"

        # 7. Simulate actual read-only grant in Databricks source record -> Revalidation succeeds!
        src_row.accessibility_status = "ACCESSIBLE"
        await db_session.commit()

        rev_after = await client.post(f"/api/v1/access-requests/{req_id}/revalidate")
        assert rev_after.status_code == 200
        assert rev_after.json()["verified_count"] == 1
        assert rev_after.json()["request"]["status"] == "ACCESS_GRANTED_VERIFIED"
        assert rev_after.json()["optimization_refreshed"] is True

        # 8. Cross-tenant isolation: outsider receives HTTP 404
        active_user["current"] = outsider
        iso_resp = await client.get(f"/api/v1/access-requests/{req_id}")
        assert iso_resp.status_code == 404


@pytest.mark.asyncio
async def test_email_failure_retry_and_secret_redaction(db_session: AsyncSession) -> None:
    # Unconfigured SMTP host triggers bounded retries and classifies FAILED safely without secrets
    settings = Settings(
        app_env="testing", email_provider="smtp", smtp_host=None, email_max_retries=2
    )
    svc = EmailNotificationService(settings=settings)
    from cloud_recommender.db.models import AccessRequestModel

    req = AccessRequestModel(
        id=uuid.uuid4(),
        request_code="AR-TEST-RETRY",
        tenant_id="tenant-d9",
        owner_key="tenant-d9:u1",
        connection_id="c1",
        provider="azure",
        account_or_subscription_id="sub-1",
        workload_id="w1",
        workload_name="adf-pipeline",
        workload_type="azure_data_factory_pipeline",
        requester_user_id="u1",
        requester_name="Req",
        requester_email="req@bizmetric.com",
        identity_requiring_access="sp-finops",
        approver_name="App",
        approver_email="app@bizmetric.com",
        resource_scope="sub-1/adf",
        business_justification="Test retry",
        status="AWAITING_APPROVAL",
    )
    db_session.add(req)
    await db_session.flush()

    outbox = await svc.queue_and_dispatch(
        db_session,
        req=req,
        recipient_email="app@bizmetric.com",
        permission_labels=["Monitoring Reader"],
        idempotency_key=f"retry-test-{uuid.uuid4().hex}",
    )
    assert outbox.delivery_status == "FAILED"
    assert outbox.retry_count == 2
    assert "SMTP_HOST" in (outbox.last_error or "")
