"""Outreach orchestration (spec §13/§28/§47).

Pipeline per lead: generate personalized message -> validate (anti-hallucination
+ compliance) -> queue -> send -> record -> schedule follow-up.
Messages that fail validation go to the EXCEPTION queue, never sent.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from config import settings
from database import get_session
from models import (  # noqa: F401
    Contact, Conversation, FollowUp, Lead, Message, Organization,
    OutreachCampaign, ResearchReport, Response, TimelineEvent,
)
from services.ai_client import RateLimitError
from services.compliance import ComplianceService, MessageValidator
from services.contact_verification import pick_best_contact
from services.email import email_sender
from services.personalization import build_outreach_email

logger = logging.getLogger("agent.outreach")


class OutreachAgent:
    def __init__(self) -> None:
        self.compliance = ComplianceService()
        self.validator = MessageValidator()

    def prepare_campaign(self, name: str, purpose: str, lead_ids: list[int]) -> int:
        """Create a campaign and queue messages for qualifying leads."""
        session = get_session()
        try:
            campaign = OutreachCampaign(name=name, purpose=purpose, channel="email",
                                        status="RUNNING", target_lead_count=len(lead_ids))
            session.add(campaign)
            session.flush()
            queued = 0
            for lead_id in lead_ids:
                lead = session.get(Lead, lead_id)
                if not lead or lead.stage in ("CONTACTED", "ENGAGED", "MEETING", "PROPOSAL", "WON", "LOST"):
                    continue
                contact = self._pick_contact(session, lead)
                if not contact or not contact.email:
                    self._timeline(session, lead, "SKIPPED", "No verified contact email for outreach")
                    continue
                ok, reason = self.compliance.rate_ok(contact.email, lead.organization.domain if lead.organization else None)
                if not ok:
                    logger.info("Rate limit: %s (lead %s)", reason, lead.id)
                    continue
                msg = self._generate_and_validate(session, campaign, lead, contact)
                if msg and msg.status == "QUEUED":
                    queued += 1
            session.commit()
            return queued
        except RateLimitError:
            session.rollback()
            raise  # must reach _run_tracked so the retry gets scheduled
        except Exception:  # noqa: BLE001
            session.rollback()
            logger.exception("Campaign preparation failed")
            return 0
        finally:
            session.close()

    def send_queued(self, limit: int | None = None) -> dict:
        """Send all QUEUED messages (respecting limits). Returns stats."""
        stats = {"sent": 0, "failed": 0, "exceptions": 0, "skipped": 0}
        session = get_session()
        try:
            msgs = session.execute(
                select(Message).where(Message.status == "QUEUED").order_by(Message.created_at)
            ).scalars().all()
            sent_today = 0
            for msg in msgs[: (limit or 1000)]:
                lead = session.get(Lead, msg.lead_id) if msg.lead_id else None
                contact = session.get(Contact, msg.contact_id) if msg.contact_id else None
                if not contact or not contact.email:
                    msg.status = "EXCEPTION"
                    msg.error = "no contact email"
                    stats["exceptions"] += 1
                    continue
                if contact.is_opted_out or self.compliance.is_suppressed(contact.email, lead.organization.domain if lead else None):
                    msg.status = "EXCEPTION"
                    msg.error = "suppressed contact"
                    self._timeline(session, lead, "SKIPPED", "Suppressed contact — not sent") if lead else None
                    stats["skipped"] += 1
                    continue
                ok, _ = self.compliance.rate_ok(contact.email, lead.organization.domain if lead else None)
                if not ok:
                    msg.status = "QUEUED"  # retry later today
                    continue
                if sent_today >= settings.max_contacts_per_day:
                    logger.info("Daily outreach limit reached; %d messages left queued", len(msgs) - stats["sent"])
                    break
                success, provider_id, error = email_sender.send(
                    to_email=contact.email, subject=msg.subject or "", body=msg.body or "",
                    tracking_id=msg.tracking_id,
                )
                now = datetime.now(timezone.utc)
                if success:
                    msg.status = "SENT"
                    msg.provider_message_id = provider_id
                    msg.sent_at = now
                    msg.delivered_at = now
                    sent_today += 1
                    stats["sent"] += 1
                    if lead:
                        lead.stage = "CONTACTED"
                        self._timeline(session, lead, "EMAIL_SENT",
                                       f"Outreach sent to {contact.email} ({msg.subject})")
                    if msg.campaign_id:
                        campaign = session.get(OutreachCampaign, msg.campaign_id)
                        if campaign:
                            campaign.sent_count += 1
                    self._ensure_conversation(session, lead, contact, msg)
                    self._schedule_followup(session, lead, contact, msg, sequence=1)
                else:
                    msg.status = "FAILED"
                    msg.error = error
                    stats["failed"] += 1
            session.commit()
        except Exception:  # noqa: BLE001
            session.rollback()
            logger.exception("Sending queued messages failed")
        finally:
            session.close()
        return stats

    # ------------------------------------------------------------------
    def _generate_and_validate(self, session, campaign, lead, contact) -> Message | None:
        lead = session.merge(lead)
        org = lead.organization
        # Load the deep-research §9 profile so messages are truly personalized
        profile = None
        if lead.research_report_id:
            report = session.get(ResearchReport, lead.research_report_id)
            if report and isinstance(report.profile, dict):
                profile = report.profile
        if not profile:
            profile = {"organization": org.name, "evidence": org.evidence or []}
        email_data = build_outreach_email(
            profile,
            org.name, contact.full_name, lead.service_offer or "consulting",
            contact.role,
        )
        body = email_data["body"]
        violations = self.validator.validate(body, org.name, contact.full_name, lead.service_offer)
        msg = Message(
            campaign_id=campaign.id, lead_id=lead.id, contact_id=contact.id,
            channel="email", direction="outbound", subject=email_data["subject"],
            body=body, tracking_id=uuid.uuid4().hex[:16],
        )
        if violations:
            msg.status = "EXCEPTION"
            msg.error = "Validation failed: " + "; ".join(violations)
            self._timeline(session, lead, "VALIDATION_FAILED", msg.error)
        else:
            msg.status = "QUEUED"
            self._timeline(session, lead, "MESSAGE_READY", "Personalized message validated and queued")
        session.add(msg)
        return msg

    @staticmethod
    def _pick_contact(session, lead) -> Contact | None:
        """Role-aware contact selection (spec §12): the best contact for the
        opportunity, not simply the first person found."""
        if lead.decision_maker_id:
            dm = session.get(Contact, lead.decision_maker_id)
            if dm and dm.email and not dm.is_opted_out:
                return dm
        contacts = session.execute(
            select(Contact).where(Contact.organization_id == lead.organization_id)
        ).scalars().all()
        contact_dicts = [{
            "id": c.id, "full_name": c.full_name, "email": c.email,
            "role": c.role or c.role_type, "is_opted_out": c.is_opted_out,
            "is_primary": c.is_primary,
            "verification_state": c.verification_state or "FORMAT_VALID",
        } for c in contacts]
        best = pick_best_contact(contact_dicts, lead.service_offer or "consulting")
        if best:
            return session.get(Contact, best["id"])
        return None

    @staticmethod
    def _timeline(session, lead, event_type: str, detail: str) -> None:
        if lead is None:
            return
        session.add(TimelineEvent(lead_id=lead.id, event_type=event_type, detail=detail))

    @staticmethod
    def _ensure_conversation(session, lead, contact, msg) -> Conversation:
        existing = session.execute(
            select(Conversation).where(
                Conversation.lead_id == lead.id, Conversation.contact_id == contact.id,
                Conversation.channel == "email",
            )
        ).scalars().first()
        now = datetime.now(timezone.utc)
        if existing:
            existing.last_message_at = now
            existing.status = "OPEN"
            return existing
        conv = Conversation(lead_id=lead.id, contact_id=contact.id, channel="email",
                            subject=msg.subject, status="OPEN", last_message_at=now)
        session.add(conv)
        session.flush()
        return conv

    def _schedule_followup(self, session, lead, contact, msg, sequence: int = 1) -> None:
        if sequence > settings.max_followups:
            return
        conv = self._ensure_conversation(session, lead, contact, msg)
        days = settings.followup_days[min(sequence - 1, len(settings.followup_days) - 1)]
        due = datetime.now(timezone.utc) + timedelta(days=days)
        fu = FollowUp(conversation_id=conv.id, lead_id=lead.id, sequence_number=sequence,
                      due_at=due, status="SCHEDULED",
                      strategy="value-add" if sequence < settings.max_followups else "final-polish")
        session.add(fu)
        self._timeline(session, lead, "FOLLOWUP_SCHEDULED",
                       f"Follow-up #{sequence} scheduled for {due.isoformat()}")
