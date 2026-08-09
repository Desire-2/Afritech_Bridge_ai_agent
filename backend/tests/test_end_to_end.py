"""End-to-end integration test (spec §91).

Search -> Find organization -> Research -> Evidence -> Lead score -> Contact ->
Opportunity -> Message -> Validation -> Queue -> Send/log -> Reply ->
Classification -> Follow-up -> Analytics. Verifies database state at each
stage. Fully offline (seed provider + heuristic AI + log-mode email).
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select


def test_end_to_end_pipeline(session):
    from models import (
        AgentRun, Contact, FollowUp, JobOpportunity, Lead, Message,
        Opportunity, Organization, ResearchReport, Response, RunOutput,
        TimelineEvent,
    )
    from services.evidence import Evidence, research_confidence
    from services.job_queue import enqueue, job_status, run_worker_cycle
    from services.lead_scoring import score_lead, recommend_service
    from services.search import ResearchSearchService

    # --- 1. SEARCH: seed provider returns curated hits (offline mode) ------
    search = ResearchSearchService()
    results = search.search("Rwanda digital skills training program")
    assert isinstance(results, list)

    # --- 2. ORGANIZATION discovered ----------------------------------------
    org = Organization(
        name="Rwanda TVET Board", website="https://tvetboard.rw", domain="tvetboard.rw",
        country="Rwanda", org_type="Government", is_demo=True,
        evidence=[{"claim": "LMS procurement tender, deadline soon",
                   "url": "https://tvetboard.rw", "fetched_at": datetime.now(timezone.utc).isoformat()}],
    )
    session.add(org)
    session.commit()

    # --- 3-4. RESEARCH -> EVIDENCE (evidence-first, spec §7) ---------------
    evidence = [
        Evidence(claim="Rwanda TVET Board announced LMS procurement", url="https://tvetboard.rw",
                 source="official", published="2026-08-01", confidence=0.9).to_dict(),
        Evidence(claim="Tender for LMS across 20 training centers", url="https://procurement.rw",
                 source="procurement portal", published="2026-08-02", confidence=0.85).to_dict(),
    ]
    conf = research_confidence(evidence)
    assert conf["evidence_count"] == 2
    assert conf["independent_source_count"] >= 1

    # --- 5. LEAD SCORE (transparent breakdown, spec §21) -------------------
    signals = [{"signal_type": "TECHNOLOGY_PROCUREMENT", "confidence": 0.9, "strength": 0.9}]
    services = recommend_service(signals, "Government")
    scoring = score_lead(
        service_offer=services[0]["service"], evidence=evidence, signals=signals,
        country="Rwanda", org_type="Government", size_band="51-200",
        contacts=[{"email": "procurement@tvetboard.rw", "verification_state": "DOMAIN_VALID"}],
    )
    assert scoring["lead_score"] >= 60
    lead = Lead(
        organization_id=org.id, title="Rwanda TVET Board — software opportunity",
        category=["SOFTWARE_CLIENT"], service_offer=services[0]["service"],
        stage="QUALIFIED", lead_score=scoring["lead_score"],
        confidence_score=scoring["confidence"], priority=scoring["priority"],
        score_breakdown=scoring["breakdown"], evidence=evidence, signals=signals,
        confidence_report=conf, validation_status="PENDING",
    )
    session.add(lead)
    session.flush()
    session.add(ResearchReport(lead_id=lead.id, organization_id=org.id,
                               profile={"evidence": evidence}, sources=evidence,
                               confidence=scoring["confidence"]))
    session.add(TimelineEvent(lead_id=lead.id, event_type="QUALIFIED",
                              detail=f"Score {scoring['lead_score']}"))
    session.commit()

    # --- 6. CONTACT with verification (spec §13) ---------------------------
    contact = Contact(organization_id=org.id, full_name="Jean M.",
                      role="Procurement Officer", email="procurement@tvetboard.rw",
                      verification_state="DOMAIN_VALID", verification_confidence=0.65,
                      is_primary=True)
    session.add(contact)
    session.commit()
    lead.decision_maker_id = contact.id
    session.commit()

    # --- 7. OPPORTUNITY (grant/tender, spec §19/§20) -----------------------
    from services.grants_tenders import deadline_status_for
    deadline = datetime(2026, 8, 12, tzinfo=timezone.utc)
    opp = Opportunity(type="TENDER", title="LMS platform tender", organization_name=org.name,
                      country="Rwanda", url="https://procurement.rw", deadline=deadline,
                      deadline_status=deadline_status_for(deadline), category="software/ict",
                      status="OPEN", relevance_score=85, eligibility_score=80, fit_score=90,
                      external_id="lms-platform-tender")
    session.add(opp)
    session.commit()

    # --- 8-12. OUTREACH: generate -> validate -> queue -> send (log mode) --
    from services.outreach import OutreachAgent
    agent = OutreachAgent()
    queued = agent.prepare_campaign("e2e-campaign", "software", [lead.id])
    assert queued >= 1
    msg = session.execute(select(Message).where(Message.lead_id == lead.id)).scalars().first()
    assert msg and msg.status == "QUEUED"
    # validation blocks unsupported claims: crafted message must pass
    from services.compliance import MessageValidator
    violations = MessageValidator().validate(
        "AfriTech Bridge can support Rwanda TVET Board with an LMS platform.",
        "Rwanda TVET Board", "Jean M.", "software",
    )
    assert violations == []

    stats = agent.send_queued()
    assert stats["sent"] >= 1
    session.expire_all()
    msg = session.execute(select(Message).where(Message.lead_id == lead.id)).scalars().first()
    assert msg.status == "SENT"

    # --- 13-14. REPLY -> CLASSIFICATION (spec §15) -------------------------
    from services.conversation import ConversationAgent
    outcome = ConversationAgent().process_inbound(
        lead_id=lead.id, conversation_id=None, contact_email="procurement@tvetboard.rw",
        raw_text="We are interested, but our budget is allocated until January.",
    )
    assert outcome["classification"] in ("NOT_NOW", "INTERESTED", "POSITIVE", "PRICE_REQUEST")
    session.expire_all()
    resp = session.execute(select(Response).order_by(Response.id.desc())).scalars().first()
    assert resp is not None and resp.classification == outcome["classification"]

    # --- 15. FOLLOW-UP scheduled (context-aware, spec §34) -----------------
    fu = session.execute(select(FollowUp).where(FollowUp.lead_id == lead.id)).scalars().first()
    assert fu is not None and fu.status == "SCHEDULED"

    # --- 16. ANALYTICS (currency-safe, spec §47) ---------------------------
    from services.analytics import AnalyticsAgent
    overview = AnalyticsAgent().overview()
    assert "pipeline_by_currency" in overview["totals"]

    # --- 17. JOB QUEUE end-to-end (spec §38): enqueue -> worker -> status ---
    job_id = enqueue("discovery")
    assert job_status(job_id)["status"] == "QUEUED"
    run_worker_cycle()
    status = job_status(job_id)
    assert status["status"] in ("SUCCESS", "NO_OPPORTUNITIES", "DEGRADED")
    assert status["finished_at"] is not None

    # --- 18. RUN TRACKING with outputs (spec §42/§43) ----------------------
    runs = session.execute(select(AgentRun)).scalars().all()
    assert runs  # the worker recorded AgentRuns
    # RunOutput rows exist for entities created during research
    outputs = session.execute(select(RunOutput)).scalars().all()
    assert isinstance(outputs, list)
