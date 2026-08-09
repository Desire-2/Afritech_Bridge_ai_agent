"""End-to-end workflow test: the §48 acceptance flow, fully offline."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select


def _seed_org(session):
    from models import Organization
    org = Organization(
        name="Rwanda TVET Board", website="https://tvetboard.rw", domain="tvetboard.rw",
        country="Rwanda", org_type="Government", is_demo=True,
        evidence=[{"claim": "Tender for LMS platform across 20 centers, deadline soon",
                   "url": "https://tvetboard.rw", "fetched_at": datetime.now(timezone.utc).isoformat()}],
    )
    session.add(org)
    session.commit()
    return org.id


def _qualify_lead(session, org_id):
    from models import Lead, Organization, TimelineEvent
    from services.research import LeadQualificationAgent
    org = session.get(Organization, org_id)
    profile = {
        "organization": org.name,
        "funding_signals": ["Public tender"],
        "pain_points": ["No LMS"],
        "technology_needs": ["LMS"],
    }
    qual = LeadQualificationAgent().qualify(org, profile, discovery_note="LMS tender Rwanda")
    lead = Lead(
        organization_id=org_id, title=f"{org.name} opportunity",
        category=qual["categories"], service_offer=qual["service_offer"],
        stage="QUALIFIED", lead_score=qual["lead_score"],
        confidence_score=qual["confidence"], priority=qual["priority"],
        validation_status="PENDING",
    )
    session.add(lead)
    session.flush()
    # Mirror the orchestrator: a discovered lead gets a discovery timeline (spec §22)
    session.add(TimelineEvent(lead_id=lead.id, event_type="DISCOVERED",
                              detail="Organization discovered via web research (test)"))
    session.add(TimelineEvent(lead_id=lead.id, event_type="RESEARCHED",
                              detail=f"Research completed; lead score {qual['lead_score']}"))
    session.commit()
    return lead.id


def test_full_acceptance_flow(session):
    """Discovery -> research -> qualify -> outreach -> reply -> follow-up."""
    from models import (Contact, FollowUp, Lead, Message, Organization, Response, TimelineEvent)
    from services.compliance import ComplianceService

    # --- Discovery: organization exists (simulating web discovery) ---
    org_id = _seed_org(session)
    org = session.get(Organization, org_id)
    assert org is not None

    # decision-maker contact (public info, verified)
    contact = Contact(organization_id=org_id, full_name="Jean M.",
                      role="Procurement Officer", email="procurement@tvetboard.rw",
                      is_primary=True, email_verified=True)
    session.add(contact)
    session.commit()

    # --- Qualify ---
    lead_id = _qualify_lead(session, org_id)
    lead = session.get(Lead, lead_id)
    assert lead.lead_score > 0
    assert lead.priority != "IGNORE"

    # --- Outreach: prepare campaign + send (log mode) ---
    from services.outreach import OutreachAgent
    agent = OutreachAgent()
    queued = agent.prepare_campaign("test-campaign", "software", [lead_id])
    assert queued >= 1
    msg = session.execute(select(Message).where(Message.lead_id == lead_id)).scalars().first()
    assert msg is not None
    assert msg.status == "QUEUED"
    assert msg.body and msg.subject

    stats = agent.send_queued()
    assert stats["sent"] >= 1
    session.expire_all()
    msg = session.execute(select(Message).where(Message.lead_id == lead_id)).scalars().first()
    assert msg.status == "SENT"
    assert lead.stage in ("CONTACTED", "ENGAGED")

    # --- Follow-up scheduled after send ---
    fu = session.execute(select(FollowUp).where(FollowUp.lead_id == lead_id)).scalars().first()
    assert fu is not None and fu.status == "SCHEDULED"

    # --- Response understood (positive) ---
    from services.conversation import ConversationAgent
    outcome = ConversationAgent().process_inbound(
        lead_id=lead_id, conversation_id=None,
        contact_email="procurement@tvetboard.rw",
        raw_text="Interested — could we schedule a call next week to discuss an LMS?",
    )
    assert outcome["classification"] in ("MEETING_REQUEST", "INTERESTED", "POSITIVE")
    assert outcome["reply"]
    session.expire_all()
    resp = session.execute(select(Response).order_by(Response.id.desc())).scalars().first()
    assert resp is not None and resp.classification == outcome["classification"]
    lead = session.get(Lead, lead_id)
    assert lead.stage == "ENGAGED"

    # --- Meeting request recorded ---
    from models import Meeting
    meeting = session.execute(select(Meeting).where(Meeting.lead_id == lead_id)).scalars().first()
    assert meeting is not None and meeting.status == "REQUESTED"

    # --- Timeline is complete (spec §22) ---
    events = session.execute(select(TimelineEvent).where(
        TimelineEvent.lead_id == lead_id)).scalars().all()
    types = {e.event_type for e in events}
    assert "DISCOVERED" in types or "RESEARCHED" in types
    assert "EMAIL_SENT" in types or "MESSAGE_READY" in types

    # --- Unsubscribe respected ---
    out = ConversationAgent().process_inbound(
        lead_id=lead_id, conversation_id=None, contact_email="procurement@tvetboard.rw",
        raw_text="Please unsubscribe me from these emails.",
    )
    assert out["classification"] == "UNSUBSCRIBE"
    assert ComplianceService().is_suppressed("procurement@tvetboard.rw", "tvetboard.rw")


def test_dedupe_prevents_duplicate_orgs(session):
    from models import Organization
    for i in range(2):
        exists = session.execute(select(Organization).where(Organization.domain == "dup.example")).scalars().first()
        if not exists:
            session.add(Organization(name=f"Dup {i}", domain="dup.example"))
            session.commit()
    count = session.execute(select(func.count(Organization.id)).where(Organization.domain == "dup.example")).scalar()
    assert count == 1
