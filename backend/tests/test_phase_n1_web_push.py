"""Phase N1 automated regression tests for cross-platform Web Push notifications."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from pydantic import SecretStr
from pywebpush import WebPushException  # type: ignore[import-untyped]
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from cloud_recommender.db.session import RlsSession, set_tenant_context
from sqlalchemy.pool import NullPool

from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.db.models import (
    NotificationDeliveryAttemptModel,
    NotificationDeviceSubscriptionModel,
    NotificationEventModel,
    NotificationPreferenceModel,
)
from cloud_recommender.schemas.notifications import (
    PushSubscribeRequest,
    PushSubscriptionKeys,
    PushTestRequest,
    UpdateNotificationPreferencesRequest,
)
from cloud_recommender.services.notifications.web_push_service import (
    PushEndpointValidationError,
    WebPushNotificationService,
    sanitize_internal_destination,
    sanitize_notification_text,
    validate_push_endpoint,
)


def _test_settings() -> Settings:
    return Settings(
        web_push_enabled=True,
        web_push_vapid_public_key="BTestPublicKey1234567890abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ",
        web_push_vapid_private_key=SecretStr("TestPrivateKey_NeverExposed_1234567890"),
        web_push_vapid_subject="mailto:finops@example.com",
        web_push_ttl_seconds=300,
        web_push_max_retries=1,
        web_push_max_devices_per_user=2,
    )


def test_vapid_public_config_ssrf_and_sanitization() -> None:
    svc = WebPushNotificationService(settings=_test_settings())
    cfg = svc.get_public_config()
    assert cfg.enabled is True
    assert cfg.configured is True
    assert cfg.public_key is not None
    assert "TestPrivateKey" not in cfg.model_dump_json()

    # SSRF & protocol checks
    for bad in (
        "http://fcm.googleapis.com/fcm/send/abc",
        "https://localhost/push",
        "https://127.0.0.1/push",
        "https://169.254.169.254/latest/meta-data",
        "https://10.0.0.5/push",
        "https://evil.attacker.example/push",
    ):
        with pytest.raises(PushEndpointValidationError):
            validate_push_endpoint(bad)

    for good in (
        "https://fcm.googleapis.com/fcm/send/abc123",
        "https://updates.push.services.mozilla.com/wpush/v2/abc123",
        "https://wns2-bl2p.notify.windows.com/w/?token=xyz",
        "https://web.push.apple.com/QAbc123",
    ):
        assert validate_push_endpoint(good) == good

    # Open-redirect protection
    assert sanitize_internal_destination("/?view=monitoring") == "/?view=monitoring"
    assert sanitize_internal_destination("https://evil.example") == "/"
    assert sanitize_internal_destination("//evil.example") == "/"
    assert sanitize_internal_destination("javascript:alert(1)") == "/"

    # Secret scrubbing on lock-screen text
    scrubbed = sanitize_notification_text("Alert for gsk_secret_token_1234567890abcdef")
    assert "gsk_secret_token" not in scrubbed


@pytest.mark.asyncio
async def test_subscription_isolation_outbox_delivery_retries_and_expiry() -> None:
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    sf = async_sessionmaker(engine, expire_on_commit=False, sync_session_class=RlsSession)
    svc = WebPushNotificationService(settings=_test_settings())

    owner_a = f"tenant-a:user-{uuid.uuid4().hex[:8]}"
    owner_b = f"tenant-b:user-{uuid.uuid4().hex[:8]}"

    try:
        async with sf() as session:
            await set_tenant_context(session, "tenant-a")
            sub_a = await svc.subscribe_device(
                session,
                tenant_id="tenant-a",
                user_id="user-a",
                owner_key=owner_a,
                request=PushSubscribeRequest(
                    endpoint=f"https://fcm.googleapis.com/fcm/send/{uuid.uuid4().hex}",
                    keys=PushSubscriptionKeys(
                        p256dh="BOr2xExampleP256dhKey12345678901234567890",
                        auth="AuthSecret123456",
                    ),
                    device_label="Chrome on Windows",
                    browser_name="Chrome",
                    os_name="Windows",
                ),
            )
            await session.commit()

            # Encryption at rest: raw auth key must not be stored plaintext in DB
            db_sub = (
                await session.execute(
                    select(NotificationDeviceSubscriptionModel).where(
                        NotificationDeviceSubscriptionModel.id == uuid.UUID(sub_a.id)
                    )
                )
            ).scalar_one()
            assert "AuthSecret123456" not in db_sub.encrypted_keys

            # Cross-tenant isolation: owner_b cannot list or delete owner_a's subscription
            assert await svc.list_subscriptions(session, owner_key=owner_b) == []
            assert (
                await svc.delete_subscription(session, owner_key=owner_b, subscription_id=sub_a.id)
                is False
            )

            # Deduplication within cooldown window
            ev1 = await svc.enqueue_event(
                session,
                tenant_id="tenant-a",
                user_id="user-a",
                owner_key=owner_a,
                cloud_provider="aws",
                category="budget_exceeded",
                severity="high",
                title="Budget Alert",
                body="Threshold exceeded",
                internal_destination="/?view=monitoring&tab=cost_waste",
                dedup_key="aws-budget-1",
                cooldown_minutes=30,
            )
            ev2 = await svc.enqueue_event(
                session,
                tenant_id="tenant-a",
                user_id="user-a",
                owner_key=owner_a,
                cloud_provider="aws",
                category="budget_exceeded",
                severity="high",
                title="Budget Alert",
                body="Threshold exceeded",
                internal_destination="/?view=monitoring&tab=cost_waste",
                dedup_key="aws-budget-1",
                cooldown_minutes=30,
            )
            assert ev1 is not None
            assert ev2 is None

            # Preferences filtering
            await svc.update_preferences(
                session,
                tenant_id="tenant-a",
                user_id="user-a",
                owner_key=owner_a,
                patch=UpdateNotificationPreferencesRequest(minimum_severity="critical"),
            )
            ev_filtered = await svc.enqueue_event(
                session,
                tenant_id="tenant-a",
                user_id="user-a",
                owner_key=owner_a,
                cloud_provider="databricks",
                category="databricks_job_failure",
                severity="warning",
                title="Minor warning",
                body="Filtered out",
                internal_destination="/",
                dedup_key="dbx-warn-1",
            )
            assert ev_filtered is None

            # 10s scheduled synthetic test & cancellation
            sched = await svc.schedule_synthetic_test(
                session,
                tenant_id="tenant-a",
                user_id="user-a",
                owner_key=owner_a,
                request=PushTestRequest(delay_seconds=10),
            )
            assert sched.status == "scheduled"
            assert sched.is_synthetic is True
            assert (
                await svc.cancel_event(session, owner_key=owner_a, event_id=sched.event_id) is True
            )

            # Mocked Web Push delivery success
            ok_resp = MagicMock()
            ok_resp.status_code = 201
            with patch(
                "cloud_recommender.services.notifications.web_push_service.webpush",
                return_value=ok_resp,
            ) as mock_wp:
                accepted, failed, total = await svc.deliver_event(session, event=ev1)
                await session.commit()
                assert mock_wp.call_count == 1
                assert accepted == 1 and failed == 0 and total == 1

            # Expired 410 Gone subscription must be deactivated automatically
            gone_resp = MagicMock()
            gone_resp.status_code = 410
            gone_exc = WebPushException("Gone", response=gone_resp)
            ev_due = await svc.enqueue_event(
                session,
                tenant_id="tenant-a",
                user_id="user-a",
                owner_key=owner_a,
                cloud_provider="synthetic",
                category="synthetic_test",
                severity="high",
                title="Synthetic Outbox",
                body="Due now",
                internal_destination="/",
                dedup_key=f"due-{uuid.uuid4().hex[:6]}",
                is_synthetic=True,
                deliver_after=datetime.now(UTC) - timedelta(seconds=1),
                cooldown_minutes=0,
            )
            assert ev_due is not None
            with patch(
                "cloud_recommender.services.notifications.web_push_service.webpush",
                side_effect=gone_exc,
            ):
                processed = await svc.process_due_outbox(session)
                await session.commit()
                assert processed >= 1

            subs_after = await svc.list_subscriptions(session, owner_key=owner_a)
            assert subs_after[0].enabled is False
            assert subs_after[0].last_push_status_code == 410
    finally:
        async with sf() as cl:
            await set_tenant_context(cl, "tenant-a")
            ev_ids = (
                (
                    await cl.execute(
                        select(NotificationEventModel.id).where(
                            NotificationEventModel.owner_key.in_([owner_a, owner_b])
                        )
                    )
                )
                .scalars()
                .all()
            )
            if ev_ids:
                await cl.execute(
                    delete(NotificationDeliveryAttemptModel).where(
                        NotificationDeliveryAttemptModel.event_id.in_(ev_ids)
                    )
                )
            await cl.execute(
                delete(NotificationEventModel).where(
                    NotificationEventModel.owner_key.in_([owner_a, owner_b])
                )
            )
            await cl.execute(
                delete(NotificationDeviceSubscriptionModel).where(
                    NotificationDeviceSubscriptionModel.owner_key.in_([owner_a, owner_b])
                )
            )
            await cl.execute(
                delete(NotificationPreferenceModel).where(
                    NotificationPreferenceModel.owner_key.in_([owner_a, owner_b])
                )
            )
            await cl.commit()
    await engine.dispose()
