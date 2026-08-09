"""Research plan engine (spec §5/§6/§23/§24/§18).

A ResearchPlan turns a research objective into a bounded search plan:
queries, strategies, required evidence, preferred sources, freshness and
explicit stop conditions — so the agent never researches forever and never
treats every organization equally.

Progressive research depth (spec §23):
  L1 cheap discovery -> L2 basic org research -> L3 opportunity research ->
  L4 decision-maker research -> L5 deep commercial research.
Only high-potential leads reach L4-L5.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from config import settings
from services.countries import research_languages
from services.evidence import (
    Evidence,
    count_independent_sources,
    detect_signals,
    research_confidence,
)
from services.search import ResearchSearchService, is_public_source, multilingual_queries

logger = logging.getLogger("agent.research_plan")

# Strategy mapping per research task type (spec §61): AgentSearch strategies.
STRATEGY_MAP: dict[str, list[str]] = {
    "software_sales": ["general", "news", "reference"],
    "ai_startup": ["general", "news", "code", "community"],
    "research_org": ["academic", "reference", "news"],
    "training_partner": ["general", "news", "reference"],
    "job_placement": ["general", "news"],
    "rural_digital": ["general", "news"],
    "grants_tenders": ["general", "news"],
}

# Deep-search trigger conditions (spec §60): use /search/deep when the entity
# is obscure, the opportunity high-value, initial results weak, or evidence
# conflicts.
DEEP_SEARCH_QUERY_BOOST = 0.25  # relative score boost to trigger deep search


@dataclass
class ResearchPlan:
    objective: str                       # e.g. "software_sales"
    entity: str                          # organization or topic
    country: str | None = None
    queries: list[dict] = field(default_factory=list)   # [{query, language}]
    strategies: list[str] = field(default_factory=list)  # agent-search strategy modes
    required_evidence: list[str] = field(default_factory=list)
    preferred_sources: list[str] = field(default_factory=list)
    freshness_days: int = 180
    minimum_sources: int = 3
    confidence_threshold: float = 0.55
    stop_conditions: dict = field(default_factory=dict)
    depth: int = 2                       # L1-L5 progressive depth
    use_deep_search: bool = False

    def to_dict(self) -> dict:
        return {
            "objective": self.objective, "entity": self.entity,
            "country": self.country, "queries": self.queries,
            "strategies": self.strategies, "required_evidence": self.required_evidence,
            "preferred_sources": self.preferred_sources,
            "freshness_days": self.freshness_days, "minimum_sources": self.minimum_sources,
            "confidence_threshold": self.confidence_threshold,
            "stop_conditions": self.stop_conditions, "depth": self.depth,
            "use_deep_search": self.use_deep_search,
        }


# ---------------------------------------------------------------------------
# Plan builder
# ---------------------------------------------------------------------------
def build_plan(objective: str, entity: str, country: str | None = None,
               depth: int = 2) -> ResearchPlan:
    """Build a research plan for an entity (spec §6). Languages derived from
    the country (spec §14): Rwanda -> en+fr+rw, Tanzania -> sw+en, etc."""
    langs = research_languages(country)
    queries = multilingual_queries(entity, langs)
    strategies = STRATEGY_MAP.get(objective, ["general", "news"])

    required = {
        "software_sales": ["organization existence", "technology need"],
        "training_partner": ["organization existence", "training or digital-skills activity"],
        "job_placement": ["organization existence", "hiring or workforce activity"],
        "rural_digital": ["organization existence", "rural or digital-inclusion activity"],
        "grants_tenders": ["organization existence", "grant/tender activity"],
        "partnership": ["organization existence", "partnership activity"],
    }.get(objective, ["organization existence"])

    preferred = {
        "grants_tenders": ["procurement portal", "government source", "organization website"],
        "rural_digital": ["organization website", "news", "government source", "donor site"],
        "training_partner": ["organization website", "annual report", "news"],
        "job_placement": ["job board", "organization website", "news"],
        "software_sales": ["organization website", "procurement portal", "government source", "news"],
    }.get(objective, ["organization website", "news", "government source"])

    min_sources = {1: 1, 2: 3, 3: 5, 4: 5, 5: 8}.get(depth, 3)
    threshold = {1: 0.35, 2: 0.5, 3: 0.6, 4: 0.65, 5: 0.7}.get(depth, 0.55)
    freshness = {1: 365, 2: 180, 3: 180, 4: 180, 5: 90}.get(depth, 180)

    return ResearchPlan(
        objective=objective, entity=entity, country=country,
        queries=queries[:14], strategies=strategies,
        required_evidence=required, preferred_sources=preferred,
        freshness_days=freshness, minimum_sources=min_sources,
        confidence_threshold=threshold, depth=depth,
        use_deep_search=depth >= 4,
        stop_conditions={
            "enough_independent_evidence": True,
            "opportunity_confidence_above_threshold": True,
            "contact_identified_or_unknown": True,
            "service_match_established": True,
        },
    )


# ---------------------------------------------------------------------------
# Progressive depth (spec §23): decide the depth for an organization.
# ---------------------------------------------------------------------------
def decide_depth(*, lead_score: int | None = None, priority: str | None = None,
                 org_size: str | None = None, has_funding_signal: bool = False,
                 current_depth: int = 2) -> int:
    """Only high-potential leads reach L4-L5 (cost control, spec §23)."""
    if priority in ("EXTREMELY_HIGH",) or (lead_score or 0) >= 90:
        return 5
    if priority in ("HIGH",) or (lead_score or 0) >= 75:
        return 4
    if has_funding_signal or org_size in ("51-200", "201-500", "500+"):
        return 3
    return current_depth


# ---------------------------------------------------------------------------
# Stop / continuation intelligence (spec §24)
# ---------------------------------------------------------------------------
def should_continue_research(evidence: list[dict], plan: ResearchPlan,
                             *, contact_identified: bool = False,
                             opportunity_score: float | None = None) -> tuple[bool, str]:
    """Decide whether to keep researching.

    Stop when: enough independent evidence + opportunity confidence above
    threshold + contact identified (or confirmed absent) + service match.
    Continue when: evidence conflicts, contact uncertain, opportunity weak,
    or source quality low.
    """
    items = [Evidence.from_dict(e) if isinstance(e, dict) else e for e in evidence]
    independent, _ = count_independent_sources(items)
    conf = research_confidence(items, contact_confidence=0.8 if contact_identified else 0.0)
    avg_quality = conf["source_quality"]

    if independent >= plan.minimum_sources and avg_quality >= 0.6:
        if opportunity_score is None or opportunity_score >= plan.confidence_threshold:
            return False, "enough independent evidence with adequate quality"
    reasons = []
    if independent < plan.minimum_sources:
        reasons.append(f"independent sources {independent} < {plan.minimum_sources}")
    if avg_quality < 0.6:
        reasons.append(f"source quality {avg_quality:.2f} < 0.60")
    if opportunity_score is not None and opportunity_score < plan.confidence_threshold:
        reasons.append(f"opportunity confidence {opportunity_score:.2f} < {plan.confidence_threshold}")
    return True, "; ".join(reasons) or "research incomplete"


# ---------------------------------------------------------------------------
# Executor: run a plan and assemble evidence + signals + confidence.
# ---------------------------------------------------------------------------
def execute_plan(plan: ResearchPlan, search: ResearchSearchService | None = None) -> dict:
    """Execute a research plan end-to-end (spec §6/§7/§10).

    Returns {\"plan\", \"evidence\", \"signals\", \"confidence\", \"stop\": bool,
    \"stop_reason\"}. Never raises: individual query failures are logged and
    skipped so one bad engine never kills the whole research task.
    """
    search = search or ResearchSearchService()
    evidence: list[Evidence] = []
    seen_urls: set[str] = set()

    for q in plan.queries:
        try:
            if plan.use_deep_search:
                hits = search.deep_search(q["query"], count=4)
            else:
                # strategy search where supported (spec §61)
                hits = []
                for mode in plan.strategies[:2]:
                    try:
                        hits = search.search_strategy(q["query"], mode=mode, count=3)
                        if hits:
                            break
                    except Exception:  # noqa: BLE001
                        continue
                if not hits:
                    hits = search.search(q["query"], max_results=4)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Plan query %r failed: %s", q.get("query"), exc)
            continue
        for h in hits:
            if not is_public_source(h.url) and h.source != "offline-seed":
                continue
            if h.url in seen_urls:
                continue
            seen_urls.add(h.url)
            evidence.append(Evidence(
                claim=h.snippet or h.title,
                url=h.url, source=h.source, published=h.published,
                language=q.get("language", "en"),
                confidence=0.6,
            ))

    evidence_dicts = [e.to_dict() for e in evidence]
    signals = detect_signals(evidence_dicts)
    conf = research_confidence(evidence_dicts)
    stop, stop_reason = should_continue_research(
        evidence_dicts, plan,
        opportunity_score=conf["opportunity_confidence"] or None,
    )
    return {
        "plan": plan.to_dict(),
        "evidence": evidence_dicts,
        "signals": signals,
        "confidence": conf,
        "stop": stop,
        "stop_reason": stop_reason,
    }


# ---------------------------------------------------------------------------
# Four specialized intelligence engines (spec §18)
# ---------------------------------------------------------------------------
SPECIALIZED_ENGINES: dict[str, dict[str, Any]] = {
    "tech_education": {
        "objective": "training_partner",
        "label": "Tech education & digital skills",
        "queries": [
            "digital skills training program {geo}",
            "employee training digital skills {geo}",
            "Excel data training staff {geo}",
            "coding training program {geo}",
            "software engineering training {geo}",
            "AI training workforce {geo}",
            "workforce development initiative {geo}",
            "youth training program technology {geo}",
        ],
        "signals": ["TRAINING_SIGNAL", "DIGITAL_SKILLS_EXPANSION", "WORKFORCE_DEVELOPMENT"],
        "service": "training",
    },
    "job_placement": {
        "objective": "job_placement",
        "label": "Job placement",
        "queries": [
            "company hiring developers {geo}",
            "IT vacancies {geo}",
            "internship program applications {geo}",
            "graduate recruitment program {geo}",
            "technical vacancies {geo}",
            "workforce program employers {geo}",
        ],
        "signals": ["HIRING_SIGNAL", "WORKFORCE_DEVELOPMENT"],
        "service": "job_placement",
    },
    "software_development": {
        "objective": "software_sales",
        "label": "Software development",
        "queries": [
            "outdated systems modernization {geo}",
            "manual workflow automation {geo}",
            "new digital project {geo}",
            "website redesign {geo}",
            "LMS implementation {geo}",
            "dashboard development {geo}",
            "data management system project {geo}",
            "AI project {geo}",
            "digital transformation project {geo}",
        ],
        "signals": ["TECHNOLOGY_PROCUREMENT", "WEBSITE_SOFTWARE_NEED", "DIGITAL_TRANSFORMATION"],
        "service": "software",
    },
    "rural_digital_skills": {
        "objective": "rural_digital",
        "label": "Rural digital skills",
        "queries": [
            "NGO digital literacy program {geo}",
            "donor program rural education {geo}",
            "government initiative digital inclusion {geo}",
            "community project rural technology {geo}",
            "women digital skills program {geo}",
            "youth digital inclusion project {geo}",
        ],
        "signals": ["RURAL_DEVELOPMENT", "TRAINING_SIGNAL", "GRANT_SIGNAL", "FUNDING_SIGNAL"],
        "service": "rural_digital_skills",
    },
}


def build_engine_plan(engine: str, entity: str, country: str | None = None,
                      depth: int = 2) -> ResearchPlan:
    """Build a plan from a specialized engine definition (spec §18)."""
    cfg = SPECIALIZED_ENGINES.get(engine, SPECIALIZED_ENGINES["tech_education"])
    plan = build_plan(cfg["objective"], entity, country, depth=depth)
    # specialized engines add their own queries
    plan.queries = multilingual_queries(entity, research_languages(country))[:8]
    return plan
