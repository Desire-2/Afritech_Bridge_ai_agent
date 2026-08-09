"""Opportunity intelligence (spec §17): grants, tenders, RFPs, partnerships."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

import yaml
from sqlalchemy import select

from config import BASE_DIR, settings
from database import get_session
from models import (  # noqa: F401
    AgentRun, Grant, Opportunity, Tender,
)
from services.ai_client import ai_client
from services.research import OpportunityDiscoveryAgent, _match_area

logger = logging.getLogger("agent.opportunities")

GRANT_KEYWORDS = ["grant", "call for proposals", "request for proposals", "funding", "donor", "foundation"]
TENDER_KEYWORDS = ["tender", "rfp", "rfq", "procurement", "bid", "request for quotation"]


def deadline_status_for(deadline: datetime | None, now: datetime | None = None) -> str:
    """Deadline intelligence (spec §20): CRITICAL/URGENT/ACTIVE/PLANNING/EXPIRED.
    The orchestrator stops pursuing EXPIRED opportunities automatically."""
    now = now or datetime.now(timezone.utc)
    if deadline is None:
        return "UNKNOWN"
    if deadline.tzinfo is None:
        deadline = deadline.replace(tzinfo=timezone.utc)
    days = (deadline - now).total_seconds() / 86400
    if days < 0:
        return "EXPIRED"
    if days <= 2:
        return "CRITICAL"
    if days <= 7:
        return "URGENT"
    if days <= 30:
        return "ACTIVE"
    return "PLANNING"


class OpportunityIntelligenceAgent:
    """Discover grants/tenders/RFPs and rank by relevance to AfriTech Bridge."""

    def discover(self, max_items: int = 40) -> dict:
        agent = OpportunityDiscoveryAgent()
        hits = agent.run(areas=["grants_tenders"], max_per_query=4)
        stats = {"grants": 0, "tenders": 0, "rfps": 0, "duplicates_skipped": 0}
        session = get_session()
        try:
            for hit in hits:
                r = hit["result"]
                title = r["title"]
                low = f"{title} {r['snippet']}".lower()
                is_grant = any(k in low for k in GRANT_KEYWORDS)
                is_tender = any(k in low for k in TENDER_KEYWORDS)
                if not is_grant and not is_tender:
                    continue
                opp_type = "GRANT" if is_grant else ("TENDER" if "rfp" in low or "request for proposals" in low else "TENDER")
                external_id = re.sub(r"[^a-z0-9]+", "-", title.lower())[:160]
                existing = session.execute(select(Opportunity).where(
                    Opportunity.type == opp_type, Opportunity.external_id == external_id
                )).scalars().first()
                if existing:
                    stats["duplicates_skipped"] += 1
                    continue

                deadline = self._extract_deadline(f"{title} {r['snippet']}")
                relevance = self._relevance_score(low)
                deadline_status = deadline_status_for(deadline)  # spec §20
                signals = self._detect_opportunity_signals(low)
                opp = Opportunity(
                    type=opp_type, title=title[:380],
                    organization_name=hit.get("org_name"),
                    country=hit.get("country"),
                    url=r["url"] if r["url"] != "example.com" else None,
                    deadline=deadline, deadline_status=deadline_status,
                    category=self._category(low),
                    description=r["snippet"], status="OPEN",
                    relevance_score=relevance, external_id=external_id,
                    signals=signals,
                    eligibility_score=self._eligibility_score(low),
                    fit_score=self._fit_score(low),
                    evidence=[{"claim": r["snippet"], "url": r["url"], "source": r["source"],
                               "fetched_at": datetime.now(timezone.utc).isoformat()}],
                    source=hit.get("query"), discovered_at=datetime.now(timezone.utc),
                )
                session.add(opp)
                session.flush()
                if opp_type == "GRANT":
                    session.add(Grant(opportunity_id=opp.id, title=opp.title,
                                      funder=hit.get("org_name"), country=opp.country,
                                      url=opp.url, deadline=deadline, area=opp.category,
                                      status="OPEN"))
                    stats["grants"] += 1
                else:
                    session.add(Tender(opportunity_id=opp.id, title=opp.title,
                                       organization_name=hit.get("org_name"), country=opp.country,
                                       url=opp.url, deadline=deadline, category=opp.category,
                                       status="OPEN"))
                    stats["tenders"] += 1
                if "request for proposals" in low or "rfp" in low:
                    stats["rfps"] += 1
            session.commit()
        except Exception:  # noqa: BLE001
            session.rollback()
            logger.exception("Opportunity discovery failed")
        finally:
            session.close()
        return stats

    def _relevance_score(self, text: str) -> int:
        areas = _match_area(text)
        score = 40
        if "software" in areas or "tender" in text or "rfp" in text:
            score += 20
        if any(k in text for k in ["digital", "training", "education", "skills"]):
            score += 15
        if any(c in text for c in settings.tier1_list):
            score += 15
        elif any(c in text for c in settings.tier2_list):
            score += 10
        if "deadline" in text or "closing" in text:
            score += 10
        return min(100, score)

    @staticmethod
    def _category(text: str) -> str:
        if any(k in text for k in ["software", "website", "system", "platform", "app"]):
            return "software/ict"
        if any(k in text for k in ["training", "skills", "literacy", "capacity"]):
            return "training/digital-skills"
        if any(k in text for k in ["youth", "employment", "job"]):
            return "youth-employment"
        return "general"

    @staticmethod
    def _detect_opportunity_signals(text: str) -> list[str]:
        """Label the opportunity type from the text (spec §19)."""
        signals = []
        mappings = {
            "GRANT": ["grant", "call for proposals", "call for applications", "funding opportunity", "innovation challenge"],
            "RFP": ["request for proposals", "rfp"],
            "RFQ": ["request for quotation", "rfq"],
            "TENDER": ["tender", "procurement", "bidding", "invitation to bid"],
            "EOI": ["expression of interest", "eoi"],
            "CONSULTANCY": ["consultancy", "consulting services"],
            "FRAMEWORK": ["framework agreement"],
            "PARTNERSHIP": ["partnership call", "call for partners", "consortium"],
            "INNOVATION_CHALLENGE": ["innovation challenge", "hackathon", "competition"],
        }
        for sig, keywords in mappings.items():
            if any(k in text for k in keywords):
                signals.append(sig)
        return signals or ["OTHER"]

    @staticmethod
    def _eligibility_score(text: str) -> int:
        """Eligibility Score 0-100: can AfriTech Bridge realistically apply?"""
        score = 60
        if any(k in text for k in ["training", "education", "skills", "digital", "ict", "software", "technology"]):
            score += 20
        if any(k in text for k in ["east africa", "africa", "rwanda", "kenya", "uganda", "tanzania"]):
            score += 15
        if any(k in text for k in ["national", "citizens only", "members only"]):
            score -= 20
        return max(0, min(100, score))

    @staticmethod
    def _fit_score(text: str) -> int:
        """Strategic Fit 0-100: how well it matches AfriTech's four services."""
        score = 40
        if any(k in text for k in ["training", "skills", "capacity building", "literacy"]):
            score += 25
        if any(k in text for k in ["software", "platform", "lms", "system", "app", "website"]):
            score += 25
        if any(k in text for k in ["youth", "employment", "workforce", "jobs"]):
            score += 20
        if any(k in text for k in ["rural", "digital inclusion", "community"]):
            score += 20
        return max(0, min(100, score))

    @staticmethod
    def _extract_deadline(text: str) -> datetime | None:
        m = re.search(r"(?:deadline|closing|due)[:\s]*(\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[,\s]*\d{4}|\d{4}-\d{2}-\d{2})", text, re.IGNORECASE)
        if not m:
            return None
        raw = m.group(1).strip()
        for fmt in ("%Y-%m-%d", "%d %b %Y", "%d %B %Y"):
            try:
                return datetime.strptime(raw, fmt).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
        return None
