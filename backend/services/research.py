"""Research agents (spec §4/§9/§31): opportunity discovery + deep research."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

import yaml
from sqlalchemy import select

from config import BASE_DIR, settings
from database import get_session
from knowledge_base import get_kb
from models import (  # noqa: F401
    Lead, Organization, ResearchReport, TimelineEvent,
)
from services.ai_client import ai_client
from services.search import (
    SearchProvider,
    SearchResult,
    fetch_page,
    get_search_provider,
    is_public_source,
    normalize_domain,
    search_freshness_window,
)

logger = logging.getLogger("agent.research")

# Signal keyword -> business area mapping (spec §5)
AREA_KEYWORDS = {
    "software": ["software", "website", "web application", "web app", "lms", "platform", "system", "digital transformation", "automation", "ai solution", "data management", "booking", "payment", "dashboard", "e-commerce", "api"],
    "training": ["digital skills", "ict training", "capacity building", "workforce development", "digital literacy", "training program", "excel training", "coding training", "digital entrepreneurship", "ai training", "technology training"],
    "job_placement": ["hiring", "vacancy", "recruit", "internship", "graduate talent", "graduate recruitment", "talent", "job opening", "careers"],
    "rural_digital_skills": ["rural", "digital inclusion", "community ict", "digital literacy", "women", "youth", "digital empowerment", "community technology", "ict capacity"],
    "funding": ["grant", "call for proposals", "rfp", "rfq", "tender", "procurement", "donor", "foundation", "innovation challenge"],
}


def _load_queries() -> dict:
    path = BASE_DIR / "data" / "discovery_queries.yaml"
    if not path.exists():
        logger.warning("Discovery queries file not found at %s — discovery returns nothing.", path)
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _geo_terms() -> list[str]:
    tiers = [settings.tier1_list, settings.tier2_list]
    return [c for t in tiers for c in t]


def _match_area(text: str) -> list[str]:
    low = text.lower()
    matched = []
    for area, words in AREA_KEYWORDS.items():
        if any(w in low for w in words):
            matched.append(area)
    return matched or ["other"]


def _extract_country(text: str) -> str | None:
    all_countries = settings.tier1_list + settings.tier2_list + [
        "South Africa", "Nigeria", "Ghana", "Egypt", "Morocco", "Senegal",
        "DRC", "Congo", "Zambia", "Malawi", "Mozambique", "Somalia", "South Sudan",
    ]
    for c in all_countries:
        if c.lower() in text.lower():
            return c
    return None


def _extract_org_name(result: SearchResult) -> str:
    """Best-effort organization name from a search result."""
    host = urlparse(result.url).netloc.replace("www.", "")
    if host and host != "example.com":
        base = host.split(".")[0]
        return base.replace("-", " ").replace("_", " ").title()
    title = re.split(r"[-—|:]", result.title)[0].strip()
    return title[:120] or "Unknown Organization"


# ---------------------------------------------------------------------------
class OpportunityDiscoveryAgent:
    """Continuously searches public sources for opportunities (spec §5/§17)."""

    def __init__(self, provider: SearchProvider | None = None,
                 queries_override: dict[str, list[str]] | None = None) -> None:
        self.provider = provider or get_search_provider()
        self.queries = queries_override or _load_queries()

    def run(self, areas: list[str] | None = None, geo: list[str] | None = None,
            max_per_query: int | None = None, max_searches: int | None = None) -> list[dict]:
        """Discovery grid with a bounded search budget (spec §5/§24/§92).

        The naive grid (every area x every query x every geo) can fire hundreds
        of searches per cycle. max_searches (default 40) caps the total so a
        single autonomous run stays cheap; tier-1 geos and earlier areas are
        prioritized first. Callers that need a full sweep (manual runs, seed
        demos) can pass a higher cap explicitly.
        """
        areas = areas or list(self.queries.keys())
        geo = geo or ([""] + _geo_terms())
        budget = max_searches or 40
        all_results: list[dict] = []
        searches = 0
        for area in areas:
            for query in self.queries.get(area, [])[:6]:
                for g in geo:
                    if searches >= budget:
                        return all_results
                    q = query.replace("{geo}", f" {g} ").strip() if g else query.replace("{geo}", "").strip()
                    searches += 1
                    try:
                        results = self.provider.search(q, max_results=max_per_query)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Discovery search failed for %r: %s", q, exc)
                        continue
                    for r in results:
                        if not is_public_source(r.url) and r.source != "offline-seed":
                            continue
                        areas_hit = _match_area(f"{r.title} {r.snippet}")
                        all_results.append({
                            "area": area, "query": q, "result": r.to_dict(),
                            "matched_areas": areas_hit,
                            "country": _extract_country(f"{r.title} {r.snippet}"),
                            "org_name": _extract_org_name(r),
                        })
        return all_results

    def urgent_run(self, max_per_query: int | None = None) -> list[dict]:
        """High-signal searches with deadlines/urgency (spec §25)."""
        results: list[dict] = []
        for query in self.queries.get("urgent", []):
            q = query.replace("{geo}", "").strip()
            try:
                hits = self.provider.search(q, max_results=max_per_query or 5)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Urgent search failed %r: %s", q, exc)
                continue
            for r in hits:
                results.append({
                    "area": "urgent", "query": q, "result": r.to_dict(),
                    "matched_areas": _match_area(r.title), "country": _extract_country(r.title),
                    "org_name": _extract_org_name(r),
                })
        return results


# ---------------------------------------------------------------------------
class ResearchAgent:
    """Deep-research an organization into the §9 structured profile."""

    def research_org(self, org_name: str, website: str | None = None,
                     seed_text: str | None = None) -> dict:
        provider = get_search_provider()
        searches = []
        for q in [org_name, f"{org_name} projects", f"{org_name} technology",
                  f"{org_name} {settings.tier1_list[0]}"]:
            try:
                searches.extend(provider.search(q, max_results=4))
            except Exception as exc:  # noqa: BLE001
                logger.warning("Research search failed %r: %s", q, exc)
        sources = []
        for s in searches[:8]:
            if is_public_source(s.url) or s.source == "offline-seed":
                sources.append({"url": s.url, "title": s.title, "snippet": s.snippet,
                                "published": s.published,
                                "freshness": s.extra.get("freshness", "unknown"),
                                "fetched_at": datetime.now(timezone.utc).isoformat()})
        context = "\n".join(
            f"- {s['title']} [{s.get('published') or s.get('freshness', 'unknown')}]: {s['snippet']}"
            for s in sources[:6]
        )
        if seed_text:
            context += f"\nSeed note: {seed_text}"

        current_time, freshness_cutoff = search_freshness_window()

        system = (
            "You are a business research analyst. Build a structured profile of an "
            "organization. Return ONLY a JSON object. Never fabricate facts; put "
            "only claims supported by the evidence. Use empty lists when unknown. "
            f"Current UTC time is {current_time.isoformat()}; treat evidence older "
            f"than {freshness_cutoff.date().isoformat()} as stale and do not present "
            "it as current."
        )
        user = (
            f"Organization: {org_name}\nWebsite: {website or 'unknown'}\n\n"
            f"Public evidence:\n{context or 'none'}\n\n"
            'Return JSON with keys: organization, website, country, industry, '
            'organization_type, mission, current_projects, recent_announcements, '
            'technology_needs, training_needs, employment_needs, digital_inclusion_needs, '
            'funding_signals, open_positions, decision_makers, contact_information, '
            'pain_points, possible_afritech_solution, evidence, lead_score, confidence_score.'
        )
        profile = ai_client.complete_json(system, user, cheap=False)
        profile.setdefault("organization", org_name)
        profile.setdefault("website", website or "")
        profile["evidence"] = sources
        return profile

    def get_decision_makers(self, profile: dict) -> list[dict]:
        """Identify publicly-available professional contacts (spec §10)."""
        org = profile.get("organization", "")
        system = (
            "You identify publicly available professional contacts. Return ONLY a JSON "
            "object with key 'decision_makers': a list of objects with full_name, role, "
            "role_type, email, linkedin, source, confidence. Use empty list if unknown. "
            "Never invent email addresses; mark source='unknown' if not evidenced."
        )
        user = f"Organization profile:\n{yaml.safe_dump(profile, allow_unicode=True)}"
        data = ai_client.complete_json(system, user, cheap=True)
        dms = data.get("decision_makers") or []
        return [d for d in dms if isinstance(d, dict)]


# ---------------------------------------------------------------------------
class LeadQualificationAgent:
    """Score + classify + match service (spec §7/§8/§19-21)."""

    def __init__(self) -> None:
        self.scoring_weights = self._load_scoring_weights()

    @staticmethod
    def _load_scoring_weights() -> dict:
        path = BASE_DIR / "data" / "scoring_config.yaml"
        if not path.exists():
            logger.warning("Scoring config not found at %s — using model judgment for scores.", path)
            return {}
        with open(path, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        return cfg.get("scoring", {}).get("weights", {})

    def qualify(self, org: Organization, profile: dict, discovery_note: str = "") -> dict:
        """Return {lead_score, confidence, priority, categories, service_offer}."""
        text = yaml.safe_dump(profile, allow_unicode=True) + "\n" + discovery_note
        # categories via cheap classifier
        cat_sys = (
            "You classify organizations into AfriTech Bridge lead categories. Return ONLY "
            "JSON: {\"categories\": [\"SOFTWARE_CLIENT\", ...], \"primary\": \"...\"}. "
            f"Valid categories: {get_kb().get('lead_categories', []) or 'SOFTWARE_CLIENT, TRAINING_CLIENT, JOB_PLACEMENT_PARTNER, EMPLOYER, RURAL_DIGITAL_SKILLS_PARTNER, NGO_PARTNER, GOVERNMENT_PARTNER, DONOR, GRANT_OPPORTUNITY, TENDER, RFP, RURAL_DIGITAL_PROJECT, EDUCATION_PARTNER, CORPORATE_PARTNER, STARTUP, STRATEGIC_PARTNER, ADVERTISING_CLIENT, OTHER'}"
        )
        cats_data = ai_client.complete_json(cat_sys, text, cheap=True)
        categories = cats_data.get("categories") or ["OTHER"]

        # score via cheap model using weights
        weights_str = ", ".join(f"{k}={v}" for k, v in self.scoring_weights.items())
        score_sys = (
            "You score business leads 0-100 for a training/software/job-placement company. "
            f"Return ONLY JSON {{\"lead_score\": int, \"confidence\": int 0-100, "
            f"\"reasons\": [\"...\"]}}. Weights: {weights_str}. Consider evidence quality, "
            "active need, budget/funding signals, urgency, geography (Rwanda tier1, "
            "East Africa tier2), decision-maker availability."
        )
        score_data = ai_client.complete_json(score_sys, text, cheap=True)
        lead_score = int(score_data.get("lead_score", 0) or 0)
        confidence = int(score_data.get("confidence", 50) or 50)
        lead_score = max(0, min(100, lead_score))

        priority = self._priority_for(lead_score)
        service_offer = self._match_service(profile, categories)
        return {
            "lead_score": lead_score,
            "confidence": confidence,
            "priority": priority,
            "categories": categories,
            "service_offer": service_offer,
            "reasons": score_data.get("reasons", []),
        }

    def _priority_for(self, score: int) -> str:
        if score >= settings.lead_score_high_min:
            return "EXTREMELY_HIGH" if score >= 90 else "HIGH"
        if score >= settings.lead_score_medium_min:
            return "MEDIUM"
        if score >= settings.lead_score_low_min:
            return "LOW"
        return "IGNORE"

    def _match_service(self, profile: dict, categories: list[str]) -> str:
        cat = " ".join(categories).upper()
        if "TENDER" in cat or "RFP" in cat or "GRANT" in cat:
            return "opportunity_intelligence"
        if "SOFTWARE" in cat:
            return "software"
        if "EMPLOYER" in cat or "JOB_PLACEMENT" in cat:
            return "job_placement"
        if "RURAL" in cat:
            return "rural_digital_skills"
        if "TRAINING" in cat or "EDUCATION" in cat:
            return "training"
        return "consulting"

    def estimate_value(self, service_offer: str) -> tuple[float, str, str]:
        """Estimated Opportunity Value from configurable rules (spec §32)."""
        path = BASE_DIR / "data" / "scoring_config.yaml"
        default = {"base": 0, "currency": "RWF", "note": ""}
        if not path.exists():
            logger.warning("Scoring config not found at %s — value estimate defaults to 0.", path)
            return 0.0, "RWF", ""
        with open(path, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        estimates = cfg.get("value_estimates", {})
        key = {
            "software": "software_custom_system", "training": "training_program",
            "job_placement": "job_partnership", "rural_digital_skills": "rural_partnership",
            "advertising": "advertising",
        }.get(service_offer, "software_custom_system")
        e = estimates.get(key, estimates.get("software_custom_system", default))
        return float(e.get("base", 0)), e.get("currency", "RWF"), e.get("note", "")
