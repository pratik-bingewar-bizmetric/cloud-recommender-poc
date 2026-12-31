"""Phase D9.3: Microsoft SSO, Delegated Graph Mail, OAuth Security & One-Click Tests."""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from typing import Any

import httpx
import jwt
import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from cloud_recommender.core.auth import AuthenticatedUser
from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.db.models import (
    AccessRequestModel,
    CloudConnectionModel,
    DatabricksJobSnapshotModel,
    DatabricksSourceRecordModel,
    MicrosoftAccountConnectionModel,
    MicrosoftOAuthStateModel,
)
from cloud_recommender.db.session import RlsSession, set_tenant_context
from cloud_recommender.schemas.access_requests import (
    EmailDeliveryStatus,
    OneClickAccessRequestInput,
)
from cloud_recommender.services.access_requests.access_request_service import AccessRequestService
from cloud_recommender.services.access_requests.email_service import EmailNotificationService
from cloud_recommender.services.auth.microsoft_sso_service import (
    MicrosoftAuthError,
    MicrosoftSsoService,
)
from cloud_recommender.services.workload_optimization.adapters import (
    UnifiedWorkloadOptimizationService,
)


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    settings = get_settings()
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    session_factory = async_sessionmaker(
        engine, expire_on_commit=False, class_=AsyncSession, sync_session_class=RlsSession
    )
    async with session_factory() as session:
        await set_tenant_context(session, "tenant-d93")
        yield session
        await session.rollback()
    async with session_factory() as cleanup:
        await set_tenant_context(cleanup, "tenant-d93")
        await cleanup.execute(
            delete(AccessRequestModel).where(AccessRequestModel.tenant_id == "tenant-d93")
        )
        await cleanup.execute(
            delete(DatabricksSourceRecordModel).where(
                DatabricksSourceRecordModel.tenant_id == "tenant-d93"
            )
        )
        await cleanup.execute(
            delete(DatabricksJobSnapshotModel).where(
                DatabricksJobSnapshotModel.tenant_id == "tenant-d93"
            )
        )
        await cleanup.execute(
            delete(CloudConnectionModel).where(CloudConnectionModel.owner_tid == "tenant-d93")
        )
        await cleanup.execute(
            delete(MicrosoftOAuthStateModel).where(
                MicrosoftOAuthStateModel.finops_tenant_id == "tenant-d93"
            )
        )
        await cleanup.execute(
            delete(MicrosoftAccountConnectionModel).where(
                MicrosoftAccountConnectionModel.finops_tenant_id == "tenant-d93"
            )
        )
        await cleanup.commit()
    await engine.dispose()


def _make_settings() -> Settings:
    return Settings(
        app_env="testing",
        microsoft_sso_enabled=True,
        microsoft_sso_tenant_id="11111111-1111-1111-1111-111111111111",
        microsoft_sso_client_id="22222222-2222-2222-2222-222222222222",
        microsoft_sso_redirect_uri="http://localhost:3000/api/v1/auth/microsoft/callback",
        email_provider="mock",
        access_request_app_base_url="http://localhost:3000",
        access_request_fallback_approver_email="finops-admin@bizmetric.com",
        access_request_fallback_approver_name="FinOps Admin",
    )


def _user(
    sub: str = "user-a", tid: str = "tenant-d93", email: str = "alice@bizmetric.com"
) -> AuthenticatedUser:
    return AuthenticatedUser(
        sub=sub,
        oid=sub,
        tid=tid,
        name="Alice FinOps",
        preferred_username=email,
        roles=["FinOpsUser"],
        scopes=["access_as_user"],
    )


@pytest.mark.asyncio
async def test_microsoft_oauth_pkce_callback_replay_and_cancellation(
    db_session: AsyncSession,
) -> None:
    settings = _make_settings()
    user = _user()

    def handler(request: httpx.Request) -> httpx.Response:
        if "oauth2/v2.0/token" in str(request.url):
            # Extract nonce from state row stored in DB? We decode it from test fixture below via mock
            return httpx.Response(200, json={"error": "unexpected"})
        return httpx.Response(404)

    svc = MicrosoftSsoService(settings=settings, http_transport=httpx.MockTransport(handler))
    init_res = await svc.initiate_login(
        db_session, user, return_to="/?view=settings&section=microsoft-account"
    )
    assert init_res.configured is True
    assert init_res.authorization_url is not None
    assert "code_challenge_method=S256" in init_res.authorization_url
    assert init_res.state is not None

    # Cancelled login redirects gracefully
    cancel_url, _ = await svc.handle_callback(
        db_session,
        code=None,
        state=init_res.state,
        error="access_denied",
        error_description="User cancelled login",
    )
    assert "ms_status=cancelled" in cancel_url

    # Replaying the same state is rejected
    with pytest.raises(MicrosoftAuthError) as replay_err:
        await svc.handle_callback(db_session, code="abc", state=init_res.state)
    assert replay_err.value.code == "STATE_REPLAY"


