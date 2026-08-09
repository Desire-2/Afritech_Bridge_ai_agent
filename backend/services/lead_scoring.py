"""Lead Scoring 2.0 (spec §21/§22).

Replaces the AI black-box score with a transparent, configurable weighted
model. Every lead stores a ``score_breakdown`` so the dashboard can answer
"Why did this lead receive 87?".

Weights come from data/scoring_config.yaml (``scoring.weights``). Each
dimension is scored 0..1 deterministically from the evidence, then:
    lead_score = round(100 * sum(w_i * c_i) / sum(w_i))

Service-fit (spec §77) scores each of the four AfriTech service lines
independently so the agent stops assuming the service.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import yaml

from config import BASE_DIR, settings
from services.evidence import (
    Evidence,
    count_independent_sources,
    research_confidence,
    source_quality,
)

logger = logging.getLogger("agent.lead_scoring")

# Default weights (used when scoring_config.yaml is missing — mirrors the
# YAML shipped in data/). Configurable via data/scoring_config.yaml.
DEFAULT_WEIGHTS: dict[str, float] = {
    "relevance_to_afritech": 0.20,
    "evidence_of_need": 0.18,
    "geographic_priority": 0.12,
    "decision_maker_availability": 0.10,
    "funding_or_budget_signal": 0.12,
    "urgency": 0.08,
    "organization_size": 0.05,
    "hiring_or_procurement_activity": 0.10,
    "strategic_value": 0.05,
}

TIER1 = {"rwanda"}
TIER2 = {"kenya", "uganda", "tanzania", "burundi", "ethiopia"}

SIGNAL_WEIGHT = {
    "FUNDING_SIGNAL": 1.0, "GRANT_SIGNAL": 1.0, "TENDER_SIGNAL": 1.0,
    "HIRING_SIGNAL": 0.9, "TECHNOLOGY_PROCUREMENT": 0.9,
    "DIGITAL_TRANSFORMATION": 0.8, "TRAINING_SIGNAL": 0.8,
    "WORKFORCE_DEVELOPMENT": 0.8, "EXPANSION_SIGNAL": 0.8,
    "RURAL_DEVELOPMENT": 0.7, "WEBSITE_SOFTWARE_NEED": 0.7,
    "PARTNERSHIP_SIGNAL": 0.6, "LEADERSHIP_CHANGE": 0.5,
    "ADVERTISING_SIGNAL": 0.4,
}


def load_weights() -> dict[str, float]:
    path = BASE_DIR / "data" / "scoring_config.yaml"
    if not path.exists():
        return dict(DEFAULT_WEIGHTS)
    try:
        with open(path, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        weights = (cfg.get("scoring") or {}).get("weights") or {}
        merged = dict(DEFAULT_WEIGHTS)
        merged.update({k: float(v) for k, v in weights.items()})
        return merged
    except Exception:  # noqa: BLE001
        logger.warning("Failed to parse scoring weights — using defaults")
        return dict(DEFAULT_WEIGHTS)


def _score_funding_signal(evidence: list[dict], signals: list[dict]) -> float:
    if not evidence:
        return 0.0
    best = 0.0
    for s in signals:
        stype = s.get("signal_type", "")
        base = SIGNAL_WEIGHT.get(stype, 0.0)
        if base:
            best = max(best, base * float(s.get("confidence", 0.5)))
    return round(min(1.0, best), 2)


def _score_urgency(evidence: list[dict], deadline: datetime | None = None) -> float:
    if deadline:
        delta = (deadline - datetime.now(timezone.utc)).total_seconds() / 86400
        if delta < 0:
            return 0.0  # expired
        if delta <= 2:
            return 1.0
        if delta <= 7:
            return 0.85
        if delta <= 30:
            return 0.6
        if delta <= 60:
            return 0.4
        return 0.2
    low = " ".join(str(e.get("claim", "")) for e in evidence).lower()
    if any(w in low for w in ["deadline", "closing", "urgent", "due by", "apply by"]):
        return 0.7
    return 0.3


def _score_geo(country: str | None) -> float:
    if not country:
        return 0.5
    c = country.lower()
    if c in TIER1:
        return 1.0
    if c in TIER2:
        return 0.8
    return 0.5  # other Africa


def _score_evidence_quality(evidence: list[dict]) -> float:
    items = [Evidence.from_dict(e) if isinstance(e, dict) else e for e in evidence]
    if not items:
        return 0.0
    conf = research_confidence(items)
    return round(0.6 * conf["source_quality"] + 0.4 * conf["freshness"], 2)


def _score_relevance(service_offer: str, signals: list[dict], evidence: list[dict]) -> float:
    """How well the evidence matches AfriTech's four service lines."""
    service_signals = {
        "software": {"TECHNOLOGY_PROCUREMENT", "WEBSITE_SOFTWARE_NEED", "DIGITAL_TRANSFORMATION"},
        "training": {"TRAINING_SIGNAL", "DIGITAL_SKILLS_EXPANSION", "WORKFORCE_DEVELOPMENT"},
        "job_placement": {"HIRING_SIGNAL", "WORKFORCE_DEVELOPMENT"},
        "rural_digital_skills": {"RURAL_DEVELOPMENT", "TRAINING_SIGNAL", "GRANT_SIGNAL"},
    }
    matched = service_signals.get(service_offer, set())
    hits = [s for s in signals if s.get("signal_type") in matched]
    if hits:
        return round(min(1.0, 0.5 + 0.5 * len(hits) / max(1, len(matched))), 2)
    if evidence:
        return 0.5
    return 0.2


