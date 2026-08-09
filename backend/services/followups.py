"""Follow-up automation (spec §14): value-add follow-ups with a hard stop."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import select

from config import settings
from database import get_session
from models import (  # noqa: F401
    Contact, Conversation, FollowUp, Lead, Message, TimelineEvent,
)
from services.ai_client import RateLimitError, ai_client
from services.email import email_sender

logger = logging.getLogger("agent.followups")


class FollowUpAgent:
    def process_due(self) -> dict:
        """Execute all due follow-ups. Never exceeds max_followups per conversation."""
        stats = {"executed": 0, "skipped": 0, "cancelled": 0}
        session = get_session()
        try:
            now = datetime.now(timezone.utc)
            due = session.execute(
                select(FollowUp).where(
                    FollowUp.status == "SCHEDULED", FollowUp.due_at <= now
                ).order_by(FollowUp.due_at)
            ).scalars().all()
            for fu in due:
                conv = session.get(Conversation, fu.conversation_id) if fu.conversation_id else None
                lead = session.get(Lead, fu.lead_id) if fu.lead_id else None
                # Hard stops
                if conv and conv.status in ("CLOSED",):
                    fu.status = "CANCELLED"
                    stats["cancelled"] += 1
                    continue
                if lead and lead.stage in ("WON", "LOST"):
                    fu.status = "CANCELLED"
                    stats["cancelled"] += 1
                    continue
                if lead and lead.stage not in ("CONTACTED", "ENGAGED"):
                    fu.status = "CANCELLED"
                    stats["skipped"] += 1
                    continue
                if fu.sequence_number > settings.max_followups:
                    fu.status = "CANCELLED"
                    stats["cancelled"] += 1
                    continue

                contact = session.get(Contact, conv.contact_id) if conv and conv.contact_id else None
                if not contact or not contact.email:
                    fu.status = "CANCELLED"
                    stats["skipped"] += 1
                    continue

                # context-aware delay (spec §34): a nurture-budget follow-up was
                # scheduled for the stated budget period; honor it, never skip early
                if fu.context == "nurture-budget" and fu.due_at > now:
                    continue

                body = self._compose_followup(lead, fu, contact)
                success, _, error = email_sender.send(
                    to_email=contact.email,
                    subject=f"Re: {conv.subject or 'Our previous message'}",
                    body=body,
                )
                if success:
                    fu.status = "SENT"
                    fu.executed_at = now
                    msg = Message(lead_id=lead.id if lead else None, contact_id=contact.id,
                                  channel="email", direction="outbound",
                                  subject=f"Re: {conv.subject or 'Our previous message'}",
                                  body=body, status="SENT", sent_at=now, delivered_at=now)
                    session.add(msg)
                    fu.message_id = msg.id
                    if lead:
                        session.add(TimelineEvent(lead_id=lead.id, event_type="FOLLOWUP_SENT",
                                                  detail=f"Follow-up #{fu.sequence_number} sent"))
                    if conv:
                        conv.last_message_at = now
                    stats["executed"] += 1
                else:
                    fu.status = "SCHEDULED"
                    logger.warning("Follow-up send failed: %s", error)
            session.commit()
        except RateLimitError:
            session.rollback()
            raise  # must reach _run_tracked so the retry gets scheduled
        except Exception:  # noqa: BLE001
            session.rollback()
            logger.exception("Follow-up processing failed")
        finally:
            session.close()
        return stats

    def _compose_followup(self, lead, fu, contact) -> str:
        org_name = lead.organization.name if lead and lead.organization else "your organization"
        if fu.strategy == "final-polish" or fu.sequence_number >= settings.max_followups:
            return (
                f"Hello {contact.full_name or 'there'},\n\n"
                f"I wanted to check in one final time regarding {org_name}. If now isn't "
                "the right time, no problem at all — just let us know and we won't contact "
                "you again about this.\n\n"
                "If it is useful, we would still be glad to have a short conversation. "
                "Simply reply to this email (or reply with 'unsubscribe' to stop future messages).\n\n"
                "Best regards,\nAfriTech Bridge"
            )
        system = (
            "Write a short, polite B2B follow-up email (max 80 words) that adds value — "
            "for example a relevant observation or a concrete resource — rather than "
            "just asking 'did you see my email?'. Never invent facts or prices. End with "
            "one soft call to action and an opt-out sentence. Return ONLY JSON {\"body\": \"...\"}."
        )
        user = (
            f"Recipient: {contact.full_name or 'unknown'} at {org_name}\n"
            f"This is follow-up #{fu.sequence_number} of {settings.max_followups}."
        )
        data = ai_client.complete_json(system, user, cheap=False, temperature=0.5)
        body = data.get("body") or ""
        if not any(w in body for w in ["unsubscribe", "stop future", "opt out", "no longer"]):
            body += "\n\n(Reply to this email to stop future messages.)"
        return body