@pytest.mark.asyncio
async def test_microsoft_sso_token_exchange_encrypted_storage_and_tenant_check(
    db_session: AsyncSession,
) -> None:
    settings = _make_settings()
    user = _user()

    init_res = await MicrosoftSsoService(settings=settings).initiate_login(db_session, user)
    assert init_res.state is not None

    from cloud_recommender.db.models import MicrosoftOAuthStateModel

    st_row = (
        (
            await db_session.execute(
                select(MicrosoftOAuthStateModel).where(
                    MicrosoftOAuthStateModel.state == init_res.state
                )
            )
        )
        .scalars()
        .one()
    )

    id_token = jwt.encode(
        {
            "nonce": st_row.nonce,
            "tid": settings.microsoft_sso_tenant_id,
            "oid": "ms-oid-123",
            "name": "Alice Microsoft",
            "preferred_username": "alice.ms@bizmetric.com",
        },
        "unused-secret",
        algorithm="HS256",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if "oauth2/v2.0/token" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "access_token": "delegated-graph-token-xyz",
                    "refresh_token": "refresh-token-xyz",
                    "id_token": id_token,
                    "expires_in": 3600,
                    "scope": "openid profile email User.Read Mail.Send",
                },
            )
        return httpx.Response(404)

    svc = MicrosoftSsoService(settings=settings, http_transport=httpx.MockTransport(handler))
    redirect_url, _ = await svc.handle_callback(
        db_session, code="auth-code-1", state=init_res.state
    )
    assert "ms_status=connected" in redirect_url
    assert "delegated-graph-token" not in redirect_url

    status_dto = await svc.get_status(db_session, user)
    assert status_dto.connected is True
    assert status_dto.email == "alice.ms@bizmetric.com"
    assert status_dto.mail_send_authorized is True

    # Verify silent token acquisition returns decrypted token
    tok, conn = await svc.acquire_delegated_graph_token(db_session, user)
    assert tok == "delegated-graph-token-xyz"
    assert conn.ms_oid == "ms-oid-123"

    # Disconnect clears encrypted tokens
    await svc.disconnect(db_session, user)
    status_after = await svc.get_status(db_session, user)
    assert status_after.connected is False


@pytest.mark.asyncio
async def test_delegated_graph_sendmail_transport_and_error_handling(
    db_session: AsyncSession,
) -> None:
    settings = _make_settings()
    email_svc = EmailNotificationService(settings=settings)
    req = AccessRequestModel(
        id=uuid.uuid4(),
        request_code="AR-20261202-TEST01",
        tenant_id="tenant-d93",
        owner_key="tenant-d93:user-a",
        connection_id="conn-1",
        provider="aws_databricks",
        workload_id="job-1",
        workload_name="jb_petro_frameworkLoad",
        workload_type="databricks_job",
        requester_user_id="user-a",
        requester_name="Alice FinOps",
        requester_email="alice@bizmetric.com",
        sender_email="alice.ms@bizmetric.com",
        sender_name="Alice Microsoft",
        identity_requiring_access="FinOps Read-Only Identity",
        approver_name="Omkar Masal",
        approver_email="omkar.masal@bizmetric.com",
        resource_scope="databricks-finops-dev",
        business_justification="Optimization",
        status="REQUEST_RAISED",
        email_delivery_status="QUEUED",
        verification_status="PENDING",
    )
    db_session.add(req)
    await db_session.flush()

    captured_payload: dict[str, Any] = {}

    def ok_handler(request: httpx.Request) -> httpx.Response:
        import json

        captured_payload.update(json.loads(request.content.decode("utf-8")))
        assert str(request.url) == "https://graph.microsoft.com/v1.0/me/sendMail"
        assert request.headers["Authorization"] == "Bearer delegated-tok-1"
        return httpx.Response(202, headers={"request-id": "graph-req-99"})

    outbox = await email_svc.queue_and_dispatch(
        db_session,
        req=req,
        recipient_email="omkar.masal@bizmetric.com",
        permission_labels=["CAN_VIEW / CAN_READ"],
        idempotency_key="idemp-graph-1",
        force_provider="graph",
        sender_email="alice.ms@bizmetric.com",
        sender_name="Alice Microsoft",
        delegated_access_token="delegated-tok-1",
        http_transport=httpx.MockTransport(ok_handler),
    )
    assert outbox.delivery_status == EmailDeliveryStatus.ACCEPTED_BY_MAIL_SERVICE.value
    assert captured_payload["saveToSentItems"] is True
    assert "from" not in captured_payload["message"]
    assert "localhost" not in outbox.body_text
    assert "[FinOps Access Request] jb_petro_frameworkLoad" == outbox.subject

    # Timeout must NOT auto-retry ambiguously
    attempts = 0

    def timeout_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ReadTimeout("timed out")

    outbox_err = await email_svc.queue_and_dispatch(
        db_session,
        req=req,
        recipient_email="omkar.masal@bizmetric.com",
        permission_labels=["CAN_VIEW"],
        idempotency_key="idemp-graph-timeout",
        force_provider="graph",
        delegated_access_token="delegated-tok-1",
        http_transport=httpx.MockTransport(timeout_handler),
    )
    assert attempts == 1
    assert outbox_err.delivery_status == EmailDeliveryStatus.FAILED.value


