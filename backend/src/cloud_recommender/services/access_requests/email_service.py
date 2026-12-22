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


class GraphMailError(Exception):
    """Typed Microsoft Graph Mail.Send error with retryability classification."""

    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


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
        sender_display_name: str | None = None,
    ) -> tuple[str, str, str]:
        """Build safe, sanitized subject, text, and HTML email without secrets or source code."""
        prefix = "[REMINDER] " if is_reminder else ""
        subject = f"{prefix}[FinOps Access Request] {req.workload_name}"
        base_url = self.settings.access_request_app_base_url.rstrip("/")
        is_localhost = "localhost" in base_url.lower() or "127.0.0.1" in base_url
        review_url = (
            None if is_localhost else f"{base_url}/?view=access-requests&requestId={req.id}"
        )
        created_str = (
            req.created_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
            if req.created_at
            else datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
        )
        approver_greeting = req.approver_name or "Access Approver"
        sender_signoff = sender_display_name or req.sender_name or req.requester_name
        required_perm_text = ", ".join(permission_labels)
        perms_html = "".join(f"<li>{html.escape(p)}</li>" for p in permission_labels)
        review_section_text = (
            f"Review Request in FinOps Portal: {review_url}"
            if review_url
            else (
                f"To review or approve this request, open the FinOps Access Request Center "
                f"and locate Request ID: {req.request_code}."
            )
        )
        review_section_html = (
            f"<p style='margin:16px 0'><a href='{html.escape(review_url)}' "
            "style='background:#0f172a;color:#ffffff;padding:10px 16px;text-decoration:none;"
            "border-radius:6px;font-weight:600;font-size:13px'>Review Access Request</a></p>"
            if review_url
            else (
                f"<p style='font-size:13px;background:#f1f5f9;padding:10px;border-radius:6px'>"
                f"Open the FinOps Access Request Center and locate Request ID "
                f"<strong>{html.escape(req.request_code)}</strong> to review this request.</p>"
            )
        )

        body_text = (
            f"Hi {approver_greeting},\n\n"
            "I am requesting read-only access to the following resource for performance and cost optimization analysis.\n\n"
            f"Resource: {req.workload_name}\n"
            f"Cloud platform: {req.provider}\n"
            f"Resource scope: {req.workspace_name or req.resource_scope}\n"
            f"Required permission: {required_perm_text}\n"
            f"Requester: {req.requester_name} ({req.requester_email})\n"
            f"Access identity: {req.identity_requiring_access}\n"
            f"Request ID: {req.request_code}\n"
            f"Requested on: {created_str}\n\n"
            "Kindly review the request and provide the required access if appropriate.\n\n"
            f"{review_section_text}\n\n"
            f"Thanks,\n{sender_signoff}\n"
        )

        body_html = (
            "<div style='font-family:Segoe UI,Arial,sans-serif;max-width:640px;color:#0f172a'>"
            f"<p>Hi {html.escape(approver_greeting)},</p>"
            "<p>I am requesting read-only access to the following resource for performance and cost optimization analysis.</p>"
            "<table style='width:100%;border-collapse:collapse;font-size:13px;margin:12px 0'>"
            f"<tr><td style='padding:6px;border-bottom:1px solid #e2e8f0'><strong>Resource</strong></td>"
            f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{html.escape(req.workload_name)}</td></tr>"
            f"<tr><td style='padding:6px;border-bottom:1px solid #e2e8f0'><strong>Cloud platform</strong></td>"
            f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{html.escape(req.provider)}</td></tr>"
            f"<tr><td style='padding:6px;border-bottom:1px solid #e2e8f0'><strong>Resource scope</strong></td>"
            f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{html.escape(req.workspace_name or req.resource_scope)}</td></tr>"
            f"<tr><td style='padding:6px;border-bottom:1px solid #e2e8f0'><strong>Requester</strong></td>"
            f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{html.escape(req.requester_name)} ({html.escape(req.requester_email)})</td></tr>"
            f"<tr><td style='padding:6px;border-bottom:1px solid #e2e8f0'><strong>Access identity</strong></td>"
            f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{html.escape(req.identity_requiring_access)}</td></tr>"
            f"<tr><td style='padding:6px;border-bottom:1px solid #e2e8f0'><strong>Request ID</strong></td>"
            f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{html.escape(req.request_code)}</td></tr>"
            f"<tr><td style='padding:6px;border-bottom:1px solid #e2e8f0'><strong>Requested on</strong></td>"
            f"<td style='padding:6px;border-bottom:1px solid #e2e8f0'>{html.escape(created_str)}</td></tr>"
            "</table>"
            "<p style='font-size:13px;margin-bottom:4px'><strong>Required permission:</strong></p>"
            f"<ul style='font-size:13px;margin-top:4px'>{perms_html}</ul>"
            "<p style='font-size:13px'>Kindly review the request and provide the required access if appropriate.</p>"
            f"{review_section_html}"
            f"<p style='font-size:13px'>Thanks,<br/>{html.escape(sender_signoff)}</p>"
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
        sender_email: str | None = None,
        sender_name: str | None = None,
        delegated_access_token: str | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> AccessRequestEmailOutboxModel:
        """Persist email to outbox (idempotent) and attempt immediate bounded delivery."""
        existing = (
            (
                await db.execute(
                    select(AccessRequestEmailOutboxModel).where(
                        AccessRequestEmailOutboxModel.idempotency_key == idempotency_key
                    )
                )
            )
            .scalars()
            .first()
        )
        if existing is not None:
            return existing

        provider = force_provider or self.settings.email_provider
        subject, body_text, body_html = self.build_access_request_email(
            req,
            permission_labels,
            is_reminder=is_reminder,
            sender_display_name=sender_name,
        )
        outbox = AccessRequestEmailOutboxModel(
            id=uuid.uuid4(),
            request_id=req.id,
            idempotency_key=idempotency_key,
            sender_email=sender_email or req.sender_email or req.requester_email,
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

        await self._deliver_with_retries(
            db,
            outbox,
            delegated_access_token=delegated_access_token,
            http_transport=http_transport,
        )
        return outbox

    async def _deliver_with_retries(
        self,
        db: AsyncSession,
        outbox: AccessRequestEmailOutboxModel,
        *,
        delegated_access_token: str | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        max_attempts = max(1, min(self.settings.email_max_retries, 5))
        for attempt in range(1, max_attempts + 1):
            outbox.delivery_status = EmailDeliveryStatus.SENDING.value
            try:
                msg_id = await self._send_via_provider(
                    outbox,
                    delegated_access_token=delegated_access_token,
                    http_transport=http_transport,
                )
                final_status = (
                    EmailDeliveryStatus.MOCK_SIMULATED.value
                    if outbox.provider == "mock"
                    else EmailDeliveryStatus.ACCEPTED_BY_MAIL_SERVICE.value
                )
                outbox.delivery_status = final_status
                outbox.provider_message_id = msg_id
                outbox.sent_at = datetime.now(UTC)
                outbox.last_error = None
                db.add(
                    AccessRequestDeliveryAttemptModel(
                        id=uuid.uuid4(),
                        outbox_id=outbox.id,
                        attempt_number=attempt,
                        provider=outbox.provider,
                        status=final_status,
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
                        error_classification=getattr(exc, "code", type(exc).__name__),
                        error_message=safe_err,
                    )
                )
                is_retryable = getattr(exc, "retryable", True)
                if attempt < max_attempts and is_retryable:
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
                    return

    async def _send_via_provider(
        self,
        outbox: AccessRequestEmailOutboxModel,
        *,
        delegated_access_token: str | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> str:
        if outbox.provider == "mock":
            msg_id = f"mock-mail-{uuid.uuid4().hex[:12]}"
            _MOCK_CAPTURED_EMAILS.append(
                {
                    "outbox_id": str(outbox.id),
                    "request_id": str(outbox.request_id),
                    "sender_email": outbox.sender_email,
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
            return await self._send_graph_delegated(
                outbox,
                delegated_access_token=delegated_access_token,
                http_transport=http_transport,
            )

        raise ValueError(f"Unsupported email provider: {outbox.provider}")

    def _send_smtp_sync(self, outbox: AccessRequestEmailOutboxModel) -> str:
        msg = EmailMessage()
        msg["From"] = f"{self.settings.email_sender_name} <{self.settings.email_sender_address}>"
        msg["To"] = outbox.recipient_email
        msg["Subject"] = outbox.subject
        msg.set_content(outbox.body_text)
        msg.add_alternative(outbox.body_html, subtype="html")

        with smtplib.SMTP(
            self.settings.smtp_host or "", self.settings.smtp_port, timeout=15
        ) as server:
            if self.settings.smtp_use_tls:
                server.starttls()
            if self.settings.smtp_username and self.settings.smtp_password:
                server.login(
                    self.settings.smtp_username,
                    self.settings.smtp_password.get_secret_value(),
                )
            server.send_message(msg)
        return f"smtp-{uuid.uuid4().hex[:12]}"

    async def _send_graph_delegated(
        self,
        outbox: AccessRequestEmailOutboxModel,
        *,
        delegated_access_token: str | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> str:
        """Send email via Microsoft Graph /v1.0/me/sendMail using user's delegated token.

        Never substitutes a service principal token and never specifies an arbitrary From address.
        """
        if not delegated_access_token:
            raise GraphMailError(
                "MICROSOFT_NOT_CONNECTED",
                "Delegated Microsoft Graph access token is required to send via Graph.",
                retryable=False,
            )

        send_url = "https://graph.microsoft.com/v1.0/me/sendMail"
        try:
            async with httpx.AsyncClient(timeout=15.0, transport=http_transport) as client:
                mail_resp = await client.post(
                    send_url,
                    headers={"Authorization": f"Bearer {delegated_access_token}"},
                    json={
                        "message": {
                            "subject": outbox.subject,
                            "body": {"contentType": "HTML", "content": outbox.body_html},
                            "toRecipients": [{"emailAddress": {"address": outbox.recipient_email}}],
                        },
                        "saveToSentItems": True,
                    },
                )
        except httpx.TimeoutException:
            # Ambiguous transmission failure: do NOT auto-retry when Graph may have accepted it
            raise GraphMailError(
                "NETWORK_TIMEOUT",
                "Microsoft Graph request timed out; check Sent Items before retrying.",
                retryable=False,
            ) from None
        except httpx.HTTPError as exc:
            raise GraphMailError(
                "TLS_OR_NETWORK_ERROR",
                f"Microsoft Graph transport error: {type(exc).__name__}",
                retryable=False,
            ) from None

        if mail_resp.status_code == 202 or mail_resp.status_code == 200:
            req_id = mail_resp.headers.get("request-id") or uuid.uuid4().hex[:12]
            return f"graph-me-{req_id}"
        if mail_resp.status_code == 401:
            raise GraphMailError(
                "TOKEN_EXPIRED",
                "Microsoft Graph access token expired or was revoked. Please reconnect Microsoft Account.",
                retryable=False,
            )
        if mail_resp.status_code == 403:
            raise GraphMailError(
                "CONSENT_REQUIRED",
                "Microsoft Graph denied Mail.Send permission or mailbox access.",
                retryable=False,
            )
        if mail_resp.status_code == 429:
            raise GraphMailError(
                "THROTTLED",
                "Microsoft Graph rate limit reached (HTTP 429). Retry shortly.",
                retryable=True,
            )
        if mail_resp.status_code >= 500:
            raise GraphMailError(
                "MAILBOX_UNAVAILABLE",
                f"Microsoft Graph service error (HTTP {mail_resp.status_code}).",
                retryable=True,
            )
        raise GraphMailError(
            "GRAPH_SEND_FAILED",
            f"Microsoft Graph rejected sendMail (HTTP {mail_resp.status_code}).",
            retryable=False,
        )
