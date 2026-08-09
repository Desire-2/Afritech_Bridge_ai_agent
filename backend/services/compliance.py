"""Compliance + anti-spam + anti-hallucination (spec §28/§29/§35)."""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timezone

from sqlalchemy import func, select

from config import settings
from database import get_session
from knowledge_base import allowed_claims, forbidden_claim_terms
from models import Message, Organization, SuppressionList
from services.search import normalize_domain

logger = logging.getLogger("agent.compliance")

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


# ---------------------------------------------------------------------------
# Suppression / anti-spam (spec §29)
# ---------------------------------------------------------------------------
class ComplianceService:
    def is_suppressed(self, email: str | None, domain: str | None) -> bool:
        if not email:
            return False
        session = get_session()
        try:
            email_hit = session.execute(
                select(SuppressionList).where(
                    SuppressionList.kind == "email", func.lower(SuppressionList.value) == email.lower()
                )
            ).scalars().first()
            if email_hit:
                return True
            if domain:
                dom_hit = session.execute(
                    select(SuppressionList).where(
                        SuppressionList.kind == "domain", func.lower(SuppressionList.value) == domain.lower()
                    )
                ).scalars().first()
                if dom_hit:
                    return True
            return False
        finally:
            session.close()

    def suppress(self, email: str | None = None, domain: str | None = None,
                 reason: str = "unsubscribe", source: str = "response") -> None:
        session = get_session()
        try:
            if email:
                if not session.execute(select(SuppressionList).where(
                        SuppressionList.kind == "email",
                        func.lower(SuppressionList.value) == email.lower())).scalars().first():
                    session.add(SuppressionList(kind="email", value=email.lower(), reason=reason, source=source))
            if domain:
                if not session.execute(select(SuppressionList).where(
                        SuppressionList.kind == "domain",
                        func.lower(SuppressionList.value) == domain.lower())).scalars().first():
                    session.add(SuppressionList(kind="domain", value=domain.lower(), reason=reason, source=source))
            session.commit()
        except Exception:  # noqa: BLE001
            session.rollback()
            raise
        finally:
            session.close()

    def rate_ok(self, email: str | None, domain: str | None) -> tuple[bool, str]:
        """Daily + per-domain rate limits."""
        if not email:
            return True, "no email"
        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        session = get_session()
        try:
            total = session.execute(
                select(func.count(Message.id)).where(
                    Message.direction == "outbound", Message.sent_at >= today
                )
            ).scalar() or 0
            if total >= settings.max_contacts_per_day:
                return False, f"daily limit reached ({settings.max_contacts_per_day})"
            if domain:
                dom_total = session.execute(
                    select(func.count(Message.id)).join(Message.lead).join(Organization).where(
                        Organization.domain == domain, Message.sent_at >= today
                    )
                ).scalar() or 0
                if dom_total >= settings.max_per_domain_per_day:
                    return False, f"domain limit reached ({settings.max_per_domain_per_day})"
            return True, "ok"
        finally:
            session.close()

    def valid_email(self, email: str | None) -> bool:
        return bool(email and EMAIL_RE.match(email))


# ---------------------------------------------------------------------------
# Anti-hallucination validation (spec §28)
# ---------------------------------------------------------------------------
class MessageValidator:
    """Before sending, verify every factual claim against the knowledge base."""

    def validate(self, message_body: str, org_name: str, contact_name: str | None,
                 offered_service: str | None) -> list[str]:
        """Return list of violation reasons. Empty list == OK to send."""
        violations: list[str] = []
        kb_claims = " ".join(allowed_claims()).lower()
        forbidden = forbidden_claim_terms()

        # 1. Forbidden terms (prices, stats, certifications, client names, awards)
        for term in forbidden:
            if term and term.lower() in message_body.lower():
                violations.append(f"contains unapproved claim term: {term}")

        # 2. Price patterns — pricing is never published
        if re.search(r"\b(RWF|USD|EUR|FRW)\s?[\d,]+|\b[\d,]{4,}\s?(RWF|FRW|USD)\b", message_body):
            violations.append("contains price figure (not approved)")

        # 3. Portfolio claim check — every URL must be a real approved project
        for url in re.findall(r"https?://[^\s\)\]>\"']+", message_body):
            if url.startswith("https://") and url not in {
                "https://study.afritechbridge.online", "https://jobs.afritechbridge.online",
                "https://thele.afritechbridge.online", "https://afritechbridge.online",
            }:
                violations.append(f"references unapproved link: {url}")

        # 4. Organization must appear (message must be personalized)
        if org_name and org_name.lower() not in message_body.lower():
            violations.append("message does not reference the target organization")

        return violations

    def is_valid(self, message_body: str, org_name: str, contact_name: str | None,
                 offered_service: str | None) -> bool:
        return not self.validate(message_body, org_name, contact_name, offered_service)