def _score_contact_availability(contacts: list) -> float:
    if not contacts:
        return 0.0
    best = 0.0
    for c in contacts:
        state = c.get("verification_state") or "FORMAT_VALID"
        if not c.get("email"):
            continue
        base = {"VERIFIED": 1.0, "DOMAIN_VALID": 0.85, "MAIL_SERVER_VALID": 0.7,
                "FORMAT_VALID": 0.6, "DISCOVERED": 0.4, "RISKY": 0.3}.get(state, 0.2)
        best = max(best, base)
    return best


def _score_org_size(size_band: str | None) -> float:
    return {
        "1-10": 0.4, "11-50": 0.6, "51-200": 0.75, "201-500": 0.85, "500+": 1.0,
    }.get(size_band or "", 0.5)


def _score_strategic(org_type: str | None, evidence: list[dict]) -> float:
    if org_type and org_type.lower() in ("government", "ngo", "donor", "international organization"):
        return 0.9
    if evidence:
        return 0.6
    return 0.3


def _score_hiring_procurement(signals: list[dict]) -> float:
    for s in signals:
        if s.get("signal_type") in ("HIRING_SIGNAL", "TENDER_SIGNAL", "TECHNOLOGY_PROCUREMENT"):
            return 1.0
    return 0.2


def score_lead(*, service_offer: str, evidence: list[dict], signals: list[dict],
               country: str | None, org_type: str | None, size_band: str | None,
               contacts: list | None = None, deadline: datetime | None = None,
               weights: dict[str, float] | None = None) -> dict:
    """Score a lead with a transparent breakdown.

    Returns {lead_score, priority, confidence, breakdown: {dimension: {score,
    weight, weighted}}, reasons}. Every dimension is deterministic and stored
    so the dashboard can explain the score (spec §21).
    """
    weights = weights or load_weights()
    contacts = contacts or []

    dimensions = {
        "relevance_to_afritech": _score_relevance(service_offer, signals, evidence),
        "evidence_of_need": _score_evidence_quality(evidence),
        "geographic_priority": _score_geo(country),
        "decision_maker_availability": _score_contact_availability(contacts),
        "funding_or_budget_signal": _score_funding_signal(evidence, signals),
        "urgency": _score_urgency(evidence, deadline),
        "organization_size": _score_org_size(size_band),
        "hiring_or_procurement_activity": _score_hiring_procurement(signals),
        "strategic_value": _score_strategic(org_type, evidence),
    }

    total_weight = sum(weights.get(k, 0.0) for k in dimensions) or 1.0
    breakdown = {}
    weighted_sum = 0.0
    reasons: list[str] = []
    for dim, score in dimensions.items():
        w = weights.get(dim, 0.0)
        weighted = w * score
        weighted_sum += weighted
        breakdown[dim] = {"score": round(score, 2), "weight": w,
                          "weighted": round(weighted, 3)}
        if score >= 0.8:
            reasons.append(f"{dim.replace('_', ' ')} strong ({score:.0%})")
        elif score <= 0.3:
            reasons.append(f"{dim.replace('_', ' ')} weak ({score:.0%})")

    lead_score = int(round(100 * weighted_sum / total_weight))
    lead_score = max(0, min(100, lead_score))
    priority = _priority_for(lead_score)
    independent, _ = count_independent_sources(evidence)
    confidence = int(round(100 * min(0.95, 0.5 + 0.1 * min(independent, 5) - 0.05 * (len(reasons) > 3))))

    return {
        "lead_score": lead_score,
        "priority": priority,
        "confidence": max(20, min(95, confidence)),
        "breakdown": breakdown,
        "reasons": reasons,
        "independent_sources": independent,
    }


