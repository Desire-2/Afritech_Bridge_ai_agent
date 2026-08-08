"""Email sending layer (spec §13): log-only (default) / Brevo / SMTP.

Brevo is the established AfriTech Bridge provider (BREVO_API_KEY in the
existing backends). SMTP fallback. Tracking uses provider message IDs plus
a tracking_id recorded in the DB; Brevo webhooks / inbound parsing are
accepted via the API layer.
"""
from __future__ import annotations

import logging
import smtplib
import uuid
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import httpx

from config import settings

logger = logging.getLogger("agent.email")


class EmailSender:
    def __init__(self) -> None:
        self.mode = settings.email_mode if settings.can_send_email else "log"
        if settings.outreach_dry_run and settings.email_mode != "log":
            logger.warning("OUTREACH_DRY_RUN=true -> forcing log mode; no email will be sent")

    @property
    def can_send(self) -> bool:
        return self.mode != "log"

    def send(self, *, to_email: str, subject: str, body: str,
             reply_to: str | None = None, tracking_id: str | None = None) -> tuple[bool, str, str]:
        """Returns (success, provider_message_id, error)."""
        tracking_id = tracking_id or uuid.uuid4().hex[:16]
        if self.mode == "log":
            logger.info("[LOG-MODE] Email to %s subject=%r tracking=%s\n%s",
                        to_email, subject, tracking_id, body[:400])
            return True, f"log-{tracking_id}", ""
        if self.mode == "brevo":
            return self._send_brevo(to_email, subject, body, reply_to, tracking_id)
        if self.mode == "smtp":
            return self._send_smtp(to_email, subject, body, reply_to)
        return False, "", "email mode not configured"

    # ------------------------------------------------------------------
    def _send_brevo(self, to_email: str, subject: str, body: str,
                    reply_to: str | None, tracking_id: str) -> tuple[bool, str, str]:
        if not settings.brevo_api_key:
            return False, "", "BREVO_API_KEY not set"
        url = "https://api.brevo.com/v3/smtp/email"
        headers = {"api-key": settings.brevo_api_key, "Content-Type": "application/json", "Accept": "application/json"}
        payload = {
            "sender": {"email": settings.brevo_sender_email or settings.email_from_email,
                       "name": settings.brevo_sender_name or settings.email_from_name},
            "to": [{"email": to_email}],
            "subject": subject,
            "htmlContent": _body_to_html(body),
            "textContent": body,
            "tags": ["ai-agent", tracking_id],
        }
        if reply_to:
            payload["replyTo"] = {"email": reply_to}
        try:
            with httpx.Client(timeout=30) as client:
                resp = client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
            data = resp.json()
            return True, str(data.get("messageId", "")), ""
        except Exception as exc:  # noqa: BLE001
            logger.exception("Brevo send failed")
            return False, "", str(exc)

    def _send_smtp(self, to_email: str, subject: str, body: str,
                   reply_to: str | None) -> tuple[bool, str, str]:
        if not settings.smtp_host or not settings.smtp_username:
            return False, "", "SMTP not configured"
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = f"{settings.email_from_name} <{settings.email_from_email}>"
        msg["To"] = to_email
        msg["Reply-To"] = reply_to or settings.email_from_email
        msg["List-Unsubscribe"] = f"<mailto:{settings.email_from_email}?subject=unsubscribe>"
        msg.attach(MIMEText(body, "plain", "utf-8"))
        msg.attach(MIMEText(_body_to_html(body), "html", "utf-8"))
        try:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30) as server:
                server.starttls()
                server.login(settings.smtp_username, settings.smtp_password)
                server.sendmail(settings.email_from_email, [to_email], msg.as_string())
            return True, uuid.uuid4().hex, ""
        except Exception as exc:  # noqa: BLE001
            logger.exception("SMTP send failed")
            return False, "", str(exc)


def _body_to_html(text: str) -> str:
    paragraphs = [f"<p>{line}</p>" for line in text.split("\n\n") if line.strip()]
    return f"<html><body style='font-family:Arial,sans-serif;font-size:14px;color:#222'>{''.join(paragraphs)}</body></html>"


email_sender = EmailSender()
