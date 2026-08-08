"""Conversation + response-understanding agent (spec §15/§16).

Incoming replies are classified (natural-language aware via AI, keyword
fallback offline) and positive responses continue the conversation:
answer basic questions, collect requirements, propose next steps, schedule
meetings, or prepare proposals — all from the approved knowledge base.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import select

from config import settings
from database import get_session
from knowledge_base import get_company, get_kb, get_portfolio
from models import (  # noqa: F401
    Conversation, FollowUp, Lead, Meeting, Message, Proposal, Response,
    TimelineEvent,
)
from services.ai_client import ai_client

logger = logging.getLogger("agent.conversation")

POSITIVE_RESPONSES = {
    "POSITIVE", "INTERESTED", "REQUEST_FOR_INFORMATION", "REQUEST_FOR_PROPOSAL",
    "MEETING_REQUEST", "PRICE_REQUEST", "NEGOTIATION", "REFERRAL",
}


class ConversationAgent:
    @staticmethod
    def _timeline(session, lead, event_type: str, detail: str) -> None:
        if lead is None:
            return
        session.add(TimelineEvent(lead_id=lead.id, event_type=event_type, detail=detail))

    def classify(self, raw_text: str) -> dict:
        """Classify an inbound reply (spec §15)."""
        system = (
            "You classify B2B outreach reply emails. Return ONLY JSON "
            '{"classification": "<CLASS>", "confidence": 0-1, "summary": "..."} where '
            "CLASS is one of: POSITIVE, INTERESTED, REQUEST_FOR_INFORMATION, "
            "REQUEST_FOR_PROPOSAL, MEETING_REQUEST, PRICE_REQUEST, NEGOTIATION, NOT_NOW, "
            "NOT_INTERESTED, REFERRAL, OUT_OF_OFFICE, UNSUBSCRIBE, WRONG_CONTACT, SPAM, OTHER."
        )
        data = ai_client.complete_json(system, f"Reply text:\n{raw_text}", cheap=True, temperature=0.1)
        classification = data.get("classification", "OTHER")
        if classification not in {c for c in POSITIVE_RESPONSES} | {
            "NOT_NOW", "NOT_INTERESTED", "OUT_OF_OFFICE", "UNSUBSCRIBE",
            "WRONG_CONTACT", "SPAM", "OTHER",
        }:
            classification = "OTHER"
        return {"classification": classification,
                "confidence": float(data.get("confidence", 0.5)),
                "summary": data.get("summary", "")}

    def process_inbound(self, *, lead_id: int | None, conversation_id: int | None,
                        contact_email: str | None, raw_text: str) -> dict:
        """Handle an inbound message end-to-end."""
        session = get_session()
        try:
            classification_data = self.classify(raw_text)
            classification = classification_data["classification"]
            conv = session.get(Conversation, conversation_id) if conversation_id else None
            lead = session.get(Lead, lead_id) if lead_id else None

            # Unsubscribe handling is immediate and absolute
            if classification == "UNSUBSCRIBE":
                from services.compliance import ComplianceService
                ComplianceService().suppress(email=contact_email, reason="unsubscribe", source="email")
                if conv:
                    conv.status = "CLOSED"
                self._timeline(session, lead, "UNSUBSCRIBED", "Contact unsubscribed; suppressed")
                session.commit()
                return {"classification": "UNSUBSCRIBE", "action": "suppressed", "reply": None}

            response = Response(
                conversation_id=conv.id if conv else None,
                lead_id=lead.id if lead else None,
                raw_text=raw_text,
                classification=classification,
                confidence=classification_data["confidence"],
                action_taken=classification,
            )
            session.add(response)

            if conv:
                conv.last_message_at = datetime.now(timezone.utc)
                conv.status = "ACTIVE" if classification in POSITIVE_RESPONSES else "OPEN"
                # cancel pending follow-ups when the prospect replied
                for fu in session.execute(select(FollowUp).where(
                        FollowUp.conversation_id == conv.id, FollowUp.status == "SCHEDULED")
                ).scalars():
                    fu.status = "CANCELLED"

            reply = None
            action = classification
            if classification in POSITIVE_RESPONSES:
                reply = self._compose_reply(lead, classification, raw_text)
                action += " -> replied, conversation continued"
                if classification == "MEETING_REQUEST" and lead:
                    session.add(Meeting(lead_id=lead.id, contact_id=conv.contact_id if conv else None,
                                        status="REQUESTED", requested_at=datetime.now(timezone.utc)))
                    self._timeline(session, lead, "MEETING_REQUESTED", "Meeting requested by prospect")
            elif classification == "OUT_OF_OFFICE":
                action = "out of office — reschedule follow-up"
            elif classification == "NOT_NOW":
                action = "paused — no immediate action"
            elif classification == "NOT_INTERESTED":
                action = "closed politely — no further outreach"
                if conv:
                    conv.status = "CLOSED"
            elif classification == "WRONG_CONTACT":
                action = "ask for correct contact (manual review recommended)"
            elif classification == "SPAM":
                action = "ignored"

            if lead:
                if classification in POSITIVE_RESPONSES:
                    lead.stage = "ENGAGED"
                elif classification in ("NOT_INTERESTED",):
                    lead.stage = "LOST"
                self._timeline(session, lead, "REPLY",
                               f"Reply classified as {classification} ({classification_data['confidence']:.0%})")

            if reply:
                self._timeline(session, lead, "AUTO_REPLY", "Automatic response sent to prospect")

            session.commit()
            return {"classification": classification, "confidence": classification_data["confidence"],
                    "action": action, "reply": reply}
        except Exception:  # noqa: BLE001
            session.rollback()
            logger.exception("Failed to process inbound message")
            return {"classification": "OTHER", "action": "error", "reply": None}
        finally:
            session.close()

    # ------------------------------------------------------------------
    def _compose_reply(self, lead, classification: str, raw_text: str) -> str | None:
        kb = get_kb()
        company = get_company()
        system = (
            "You are a professional B2B assistant for AfriTech Bridge (Rwanda tech & "
            "skills company). Continue the conversation helpfully. Rules: (1) answer "
            "from the approved information below only; (2) never invent prices, "
            "statistics, clients, certifications, or partnerships; if asked for pricing "
            "say AfriTech Bridge provides pricing after a short discovery call; "
            "(3) propose one clear next step (a 20-minute call or reply with details); "
            "(4) be concise (<120 words). Return ONLY JSON {\"reply\": \"...\"}."
        )
        user = (
            f"Prospect asked/replied: {raw_text[:800]}\n"
            f"Classification: {classification}\n"
            f"Approved info: {company.get('about', '')}\n"
            f"Portfolio: {[p['name'] for p in get_portfolio()]}"
        )
        data = ai_client.complete_json(system, user, cheap=False, temperature=0.5)
        return data.get("reply") or (
            "Thank you for your reply. We would be glad to schedule a short call to "
            "discuss how AfriTech Bridge can support you. Would a 20-minute call this "
            "week work for you? (Reply to this email to stop future messages.)"
        )
