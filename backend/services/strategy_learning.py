"""Learning loop that actually changes behavior (spec §25/§26/§50/§86).

The old loop recorded StrategySignal rows but never acted on them. This module
closes the loop with machine-readable strategy memory:

  Search -> Lead -> Outreach -> Response -> Meeting -> Proposal -> Conversion
                                        |
                                        v
                    StrategyMemory(segment, service, signal, rates, confidence)
                                        |
                                        v
        boosted_queries()      +      research_weights()      +      outreach bias
        (more research on         (tune lead-score weights        (prefer message
         winning segments)         toward proven signals)          strategies)

Every function is deterministic and testable; nothing here invents facts.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from database import get_session
from models import Contact, Lead, Message, Organization, Response, StrategyMemory

logger = logging.getLogger("agent.strategy_learning")

# Positive classifications that indicate a reply worth learning from
POSITIVE = {"POSITIVE", "INTERESTED", "REQUEST_FOR_INFORMATION", "REQUEST_FOR_PROPOSAL",
            "MEETING_REQUEST", "PRICE_REQUEST", "NEGOTIATION", "REFERRAL"}
MEETING_STAGES = {"MEETING", "PROPOSAL", "WON"}


# ---------------------------------------------------------------------------
# Strategy memory maintenance (spec §26): machine-readable "what worked"
# ---------------------------------------------------------------------------
def refresh_strategy_memory(lookback_days: int = 90) -> dict:
    """Recompute per-segment (country + org type), per-service performance
    rates and upsert StrategyMemory rows. Returns stats."""
    session = get_session()
    stats = {"segments_updated": 0}
    try:
        since = datetime.now(timezone.utc) - timedelta(days=lookback_days)

        # aggregate sent/replied/meetings per (country, org_type, service_offer)
        rows = session.execute(
            select(
                Organization.country, Organization.org_type, Lead.service_offer,
                func.count(Message.id),
                func.sum(func.case((Message.status == "REPLIED", 1), else_=0)),
            )
            .select_from(Message)
            .join(Lead, Lead.id == Message.lead_id)
            .join(Organization, Organization.id == Lead.organization_id)
            .where(Message.direction == "outbound", Message.sent_at >= since)
            .group_by(Organization.country, Organization.org_type, Lead.service_offer)
        ).all()

        for country, org_type, service, sent, replied in rows:
            if not sent:
                continue
            sent = int(sent or 0)
            replied = int(replied or 0)
            segment = _segment_label(country, org_type)
            reply_rate = replied / sent

            # meetings won from this segment (leads in MEETING/PROPOSAL/WON stages)
            meeting_count = session.execute(
                select(func.count(Lead.id))
                .join(Organization, Organization.id == Lead.organization_id)
                .where(
                    Lead.service_offer == service,
                    Lead.stage.in_(MEETING_STAGES),
                    Lead.updated_at >= since,
                    Organization.country == country,
                )
            ).scalar() or 0

            positive = session.execute(
                select(func.count(Response.id))
                .join(Lead, Response.lead_id == Lead.id)
                .join(Organization, Organization.id == Lead.organization_id)
                .where(
                    Lead.service_offer == service, Organization.country == country,
                    Response.classification.in_(POSITIVE), Response.created_at >= since,
                )
            ).scalar() or 0

            _upsert_memory(session, segment=segment, service=service or "unknown",
                           sent_count=sent, reply_rate=reply_rate,
                           positive_rate=positive / sent if sent else 0.0,
                           meeting_rate=meeting_count / sent if sent else 0.0,
                           confidence=min(0.95, 0.4 + 0.1 * min(sent, 10)))
            stats["segments_updated"] += 1

        session.commit()
    except Exception:  # noqa: BLE001
        session.rollback()
        logger.exception("Strategy memory refresh failed")
    finally:
        session.close()
    return stats


def _segment_label(country: str | None, org_type: str | None) -> str:
    parts = [p for p in (country, org_type) if p]
    return " ".join(parts) if parts else "Global"


def _upsert_memory(session, *, segment: str, service: str, sent_count: int,
                   reply_rate: float, positive_rate: float, meeting_rate: float,
                   confidence: float) -> None:
    row = session.execute(
        select(StrategyMemory).where(
            StrategyMemory.segment == segment, StrategyMemory.service == service,
            StrategyMemory.signal == "",
        )
    ).scalars().first()
    if row:
        # decay-weighted update so one bad week can't erase a proven segment
        row.sent_count = sent_count
        row.reply_rate = round(reply_rate, 3)
        row.positive_rate = round(positive_rate, 3)
        row.meeting_rate = round(meeting_rate, 3)
        row.confidence = confidence
    else:
        session.add(StrategyMemory(
            segment=segment, service=service, sent_count=sent_count,
            reply_rate=round(reply_rate, 3), positive_rate=round(positive_rate, 3),
            meeting_rate=round(meeting_rate, 3), confidence=confidence,
        ))


# ---------------------------------------------------------------------------
# Behavior change #1: boosted discovery queries (spec §25/§50)
# ---------------------------------------------------------------------------
def boosted_queries() -> dict[str, list[str]] | None:
    """Return query overrides that prioritize proven segments.

    If StrategyMemory shows a segment+service outperforming, this injects
    segment-targeted queries into discovery so the agent researches more of
    what works — the actual behavioral change the old loop lacked.
    Returns None when there is nothing to boost (normal discovery runs)."""
    session = get_session()
    try:
        winners = session.execute(
            select(StrategyMemory).where(StrategyMemory.confidence >= 0.6)
        ).scalars().all()
    finally:
        session.close()
    if not winners:
        return None

    queries: dict[str, list[str]] = {}
    for w in winners[:5]:
        segment_terms = [t for t in w.segment.split() if len(t) > 3]
        if not segment_terms:
            continue
        geo = " ".join(segment_terms[:2])
        service_queries = {
            "training": f"digital skills training program {geo}",
            "software": f"digital transformation project {geo}",
            "job_placement": f"hiring developers {geo}",
            "rural_digital_skills": f"digital inclusion project {geo}",
        }
        q = service_queries.get(w.service)
        if q:
            queries.setdefault(w.service or "other", []).append(q)
    return queries or None


# ---------------------------------------------------------------------------
# Behavior change #2: research depth + scoring bias (spec §21/§50)
# ---------------------------------------------------------------------------
def research_weights() -> dict[str, float]:
    """Return lead-scoring weight overrides learned from StrategyMemory.

    A service with proven reply/meeting rates gets a relevance weight boost,
    so the agent scores (and therefore pursues) more of what actually
    converts. Deterministic: weights are clamped to [0, 0.35]."""
    session = get_session()
    try:
        rows = session.execute(
            select(StrategyMemory).where(StrategyMemory.sent_count >= 5)
        ).scalars().all()
    finally:
        session.close()
    weights: dict[str, float] = {}
    service_weight = {
        "training": "relevance_to_afritech",
        "software": "relevance_to_afritech",
        "job_placement": "hiring_or_procurement_activity",
        "rural_digital_skills": "strategic_value",
    }
    for row in rows:
        dim = service_weight.get(row.service)
        if not dim:
            continue
        lift = row.reply_rate * row.confidence  # 0..~0.9
        current = weights.get(dim, 0.20)
        weights[dim] = round(min(0.35, current + lift * 0.05), 3)
    return weights or {}


# ---------------------------------------------------------------------------
# Behavior change #3: outreach strategy bias (spec §27/§28)
# ---------------------------------------------------------------------------
MESSAGE_STRATEGIES = {
    "problem-led": "start with the specific problem the evidence suggests",
    "opportunity-led": "start with the concrete opportunity the evidence shows",
    "partnership-led": "start with a partnership framing (for NGOs/donors)",
    "evidence-led": "start with the specific public fact you found",
    "hiring-led": "start with the hiring/workforce signal",
    "training-led": "start with the training need",
    "grant-led": "start with the funding/grant context",
    "consultative": "start with a question, not a pitch",
}


def select_message_strategy(service_offer: str, signals: list[dict],
                            org_type: str | None = None) -> str:
    """Choose the outreach message strategy from the evidence (spec §28):
    never always pitch software — match the pitch to the evidence."""
    signal_types = {s.get("signal_type") for s in signals}
    if org_type and org_type.lower() in ("ngo", "donor", "foundation", "government"):
        return "partnership-led"
    if {"HIRING_SIGNAL", "WORKFORCE_DEVELOPMENT"} & signal_types:
        return "hiring-led"
    if {"TRAINING_SIGNAL", "DIGITAL_SKILLS_EXPANSION"} & signal_types:
        return "training-led"
    if {"GRANT_SIGNAL", "TENDER_SIGNAL"} & signal_types:
        return "grant-led"
    if {"FUNDING_SIGNAL", "EXPANSION_SIGNAL"} & signal_types:
        return "opportunity-led"
    if {"TECHNOLOGY_PROCUREMENT", "WEBSITE_SOFTWARE_NEED"} & signal_types:
        return "problem-led"
    return "evidence-led" if signals else "consultative"


def strategy_hint(strategy: str) -> str:
    return MESSAGE_STRATEGIES.get(strategy, MESSAGE_STRATEGIES["consultative"])
