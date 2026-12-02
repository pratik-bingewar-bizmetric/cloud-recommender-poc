"""Enterprise Email Notification & Outbox Service for Access Requests (Phase D9)."""

from __future__ import annotations

import asyncio
import html
import smtplib
import uuid
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.db.models import (
    AccessRequestDeliveryAttemptModel,
    AccessRequestEmailOutboxModel,
    AccessRequestModel,
)
from cloud_recommender.schemas.access_requests import EmailDeliveryStatus
from cloud_recommender.services.databricks.groq_provider import redact_secrets

logger = structlog.get_logger(__name__)

# In-memory capture list for 'mock' email provider (safe automated testing & local dev)
_MOCK_CAPTURED_EMAILS: list[dict[str, Any]] = []


def get_mock_captured_emails() -> list[dict[str, Any]]:
    return list(_MOCK_CAPTURED_EMAILS)


def clear_mock_captured_emails() -> None:
    _MOCK_CAPTURED_EMAILS.clear()


class EmailNotificationService:
    """Persistent outbox + multi-provider email transport (mock, smtp, graph)."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def build_access_request_email(
        self,
        req: AccessRequestModel,
        permission_labels: list[str],
        *,
        is_reminder: bool = False,
    ) -> tuple[str, str, str]:
        """Build safe, sanitized subject, text, and HTML email without secrets or source code."""
        prefix = "[REMINDER] " if is_reminder else ""
        subject = (
            f"{prefix}FinOps Read-Only Access Request {req.request_code} — "
            f"{req.workload_name} ({req.provider})"
        )
        review_url = (
            f"{self.settings.access_request_app_base_url.rstrip('/')}"
            f"/?view=access-requests&requestId={req.id}"
        )
        created_str = (
            req.created_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
            if req.created_at
            else datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
        )
        duration_text = f"{req.requested_duration_days} days" if req.requested_duration_days else "Standard policy"
        perms_bullets = "\n".join(f"  - {p}" for p in permission_labels)
        perms_html = "".join(f"<li>{html.escape(p)}</li>" for p in permission_labels)

        body_text = (
            f"FinOps Access Request: {req.request_code}\n"
            f"Requester: {req.requester_name} ({req.requester_email})\n"
            f"Assigned Approver: {req.approver_name or 'Access Administrator'} ({req.approver_email})\n"
            f"Provider: {req.provider}\n"
            f"Workload: {req.workload_name} (ID: {req.workload_id})\n"
            f"Workspace / Scope: {req.workspace_name or req.resource_scope}\n"
            f"Identity Requiring Access: {req.identity_requiring_access}\n"
            f"Requested Duration: {duration_text}\n"
            f"Request Date/Time: {created_str}\n\n"
            f"Requested Read-Only Permissions:\n{perms_bullets}\n\n"
            f"Business Justification:\n{req.business_justification}\n\n"
            f"Review Request in FinOps Portal:\n{review_url}\n\n"
            "Notice: This request is strictly for read-only optimization analysis and does NOT "
            "authorize workload execution or infrastructure modification."
        )

        body_html = (
            "<div style='font-family:Segoe UI,Arial,sans-serif;max-width:640px;color:#0f172a'>"
            f"<h2 style='margin-bottom:4px'>{html.escape(prefix)}FinOps Read-Only Access Request</h2>"
            f"<p style='color:#475569;margin-top:0'>Request ID: <strong>{html.escape(req.request_code)}</strong></p>"
            "<table style='width:100%;border-collapse:collapse;font-size:13px;margin:12px 0'>"
            f"<tr><td style='padding:6px;border-bottom:1px solid #e2e8f0'><strong>Requester</strong></td>"
            f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{html.escape(req.requester_name)} ({html.escape(req.requester_email)})</td></tr>"
            f"<tr><td style='padding:6px;border-bottom:1px solid #e2e8f0'><strong>Provider / Scope</strong></td>"
            f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{html.escape(req.provider)} &bull; {html.escape(req.workspace_name or req.resource_scope)}</td></tr>"
            f"<tr><td style='padding:6px;border-bottom:1px solid #e2e8f0'><strong>Workload</strong></td>"
            f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{html.escape(req.workload_name)} ({html.escape(req.workload_id)})</td></tr>"
            f"<tr><td style='padding:6px;border-bottom:1px solid #e2e8f0'><strong>Target Identity</strong></td>"
            f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{html.escape(req.identity_requiring_access)}</td></tr>"
            f"<tr><td style='padding:6px;border-bottom:1px solid #e2e8f0'><strong>Duration</strong></td>"
            f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{html.escape(duration_text)}</td></tr>"
            f"<tr><td style='padding:6px;border-bottom:1px solid #e2e8f0'><strong>Requested At</strong></td>"
            f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{html.escape(created_str)}</td></tr>"
            "</table>"
            "<p style='font-size:13px;margin-bottom:4px'><strong>Requested Read-Only Permissions:</strong></p>"
            f"<ul style='font-size:13px;margin-top:4px'>{perms_html}</ul>"
            "<p style='font-size:13px;margin-bottom:4px'><strong>Business Justification:</strong></p>"
            f"<p style='font-size:13px;background:#f8fafc;padding:10px;border-radius:6px'>{html.escape(req.business_justification)}</p>"
            f"<p style='margin:16px 0'><a href='{html.escape(review_url)}' style='background:#0f172a;color:#ffffff;padding:10px 16px;text-decoration:none;border-radius:6px;font-weight:600;font-size:13px'>Review Access Request</a></p>"
            "<p style='font-size:11px;color:#64748b'>Strictly read-only optimization analysis; does not authorize workload execution or infrastructure modification.</p>"
            "</div>"
        )
        return subject, body_text, body_html

    async def queue_and_dispatch(
        self,
        db: AsyncSession,
        *,
        req: AccessRequestModel,
        recipient_email: str,
        permission_labels: list[str],
        idempotency_key: str,
        is_reminder: bool = False,
        force_provider: str | None = None,
    ) -> AccessRequestEmailOutboxModel:
        """Persist email to outbox (idempotent) and attempt immediate bounded delivery."""
        existing = (
            await db.execute(
                select(AccessRequestEmailOutboxModel).where(
                    AccessRequestEmailOutboxModel.idempotency_key == idempotency_key
                )
            )
        ).scalars().first()
        if existing is not None:
            return existing

        provider = force_provider or self.settings.email_provider
        subject, body_text, body_html = self.build_access_request_email(
            req, permission_labels, is_reminder=is_reminder
        )
        outbox = AccessRequestEmailOutboxModel(
            id=uuid.uuid4(),
            request_id=req.id,
            idempotency_key=idempotency_key,
            recipient_email=recipient_email,
            subject=subject,
            body_text=body_text,
            body_html=body_html,
            provider=provider,
            delivery_status=EmailDeliveryStatus.QUEUED.value,
            retry_count=0,
        )
        db.add(outbox)
        await db.flush()

        await self._deliver_with_retries(db, outbox)
        return outbox

    async def _deliver_with_retries(
        self,
        db: AsyncSession,
        outbox: AccessRequestEmailOutboxModel,
    ) -> None:
        max_attempts = max(1, min(self.settings.email_max_retries, 5))
        for attempt in range(1, max_attempts + 1):
            outbox.delivery_status = EmailDeliveryStatus.SENDING.value
            try:
                msg_id = await self._send_via_provider(outbox)
                outbox.delivery_status = EmailDeliveryStatus.ACCEPTED_BY_MAIL_SERVICE.value
                outbox.provider_message_id = msg_id
                outbox.sent_at = datetime.now(UTC)
                outbox.last_error = None
                db.add(
                    AccessRequestDeliveryAttemptModel(
                        id=uuid.uuid4(),
                        outbox_id=outbox.id,
                        attempt_number=attempt,
                        provider=outbox.provider,
                        status=EmailDeliveryStatus.ACCEPTED_BY_MAIL_SERVICE.value,
                    )
                )
                return
            except Exception as exc:
                safe_err = redact_secrets(str(exc))[:500]
                outbox.retry_count = attempt
                outbox.last_error = safe_err
                db.add(
                    AccessRequestDeliveryAttemptModel(
                        id=uuid.uuid4(),
                        outbox_id=outbox.id,
                        attempt_number=attempt,
                        provider=outbox.provider,
                        status=EmailDeliveryStatus.FAILED.value,
                        error_classification=type(exc).__name__,
                        error_message=safe_err,
                    )
                )
                if attempt < max_attempts:
                    await asyncio.sleep(min(0.05 * (2 ** (attempt - 1)), 0.5))
                else:
                    outbox.delivery_status = EmailDeliveryStatus.FAILED.value
                    logger.warning(
                        "access_request_email_delivery_failed",
                        outbox_id=str(outbox.id),
                        provider=outbox.provider,
                        attempts=attempt,
                        error=safe_err,
                    )

    async def _send_via_provider(self, outbox: AccessRequestEmailOutboxModel) -> str:
        if outbox.provider == "mock":
            msg_id = f"mock-mail-{uuid.uuid4().hex[:12]}"
            _MOCK_CAPTURED_EMAILS.append(
                {
                    "outbox_id": str(outbox.id),
                    "request_id": str(outbox.request_id),
                    "recipient_email": outbox.recipient_email,
                    "subject": outbox.subject,
                    "body_text": outbox.body_text,
                    "provider_message_id": msg_id,
                    "sent_at": datetime.now(UTC).isoformat(),
                }
            )
            return msg_id

        if outbox.provider == "smtp":
            if not self.settings.smtp_host:
                raise ValueError("SMTP_HOST is not configured.")
            return await asyncio.to_thread(self._send_smtp_sync, outbox)

        if outbox.provider == "graph":
            return await self._send_graph(outbox)

        raise ValueError(f"Unsupported email provider: {outbox.provider}")

    def _send_smtp_sync(self, outbox: AccessRequestEmailOutboxModel) -> str:
        msg = EmailMessage()
        msg["From"] = f"{self.settings.email_sender_name} <{self.settings.email_sender_address}>"
        msg["To"] = outbox.recipient_email
        msg["Subject"] = outbox.subject
        msg.set_content(outbox.body_text)
        msg.add_alternative(outbox.body_html, subtype="html")

        with smtplib.SMTP(self.settings.smtp_host or "", self.settings.smtp_port, timeout=15) as server:
            if self.settings.smtp_use_tls:
                server.starttls()
            if self.settings.smtp_username and self.settings.smtp_password:
                server.login(
                    self.settings.smtp_username,
                    self.settings.smtp_password.get_secret_value(),
                )
            server.send_message(msg)
        return f"smtp-{uuid.uuid4().hex[:12]}"

    async def _send_graph(self, outbox: AccessRequestEmailOutboxModel) -> str:
        if (
            not self.settings.graph_tenant_id
            or not self.settings.graph_client_id
            or not self.settings.graph_client_secret
            or not self.settings.graph_sender_user_id
        ):
            raise ValueError("Microsoft Graph mail credentials are not fully configured.")

        token_url = f"https://login.microsoftonline.com/{self.settings.graph_tenant_id}/oauth2/v2.0/token"
        async with httpx.AsyncClient(timeout=15.0) as client:
            tok_resp = await client.post(
                token_url,
                data={
                    "client_id": self.settings.graph_client_id,
                    "client_secret": self.settings.graph_client_secret.get_secret_value(),
                    "scope": "https://graph.microsoft.com/.default",
                    "grant_type": "client_credentials",
                },
            )
            tok_resp.raise_for_status()
            access_token = tok_resp.json()["access_token"]

            send_url = (
                f"https://graph.microsoft.com/v1.0/users/"
                f"{self.settings.graph_sender_user_id}/sendMail"
            )
            mail_resp = await client.post(
                send_url,
                headers={"Authorization": f"Bearer {access_token}"},
                json={
                    "message": {
                        "subject": outbox.subject,
                        "body": {"contentType": "HTML", "content": outbox.body_html},
                        "toRecipients": [{"emailAddress": {"address": outbox.recipient_email}}],
                    },
                    "saveToSentItems": True,
                },
            )
            mail_resp.raise_for_status()
        return f"graph-{uuid.uuid4().hex[:12]}"