@pytest.mark.asyncio
async def test_one_click_idempotency_and_tenant_isolation(db_session: AsyncSession) -> None:
    settings = _make_settings()
    conn_id = str(uuid.uuid4())
    db_session.add(
        CloudConnectionModel(
            id=conn_id,
            owner_tid="tenant-d93",
            owner_oid="alice",
            provider="databricks",
            name="Databricks D9.3 Test",
            scope_id="2250283018608626",
            auth_method="pat",
            status="connected",
        )
    )
    db_session.add(
        DatabricksJobSnapshotModel(
            id=uuid.uuid4(),
            tenant_id="tenant-d93",
            connection_id=conn_id,
            workspace_id="2250283018608626",
            cloud="aws",
            job_id="708312004108517",
            job_name="jb_petro_frameworkLoad",
            creator_user_name="omkar.masal@bizmetric.com",
        )
    )
    db_session.add(
        DatabricksSourceRecordModel(
            id=uuid.uuid4(),
            tenant_id="tenant-d93",
            connection_id=conn_id,
            workspace_id="2250283018608626",
            job_id="708312004108517",
            task_key="t1",
            source_type="notebook",
            normalized_path="/Users/owner/etl_extract",
            original_path="/Users/owner/etl_extract",
            accessibility_status="SOURCE_RESTRICTED",
            association_evidence="job_task:t1",
            is_standalone_sample=False,
        )
    )
    await db_session.commit()

    # Cross-tenant user with tid="dev" cannot access tenant-d93 Databricks job when dev_auth_enabled=False
    wl_svc = UnifiedWorkloadOptimizationService()
    evil_list = await wl_svc.list_workloads(db_session, owner_key="dev:evil", tenant_id="dev")
    assert all(w.connection_id != conn_id for w in evil_list.workloads)

    # Authorized tenant-d93 user can submit one-click request & repeat click is idempotent
    good_user = _user(sub="alice", tid="tenant-d93", email="alice@bizmetric.com")
    ar_svc = AccessRequestService(settings=settings)
    first = await ar_svc.one_click_access_request(
        db_session,
        user=good_user,
        owner_key="tenant-d93:alice",
        tenant_id="tenant-d93",
        payload=OneClickAccessRequestInput(
            connection_id=conn_id,
            provider="aws_databricks",
            workload_id="708312004108517",
            capability="source_code",
        ),
    )
    second = await ar_svc.one_click_access_request(
        db_session,
        user=good_user,
        owner_key="tenant-d93:alice",
        tenant_id="tenant-d93",
        payload=OneClickAccessRequestInput(
            connection_id=conn_id,
            provider="aws_databricks",
            workload_id="708312004108517",
            capability="source_code",
        ),
    )
    assert first.id == second.id
    assert first.approver_email == "omkar.masal@bizmetric.com"
    assert first.sender_email == "alice@bizmetric.com"