def _priority_for(score: int) -> str:
    if score >= 90:
        return "EXTREMELY_HIGH"
    if score >= settings.lead_score_high_min:
        return "HIGH"
    if score >= settings.lead_score_medium_min:
        return "MEDIUM"
    if score >= settings.lead_score_low_min:
        return "LOW"
    return "IGNORE"


# ---------------------------------------------------------------------------
# Service recommendation (spec §77)
# ---------------------------------------------------------------------------
SERVICE_SIGNAL_MAP = {
    "software": {"TECHNOLOGY_PROCUREMENT", "WEBSITE_SOFTWARE_NEED", "DIGITAL_TRANSFORMATION"},
    "training": {"TRAINING_SIGNAL", "DIGITAL_SKILLS_EXPANSION", "WORKFORCE_DEVELOPMENT"},
    "job_placement": {"HIRING_SIGNAL", "WORKFORCE_DEVELOPMENT"},
    "rural_digital_skills": {"RURAL_DEVELOPMENT", "GRANT_SIGNAL", "FUNDING_SIGNAL"},
    "partnership": {"PARTNERSHIP_SIGNAL", "FUNDING_SIGNAL"},
}


def recommend_service(signals: list[dict], org_type: str | None = None) -> list[dict]:
    """Score each AfriTech service line 0..100 against the signals.

    Returns [{\"service\": ..., \"fit\": 0-100, \"primary\": bool}] sorted by fit.
    """
    signal_types = {s.get("signal_type") for s in signals}
    scores: list[tuple[str, float]] = []
    for service, matching in SERVICE_SIGNAL_MAP.items():
        hits = len(signal_types & matching)
        score = min(100, 20 + 30 * hits) if hits else 10
        scores.append((service, score))
    # org-type nudge
    if org_type:
        low = org_type.lower()
        if "government" in low or "ngo" in low or "donor" in low:
            scores = [(s, min(100, v + 10)) if s in ("rural_digital_skills", "partnership") else (s, v)
                      for s, v in scores]
        if "startup" in low or "company" in low or "corp" in low:
            scores = [(s, min(100, v + 10)) if s in ("software", "job_placement") else (s, v)
                      for s, v in scores]
        if "school" in low or "university" in low or "training" in low or "education" in low:
            scores = [(s, min(100, v + 15)) if s == "training" else (s, v) for s, v in scores]
    scores.sort(key=lambda pair: pair[1], reverse=True)
    out = []
    for i, (service, fit) in enumerate(scores):
        out.append({"service": service, "fit": fit, "primary": i == 0})
    return out
