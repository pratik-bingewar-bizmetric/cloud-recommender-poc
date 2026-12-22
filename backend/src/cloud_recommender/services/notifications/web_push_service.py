"""Phase N1 Web Push service, SSRF guard, PostgreSQL outbox, and background delivery worker."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import ipaddress
import json
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import structlog
from cryptography.fernet import Fernet
from pywebpush import WebPushException, webpush  # type: ignore[import-untyped]
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.core.definer_paths import definer_function_available
from cloud_recommender.db.models import (
    NotificationDeliveryAttemptModel,
    NotificationDeviceSubscriptionModel,
    NotificationEventModel,
    NotificationPreferenceModel,
)
from cloud_recommender.db.session import get_session_factory
from cloud_recommender.schemas.notifications import (
    NotificationEventItem,
    NotificationHistoryResponse,
    NotificationPreferencesSchema,
    PushConfigResponse,
    PushSubscribeRequest,
    PushSubscriptionItem,
    PushTestRequest,
    PushTestResponse,
    UpdateNotificationPreferencesRequest,
)
from cloud_recommender.services.databricks.groq_provider import redact_secrets

logger = structlog.get_logger(__name__)

# Maintained push-service host allowlist (SSRF protection)
ALLOWED_PUSH_HOST_EXACT: tuple[str, ...] = (
    "fcm.googleapis.com",
    "android.googleapis.com",
    "updates.push.services.mozilla.com",
    "push.services.mozilla.com",
)
ALLOWED_PUSH_HOST_SUFFIXES: tuple[str, ...] = (
    ".notify.windows.com",
    ".push.apple.com",
    ".push.services.mozilla.com",
)

SUPPORTED_CATEGORIES: tuple[str, ...] = (
    "budget_warning",
    "budget_exceeded",
    "cost_anomaly",
    "resource_health",
    "databricks_job_failure",
    "optimization_opportunity",
    "ai_optimization_completed",
    "auth_expiry",
    "sync_failure",
)

SEVERITY_RANK: dict[str, int] = {
    "info": 0,
    "warning": 1,
    "high": 2,
    "critical": 3,
}


class PushEndpointValidationError(ValueError):
    """Raised when a Web Push subscription endpoint fails SSRF or HTTPS validation."""


def validate_push_endpoint(endpoint: str) -> str:
    """Validate subscription endpoint: HTTPS only, non-private, allowlisted push host."""
    cleaned = endpoint.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme != "https" or not parsed.netloc or not parsed.hostname:
        raise PushEndpointValidationError("Push subscription endpoint must use HTTPS.")
    if parsed.username or parsed.password:
        raise PushEndpointValidationError(
            "Push subscription endpoint must not contain credentials."
        )

    host = parsed.hostname.lower().rstrip(".")
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local"):
        raise PushEndpointValidationError("Local/private push endpoints are forbidden.")

    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
            raise PushEndpointValidationError("IP-literal push endpoints are forbidden.")
        raise PushEndpointValidationError("Raw IP push endpoints are not permitted.")
    except ValueError:
        pass  # Hostname is not a raw IP

    allowed = host in ALLOWED_PUSH_HOST_EXACT or any(
        host.endswith(suffix) for suffix in ALLOWED_PUSH_HOST_SUFFIXES
    )
    if not allowed:
        raise PushEndpointValidationError(
            f"Push host '{host}' is not in the maintained Web Push provider allowlist."
        )
    return cleaned


def sanitize_internal_destination(destination: str | None) -> str:
    """Allow only safe relative internal application routes (blocks open redirects)."""
    if not destination:
        return "/"
    cleaned = destination.strip()
    if not cleaned.startswith("/") or cleaned.startswith("//") or "\\" in cleaned:
        return "/"
    lowered = cleaned.lower()
    if lowered.startswith("/http:") or lowered.startswith("/https:") or "javascript:" in lowered:
        return "/"
    return cleaned


def sanitize_notification_text(text: str, max_len: int = 240) -> str:
    """Scrub secrets and bound text length for lock-screen safety."""
    scrubbed = redact_secrets(text or "").strip()
    if len(scrubbed) > max_len:
        return scrubbed[: max_len - 3].rstrip() + "..."
    return scrubbed


def _fernet_for_settings(settings: Settings) -> Fernet:
    """Derive symmetric Fernet key for encrypting subscription keys at rest."""
    material = (
        (
            settings.web_push_vapid_private_key.get_secret_value()
            if settings.web_push_vapid_private_key
            else ""
        )
        or settings.finops_signing_secret
        or "cloud-recommender-local-push-key"
    )
    digest = hashlib.sha256(material.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _in_quiet_hours(pref: NotificationPreferenceModel, now_utc: datetime) -> bool:
    if not pref.quiet_hours_start or not pref.quiet_hours_end:
        return False
    try:
        tz = ZoneInfo(pref.timezone or "UTC")
        local_now = now_utc.astimezone(tz)
        hhmm = local_now.strftime("%H:%M")
        start, end = pref.quiet_hours_start, pref.quiet_hours_end
        if start <= end:
            return start <= hhmm < end
        return hhmm >= start or hhmm < end
    except Exception:
        return False


class WebPushNotificationService:
    """Manages VAPID config, device subscriptions, preferences, outbox events, and Web Push delivery."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def is_vapid_configured(self) -> bool:
        pub = (self.settings.web_push_vapid_public_key or "").strip()
        priv = (
            self.settings.web_push_vapid_private_key.get_secret_value().strip()
            if self.settings.web_push_vapid_private_key
            else ""
        )
        return bool(pub and priv and self.settings.web_push_vapid_subject)

    def get_public_config(self) -> PushConfigResponse:
        configured = self.is_vapid_configured()
        return PushConfigResponse(
            enabled=self.settings.web_push_enabled,
            configured=configured,
            public_key=(
                self.settings.web_push_vapid_public_key.strip()
                if (configured and self.settings.web_push_enabled)
                else None
            ),
            ttl_seconds=self.settings.web_push_ttl_seconds,
            max_devices_per_user=self.settings.web_push_max_devices_per_user,
            supported_categories=list(SUPPORTED_CATEGORIES),
        )

    async def subscribe_device(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        user_id: str,
        owner_key: str,
        request: PushSubscribeRequest,
    ) -> PushSubscriptionItem:
        endpoint = validate_push_endpoint(request.endpoint)
        endpoint_hash = hashlib.sha256(endpoint.encode("utf-8")).hexdigest()
        fernet = _fernet_for_settings(self.settings)
        encrypted_keys = fernet.encrypt(
            json.dumps({"p256dh": request.keys.p256dh, "auth": request.keys.auth}).encode("utf-8")
        ).decode("ascii")

        existing = (
            await session.execute(
                select(NotificationDeviceSubscriptionModel).where(
                    NotificationDeviceSubscriptionModel.owner_key == owner_key,
                    NotificationDeviceSubscriptionModel.endpoint_hash == endpoint_hash,
                )
            )
        ).scalar_one_or_none()

        if existing is not None:
            existing.device_label = request.device_label
            existing.browser_name = request.browser_name
            existing.os_name = request.os_name
            existing.endpoint = endpoint
            existing.encrypted_keys = encrypted_keys
            existing.enabled = True
            existing.failure_count = 0
            existing.revoked_at = None
            await session.flush()
            return self._sub_to_item(existing)

        active_count = (
            await session.execute(
                select(func.count(NotificationDeviceSubscriptionModel.id)).where(
                    NotificationDeviceSubscriptionModel.owner_key == owner_key,
                    NotificationDeviceSubscriptionModel.enabled.is_(True),
                )
            )
        ).scalar_one()
        if active_count >= self.settings.web_push_max_devices_per_user:
            raise ValueError(
                f"Maximum of {self.settings.web_push_max_devices_per_user} active devices reached for this user."
            )

        # Prevent stale cross-user delivery if same browser endpoint switched accounts. Under RLS
        # (0033) the other account may belong to another tenant, so PostgreSQL uses the narrow
        # definer function that only disables other owners' rows for this exact endpoint.
        if await definer_function_available(
            session, "finops_revoke_push_endpoint_elsewhere(text,text)"
        ):
            await session.execute(
                text("SELECT finops_revoke_push_endpoint_elsewhere(:h, :o)"),
                {"h": endpoint_hash, "o": owner_key},
            )
        else:
            await session.execute(
                update(NotificationDeviceSubscriptionModel)
                .where(
                    NotificationDeviceSubscriptionModel.endpoint_hash == endpoint_hash,
                    NotificationDeviceSubscriptionModel.owner_key != owner_key,
                )
                .values(enabled=False, revoked_at=datetime.now(UTC))
            )

        row = NotificationDeviceSubscriptionModel(
            tenant_id=tenant_id,
            user_id=user_id,
            owner_key=owner_key,
            device_label=request.device_label,
            browser_name=request.browser_name,
            os_name=request.os_name,
            endpoint=endpoint,
            endpoint_hash=endpoint_hash,
            encrypted_keys=encrypted_keys,
            enabled=True,
        )
        session.add(row)
        await session.flush()
        return self._sub_to_item(row)

    async def list_subscriptions(
        self, session: AsyncSession, *, owner_key: str
    ) -> list[PushSubscriptionItem]:
        rows = (
            (
                await session.execute(
                    select(NotificationDeviceSubscriptionModel)
                    .where(NotificationDeviceSubscriptionModel.owner_key == owner_key)
                    .order_by(NotificationDeviceSubscriptionModel.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        return [self._sub_to_item(r) for r in rows]

    async def delete_subscription(
        self, session: AsyncSession, *, owner_key: str, subscription_id: str
    ) -> bool:
        try:
            sub_uuid = uuid.UUID(subscription_id)
        except ValueError:
            return False
        res = await session.execute(
            delete(NotificationDeviceSubscriptionModel).where(
                NotificationDeviceSubscriptionModel.id == sub_uuid,
                NotificationDeviceSubscriptionModel.owner_key == owner_key,
            )
        )
        await session.flush()
        return (res.rowcount or 0) > 0  # type: ignore[attr-defined]

    async def get_preferences(
        self, session: AsyncSession, *, tenant_id: str, user_id: str, owner_key: str
    ) -> NotificationPreferencesSchema:
        row = (
            await session.execute(
                select(NotificationPreferenceModel).where(
                    NotificationPreferenceModel.owner_key == owner_key
                )
            )
        ).scalar_one_or_none()
        if row is None:
            row = NotificationPreferenceModel(
                tenant_id=tenant_id,
                user_id=user_id,
                owner_key=owner_key,
                desktop_enabled=True,
                mobile_enabled=True,
                enabled_categories_json=list(SUPPORTED_CATEGORIES),
                minimum_severity="info",
                timezone="UTC",
            )
            session.add(row)
            await session.flush()
        return NotificationPreferencesSchema(
            desktop_enabled=row.desktop_enabled,
            mobile_enabled=row.mobile_enabled,
            enabled_categories=list(row.enabled_categories_json or []),
            minimum_severity=row.minimum_severity,  # type: ignore[arg-type]
            quiet_hours_start=row.quiet_hours_start,
            quiet_hours_end=row.quiet_hours_end,
            timezone=row.timezone,
        )

    async def update_preferences(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        user_id: str,
        owner_key: str,
        patch: UpdateNotificationPreferencesRequest,
    ) -> NotificationPreferencesSchema:
        await self.get_preferences(
            session, tenant_id=tenant_id, user_id=user_id, owner_key=owner_key
        )
        row = (
            await session.execute(
                select(NotificationPreferenceModel).where(
                    NotificationPreferenceModel.owner_key == owner_key
                )
            )
        ).scalar_one()
        if patch.desktop_enabled is not None:
            row.desktop_enabled = patch.desktop_enabled
        if patch.mobile_enabled is not None:
            row.mobile_enabled = patch.mobile_enabled
        if patch.enabled_categories is not None:
            row.enabled_categories_json = [
                c for c in patch.enabled_categories if c in SUPPORTED_CATEGORIES
            ]
        if patch.minimum_severity is not None:
            row.minimum_severity = patch.minimum_severity
        if patch.quiet_hours_start is not None:
            row.quiet_hours_start = patch.quiet_hours_start or None
        if patch.quiet_hours_end is not None:
            row.quiet_hours_end = patch.quiet_hours_end or None
        if patch.timezone is not None:
            row.timezone = patch.timezone
        await session.flush()
        return await self.get_preferences(
            session, tenant_id=tenant_id, user_id=user_id, owner_key=owner_key
        )

    async def enqueue_event(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        user_id: str,
        owner_key: str,
        cloud_provider: str,
        category: str,
        severity: str,
        title: str,
        body: str,
        internal_destination: str,
        dedup_key: str,
        connection_id: str | None = None,
        workspace_or_resource_ref: str | None = None,
        is_synthetic: bool = False,
        deliver_after: datetime | None = None,
        cooldown_minutes: int = 30,
    ) -> NotificationEventModel | None:
        """Persist a sanitized notification event into the PostgreSQL outbox with deduplication."""
        now = datetime.now(UTC)

        # Deduplicate automatic alerts within cooldown window
        if not is_synthetic and cooldown_minutes > 0:
            cutoff = now - timedelta(minutes=cooldown_minutes)
            dup = (
                await session.execute(
                    select(NotificationEventModel).where(
                        NotificationEventModel.owner_key == owner_key,
                        NotificationEventModel.dedup_key == dedup_key,
                        NotificationEventModel.event_timestamp >= cutoff,
                        NotificationEventModel.cancelled_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if dup is not None:
                return None

        # Enforce user preferences for non-synthetic events
        if not is_synthetic:
            pref_row = (
                await session.execute(
                    select(NotificationPreferenceModel).where(
                        NotificationPreferenceModel.owner_key == owner_key
                    )
                )
            ).scalar_one_or_none()
            if pref_row is not None:
                if category not in (pref_row.enabled_categories_json or []):
                    return None
                if SEVERITY_RANK.get(severity, 0) < SEVERITY_RANK.get(pref_row.minimum_severity, 0):
                    return None
                if _in_quiet_hours(pref_row, now):
                    return None

        event = NotificationEventModel(
            tenant_id=tenant_id,
            user_id=user_id,
            owner_key=owner_key,
            cloud_provider=cloud_provider,
            connection_id=connection_id,
            workspace_or_resource_ref=workspace_or_resource_ref,
            category=category,
            severity=severity,
            title=sanitize_notification_text(title, max_len=140),
            body=sanitize_notification_text(body, max_len=280),
            internal_destination=sanitize_internal_destination(internal_destination),
            dedup_key=dedup_key,
            is_synthetic=is_synthetic,
            outbox_status="pending",
            deliver_after=deliver_after or now,
        )
        session.add(event)
        await session.flush()
        return event

    async def schedule_synthetic_test(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        user_id: str,
        owner_key: str,
        request: PushTestRequest,
    ) -> PushTestResponse:
        """Schedule (10s) or immediately dispatch the synthetic budget-exceeded Web Push test."""
        now = datetime.now(UTC)
        deliver_at = now + timedelta(seconds=request.delay_seconds)
        event = await self.enqueue_event(
            session,
            tenant_id=tenant_id,
            user_id=user_id,
            owner_key=owner_key,
            cloud_provider="synthetic",
            category="synthetic_test",
            severity="high",
            title="Budget Threshold Exceeded — Test",
            body=(
                f"Simulated spending has exceeded the configured budget "
                f"(${request.synthetic_spending_initial:.0f} -> ${request.synthetic_spending_after:.0f} vs "
                f"${request.synthetic_budget:.0f} limit)."
            ),
            internal_destination="/?view=monitoring&tab=cost_waste&alert=synthetic-budget-test",
            dedup_key=f"synthetic-test-{uuid.uuid4().hex[:12]}",
            is_synthetic=True,
            deliver_after=deliver_at,
            cooldown_minutes=0,
        )
        assert event is not None

        if not self.settings.web_push_enabled or not self.is_vapid_configured():
            return PushTestResponse(
                event_id=str(event.id),
                status="push_disabled",
                scheduled_for=deliver_at,
                is_synthetic=True,
                message="Synthetic alert persisted; Web Push delivery is disabled on the backend.",
            )

        if request.delay_seconds > 0:
            return PushTestResponse(
                event_id=str(event.id),
                status="scheduled",
                scheduled_for=deliver_at,
                is_synthetic=True,
                message=f"Synthetic Web Push test scheduled for delivery in {request.delay_seconds} seconds.",
            )

        accepted, failed, active_count = await self.deliver_event(session, event=event)
        if active_count == 0:
            return PushTestResponse(
                event_id=str(event.id),
                status="no_active_devices",
                scheduled_for=deliver_at,
                is_synthetic=True,
                accepted_devices=0,
                failed_devices=0,
                message="No active Web Push device subscriptions registered for this user.",
            )
        return PushTestResponse(
            event_id=str(event.id),
            status="dispatched",
            scheduled_for=deliver_at,
            is_synthetic=True,
            accepted_devices=accepted,
            failed_devices=failed,
            message=f"Push service accepted notification for {accepted} device(s).",
        )

    async def cancel_event(self, session: AsyncSession, *, owner_key: str, event_id: str) -> bool:
        try:
            ev_uuid = uuid.UUID(event_id)
        except ValueError:
            return False
        res = await session.execute(
            update(NotificationEventModel)
            .where(
                NotificationEventModel.id == ev_uuid,
                NotificationEventModel.owner_key == owner_key,
                NotificationEventModel.outbox_status == "pending",
                NotificationEventModel.cancelled_at.is_(None),
            )
            .values(outbox_status="cancelled", cancelled_at=datetime.now(UTC))
        )
        await session.flush()
        return (res.rowcount or 0) > 0  # type: ignore[attr-defined]

    async def deliver_event(
        self, session: AsyncSession, *, event: NotificationEventModel
    ) -> tuple[int, int, int]:
        """Deliver one outbox event to all active user subscriptions with bounded retries."""
        subs = (
            (
                await session.execute(
                    select(NotificationDeviceSubscriptionModel).where(
                        NotificationDeviceSubscriptionModel.owner_key == event.owner_key,
                        NotificationDeviceSubscriptionModel.enabled.is_(True),
                        NotificationDeviceSubscriptionModel.revoked_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )

        if not subs:
            event.outbox_status = "no_subscriptions"
            event.dispatched_at = datetime.now(UTC)
            await session.flush()
            return 0, 0, 0

        if not self.settings.web_push_enabled or not self.is_vapid_configured():
            event.outbox_status = "skipped_disabled"
            await session.flush()
            return 0, 0, len(subs)

        fernet = _fernet_for_settings(self.settings)
        priv_key = self.settings.web_push_vapid_private_key.get_secret_value().strip()  # type: ignore[union-attr]
        payload = json.dumps(
            {
                "notification_id": str(event.id),
                "title": event.title,
                "body": event.body,
                "tag": event.dedup_key,
                "category": event.category,
                "severity": event.severity,
                "is_synthetic": event.is_synthetic,
                "targetUrl": sanitize_internal_destination(event.internal_destination),
                "timestamp": event.event_timestamp.isoformat(),
            }
        )

        accepted = 0
        failed = 0
        max_retries = self.settings.web_push_max_retries

        for sub in subs:
            try:
                keys = json.loads(
                    fernet.decrypt(sub.encrypted_keys.encode("ascii")).decode("utf-8")
                )
                sub_info = {"endpoint": sub.endpoint, "keys": keys}
            except Exception:
                sub.enabled = False
                sub.revoked_at = datetime.now(UTC)
                failed += 1
                continue

            sub_accepted = False
            last_code: int | None = None
            last_err: str | None = None
            attempts = 0

            for attempt in range(max_retries + 1):
                attempts = attempt
                try:
                    resp = await asyncio.to_thread(
                        webpush,
                        subscription_info=sub_info,
                        data=payload,
                        vapid_private_key=priv_key,
                        vapid_claims={"sub": self.settings.web_push_vapid_subject},
                        ttl=self.settings.web_push_ttl_seconds,
                        timeout=10,
                    )
                    last_code = getattr(resp, "status_code", 201)
                    sub.last_push_status_code = last_code
                    sub.last_push_at = datetime.now(UTC)
                    sub.failure_count = 0
                    sub_accepted = True
                    break
                except WebPushException as exc:
                    last_code = getattr(exc.response, "status_code", None) if exc.response else None
                    last_err = f"http_{last_code}" if last_code else "webpush_error"
                    if last_code in (404, 410):
                        # Expired or unsubscribed endpoint -> deactivate cleanly
                        sub.enabled = False
                        sub.revoked_at = datetime.now(UTC)
                        sub.last_push_status_code = last_code
                        break
                    if last_code == 429 and exc.response is not None:
                        retry_after = exc.response.headers.get("Retry-After")
                        delay = (
                            min(10.0, float(retry_after))
                            if retry_after and retry_after.isdigit()
                            else 1.5
                        )
                        if attempt < max_retries:
                            await asyncio.sleep(delay)
                            continue
                    if attempt < max_retries and (last_code is None or last_code >= 500):
                        await asyncio.sleep(0.5 * (2**attempt))
                        continue
                    break
                except Exception as exc:
                    last_err = type(exc).__name__
                    if attempt < max_retries:
                        await asyncio.sleep(0.5 * (2**attempt))
                        continue
                    break

            session.add(
                NotificationDeliveryAttemptModel(
                    event_id=event.id,
                    subscription_id=sub.id,
                    status="accepted"
                    if sub_accepted
                    else ("expired" if last_code in (404, 410) else "failed"),
                    push_status_code=last_code,
                    retry_count=attempts,
                    error_classification=None if sub_accepted else last_err,
                )
            )
            if sub_accepted:
                accepted += 1
            else:
                sub.failure_count += 1
                failed += 1

        event.outbox_status = "dispatched" if accepted > 0 else "failed"
        event.dispatched_at = datetime.now(UTC)
        await session.flush()
        return accepted, failed, len(subs)

    async def process_due_outbox(self, session: AsyncSession, limit: int = 20) -> int:
        """Claim and deliver due pending outbox notifications (survives backend restarts).

        PostgreSQL (tenant RLS, 0033): the cross-tenant worker claims ``(event_id, tenant)`` pairs
        through the narrow definer ``finops_claim_notification_outbox`` and then loads and delivers
        each event under that tenant's RLS context, all in the caller's transaction (a crash before
        commit returns the events to ``pending``).
        """
        if await definer_function_available(session, "finops_claim_notification_outbox(integer)"):
            from cloud_recommender.db.session import set_tenant_context

            claimed = (
                await session.execute(
                    text("SELECT event_id, tenant_id FROM finops_claim_notification_outbox(:n)"),
                    {"n": int(limit)},
                )
            ).all()
            processed = 0
            for event_id, tenant in claimed:
                await set_tenant_context(session, str(tenant))
                ev = (
                    await session.execute(
                        select(NotificationEventModel).where(
                            NotificationEventModel.id == uuid.UUID(str(event_id))
                        )
                    )
                ).scalar_one_or_none()
                if ev is None:
                    continue
                await self.deliver_event(session, event=ev)
                processed += 1
            return processed

        now = datetime.now(UTC)
        due = (
            (
                await session.execute(
                    select(NotificationEventModel)
                    .where(
                        NotificationEventModel.outbox_status == "pending",
                        NotificationEventModel.cancelled_at.is_(None),
                        NotificationEventModel.deliver_after <= now,
                    )
                    .order_by(NotificationEventModel.deliver_after.asc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )

        processed = 0
        for ev in due:
            ev.outbox_status = "processing"
            await session.flush()
            await self.deliver_event(session, event=ev)
            processed += 1
        return processed

    async def list_history(
        self, session: AsyncSession, *, owner_key: str, limit: int = 50
    ) -> NotificationHistoryResponse:
        rows = (
            (
                await session.execute(
                    select(NotificationEventModel)
                    .where(
                        NotificationEventModel.owner_key == owner_key,
                        NotificationEventModel.cancelled_at.is_(None),
                    )
                    .order_by(NotificationEventModel.event_timestamp.desc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
        unread = (
            await session.execute(
                select(func.count(NotificationEventModel.id)).where(
                    NotificationEventModel.owner_key == owner_key,
                    NotificationEventModel.cancelled_at.is_(None),
                    NotificationEventModel.is_read.is_(False),
                )
            )
        ).scalar_one()
        return NotificationHistoryResponse(
            unread_count=int(unread),
            items=[
                NotificationEventItem(
                    id=str(r.id),
                    cloud_provider=r.cloud_provider,
                    connection_id=r.connection_id,
                    workspace_or_resource_ref=r.workspace_or_resource_ref,
                    category=r.category,
                    severity=r.severity,
                    title=r.title,
                    body=r.body,
                    internal_destination=r.internal_destination,
                    is_synthetic=r.is_synthetic,
                    is_read=r.is_read,
                    outbox_status=r.outbox_status,
                    deliver_after=r.deliver_after,
                    dispatched_at=r.dispatched_at,
                    event_timestamp=r.event_timestamp,
                )
                for r in rows
            ],
        )

    async def mark_read(
        self, session: AsyncSession, *, owner_key: str, notification_id: str
    ) -> bool:
        try:
            ev_uuid = uuid.UUID(notification_id)
        except ValueError:
            return False
        res = await session.execute(
            update(NotificationEventModel)
            .where(
                NotificationEventModel.id == ev_uuid,
                NotificationEventModel.owner_key == owner_key,
            )
            .values(is_read=True)
        )
        await session.flush()
        return (res.rowcount or 0) > 0  # type: ignore[attr-defined]

    async def mark_all_read(self, session: AsyncSession, *, owner_key: str) -> int:
        res = await session.execute(
            update(NotificationEventModel)
            .where(
                NotificationEventModel.owner_key == owner_key,
                NotificationEventModel.is_read.is_(False),
            )
            .values(is_read=True)
        )
        await session.flush()
        return int(res.rowcount or 0)  # type: ignore[attr-defined]

    def _sub_to_item(self, row: NotificationDeviceSubscriptionModel) -> PushSubscriptionItem:
        return PushSubscriptionItem(
            id=str(row.id),
            device_label=row.device_label,
            browser_name=row.browser_name,
            os_name=row.os_name,
            enabled=row.enabled,
            failure_count=row.failure_count,
            last_push_status_code=row.last_push_status_code,
            last_push_at=row.last_push_at,
            created_at=row.created_at,
        )


class NotificationDeliveryWorker:
    """Controlled background worker polling the PostgreSQL notification outbox."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run_loop(), name="notification-delivery-worker")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=5.0)
            except TimeoutError:
                self._task.cancel()
            self._task = None

    async def _run_loop(self) -> None:
        service = WebPushNotificationService(self.settings)
        session_factory = get_session_factory()
        while not self._stop_event.is_set():
            try:
                async with session_factory() as session:
                    processed = await service.process_due_outbox(session)
                    if processed > 0:
                        await session.commit()
            except Exception as exc:
                logger.warning("notification_worker_poll_error", error=str(exc))
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(), timeout=self.settings.web_push_worker_poll_seconds
                )
            except TimeoutError:
                continue


_worker: NotificationDeliveryWorker | None = None


def get_notification_worker() -> NotificationDeliveryWorker:
    global _worker
    if _worker is None:
        _worker = NotificationDeliveryWorker()
    return _worker
