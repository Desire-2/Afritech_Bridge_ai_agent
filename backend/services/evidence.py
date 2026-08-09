"""Evidence-first intelligence (spec §7/§8/§9/§10/§17).

Every important conclusion must be backed by Evidence. This module provides:

  - SourceQuality: configurable domain-quality scoring
  - Evidence: a single grounded claim with source, date and claim type
  - claim typing: FACT (directly stated), INFERENCE (derived), HYPOTHESIS (guess)
  - independent-source counting: detects syndicated/duplicated content so ten
    copies of one announcement never count as ten independent sources
  - ResearchConfidence: a transparent confidence report (evidence count,
    independent sources, source quality, freshness, entity match, contacts,
    opportunity, overall)
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import yaml

from config import BASE_DIR, settings

logger = logging.getLogger("agent.evidence")

# ---------------------------------------------------------------------------
# Source quality (spec §8) — configurable via data/source_quality.yaml
# ---------------------------------------------------------------------------
DEFAULT_SOURCE_QUALITY: dict[str, float] = {
    "government": 0.95,
    "official_organization": 0.95,
    "university": 0.90,
    "international_ngo": 0.90,
    "major_news": 0.85,
    "industry_publication": 0.80,
    "company_directory": 0.60,
    "social_media": 0.50,
    "unknown": 0.30,
}

_QUALITY_RULES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\.gov\.[a-z]{2,}$|\.gov$|\.gouv\.[a-z]{2,}$|\.ac\.[a-z]{2,}$|\.edu$|\.ac\.rw$"), "government"),
    (re.compile(r"\.(univ|uni|academy|school)\.(org|net)$|universit"), "university"),
    (re.compile(r"unicef|undp|worldbank|un\.org|unhcr|wfp|who\.int|afdb|african-development|iom\.int|ilo\.org"), "international_ngo"),
    (re.compile(r"(bbc|reuters|aljazeera|cnn|apnews|afp|allafrica|theeastafrican|nation\.africa|newtimes|ktpress|ighihe|bw\.co|bloomberg|ft\.com|economist|dw\.com|rf i|lemonde|jeuneafrique|theguardian|nyt|wsj)"), "major_news"),
    (re.compile(r"(techcrunch|theverge|restofworld|qz\.com|disruptafrica|techpoint|wearetechafrican|techcabal|cio\.com|infoworld|itweb)"), "industry_publication"),
    (re.compile(r"(crunchbase|zoominfo|bizdir|yellowpages|companyhouse|opencorporates|linkedin|indeed|glassdoor)"), "company_directory"),
    (re.compile(r"(facebook|instagram|twitter|x\.com|tiktok|youtube|whatsapp)"), "social_media"),
]

_EXTRA_QUALITY_KEYWORDS = {
    "government": ["ministry", "government", "official portal", "procurement", "publication",
                   "republic of", "state house", "parliament", "agency"],
    "international_ngo": ["united nations", "foundation", "donor", "ngo", "non-profit", "organization"],
    "major_news": ["news", "press", "report", "journal", "newspaper"],
    "official_organization": ["official", "organization", "institute", "foundation", "association"],
}


@dataclass(frozen=True)
class SourceQualityConfig:
    weights: dict[str, float]

    @classmethod
    def load(cls) -> "SourceQualityConfig":
        """Load from data/source_quality.yaml (top-level ``weights:``), else defaults."""
        path = BASE_DIR / "data" / "source_quality.yaml"
        if not path.exists():
            return cls(weights=dict(DEFAULT_SOURCE_QUALITY))
        try:
            with open(path, "r", encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}
            weights = cfg.get("weights") or {}
            merged = dict(DEFAULT_SOURCE_QUALITY)
            merged.update({k: float(v) for k, v in weights.items()})
            return cls(weights=merged)
        except Exception:  # noqa: BLE001
            logger.warning("Failed to parse source_quality.yaml — using defaults")
            return cls(weights=dict(DEFAULT_SOURCE_QUALITY))


_quality_config: SourceQualityConfig | None = None


def get_quality_config() -> SourceQualityConfig:
    global _quality_config
    if _quality_config is None:
        _quality_config = SourceQualityConfig.load()
    return _quality_config


def source_quality(url: str | None, snippet: str = "") -> float:
    """Score a source URL 0..1 based on domain patterns + content keywords."""
    if not url:
        return DEFAULT_SOURCE_QUALITY["unknown"]
    low_url = url.lower()
    low_text = (snippet or "").lower()
    best = DEFAULT_SOURCE_QUALITY["unknown"]
    for pattern, category in _QUALITY_RULES:
        if pattern.search(low_url):
            best = max(best, get_quality_config().weights.get(category, DEFAULT_SOURCE_QUALITY[category]))
    # Keyword lift for categories that announce themselves in the snippet
    for category, keywords in _EXTRA_QUALITY_KEYWORDS.items():
        if any(k in low_text for k in keywords):
            score = get_quality_config().weights.get(category)
            if score:
                best = max(best, score * 0.9)
    return round(best, 2)


# ---------------------------------------------------------------------------
# Claim typing (spec §7: never present an inference as a fact)
# ---------------------------------------------------------------------------
CLAIM_TYPES = ("FACT", "INFERENCE", "HYPOTHESIS")

EVIDENCE_TYPES = (
    "DIGITAL_SKILLS_EXPANSION", "HIRING_SIGNAL", "FUNDING_SIGNAL", "EXPANSION_SIGNAL",
    "TECHNOLOGY_PROCUREMENT", "TRAINING_SIGNAL", "WORKFORCE_DEVELOPMENT", "RURAL_DEVELOPMENT",
    "GRANT_SIGNAL", "TENDER_SIGNAL", "PARTNERSHIP_SIGNAL", "WEBSITE_SOFTWARE_NEED",
    "ADVERTISING_SIGNAL", "LEADERSHIP_CHANGE", "NEW_PROJECT", "GENERAL",
)


@dataclass
class Evidence:
    """A single grounded observation.

    - claim: the short statement (e.g. "Organization announced a new digital
      literacy program.")
    - source: display name of the source
    - url: source URL
    - published: ISO date string when the evidence was published (optional)
    - evidence_type: one of EVIDENCE_TYPES (the kind of signal)
    - claim_type: FACT | INFERENCE | HYPOTHESIS
    - confidence: 0..1 how confident we are in this piece of evidence
    - fetched_at: when the agent collected it
    """
    claim: str
    url: str = ""
    source: str = ""
    published: str | None = None
    evidence_type: str = "GENERAL"
    claim_type: str = "FACT"
    confidence: float = 0.5
    fetched_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    language: str = "en"
    quality: float = 0.0

    def __post_init__(self) -> None:
        if not self.quality and self.url:
            self.quality = source_quality(self.url)
        if self.claim_type not in CLAIM_TYPES:
            self.claim_type = "FACT"
        self.confidence = round(max(0.0, min(1.0, self.confidence)), 2)

    def to_dict(self) -> dict:
        return {
            "claim": self.claim, "url": self.url, "source": self.source,
            "published": self.published, "evidence_type": self.evidence_type,
            "claim_type": self.claim_type, "confidence": self.confidence,
            "quality": self.quality, "language": self.language,
            "fetched_at": self.fetched_at,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Evidence":
        return cls(**{k: data.get(k) for k in cls.__dataclass_fields__ if k in data})


# ---------------------------------------------------------------------------
# Independent source counting (spec §9)
# ---------------------------------------------------------------------------
def _registrable_domain(url: str) -> str:
    """Best-effort registrable domain (last two labels, TLD-aware for ccTLDs
    like .co.rw — returns the last 3 labels there)."""
    from services.search import normalize_domain
    host = normalize_domain(url) or ""
    parts = host.split(".")
    if len(parts) <= 2:
        return host
    # ccSLD pattern: 3+ labels ending in a 2-letter TLD with a 2-3 letter SLD
    if len(parts[-1]) == 2 and len(parts[-2]) <= 3 and len(parts) >= 3:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _normalized_snippet(snippet: str) -> str:
    """Normalize a snippet so near-identical syndicated copies collapse."""
    text = (snippet or "").lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(sorted(set(text.split())))


def count_independent_sources(evidence: list[Evidence] | list[dict]) -> tuple[int, dict]:
    """Count truly independent sources.

    Two sources count separately only if they are on different registrable
    domains AND their snippets are not near-duplicates (syndication detection).
    Returns (count, detail).
    """
    items = [Evidence.from_dict(e) if isinstance(e, dict) else e for e in evidence]
    domains: set[str] = set()
    snippets: set[str] = set()
    detail: dict[str, Any] = {"domains": [], "syndicated": []}
    for ev in items:
        if not ev.url:
            continue
        domain = _registrable_domain(ev.url)
        snip = _normalized_snippet(ev.claim or ev.url)
        if domain in domains:
            detail["syndicated"].append(ev.url)
            continue
        if snip in snippets:
            detail["syndicated"].append(ev.url)
            continue
        domains.add(domain)
        snippets.add(snip)
        detail["domains"].append(domain)
    return len(domains), detail


def dedupe_evidence(evidence: list[dict], max_items: int = 12) -> list[dict]:
    """Deduplicate evidence preserving source diversity: keep the highest
    quality item per (domain, snippet) bucket."""
    buckets: dict[tuple[str, str], dict] = {}
    for ev in evidence:
        ev = dict(ev)
        domain = _registrable_domain(ev.get("url") or "") or ev.get("source") or "unknown"
        snip = _normalized_snippet(ev.get("claim") or "")
        key = (domain, snip or "unique")
        prev = buckets.get(key)
        if prev is None or float(ev.get("quality") or 0) > float(prev.get("quality") or 0):
            buckets[key] = ev
    ranked = sorted(buckets.values(), key=lambda e: float(e.get("quality") or 0), reverse=True)
    return ranked[:max_items]


# ---------------------------------------------------------------------------
# Research confidence (spec §10)
# ---------------------------------------------------------------------------
def _freshness_score(evidence: list[Evidence], max_age_days: int = 180) -> float:
    now = datetime.now(timezone.utc)
    dated = 0
    fresh = 0
    for ev in evidence:
        if not ev.published:
            continue
        dated += 1
        try:
            published = datetime.fromisoformat(ev.published.replace("Z", "+00:00"))
            if published.tzinfo is None:
                published = published.replace(tzinfo=timezone.utc)
            age = (now - published).total_seconds() / 86400
            if age <= max_age_days:
                fresh += 1
        except (ValueError, TypeError):
            continue
    if dated == 0:
        return 0.4  # undated evidence: neutral
    return fresh / dated


def research_confidence(
    evidence: list[Evidence] | list[dict],
    *,
    entity_match: float = 0.5,
    contact_confidence: float = 0.0,
    opportunity_confidence: float = 0.5,
    freshness_days: int = 180,
) -> dict:
    """Transparent confidence report (spec §10). All fields 0..1."""
    items = [Evidence.from_dict(e) if isinstance(e, dict) else e for e in evidence]
    independent, detail = count_independent_sources(items)
    quality = round(sum(e.quality for e in items) / len(items), 2) if items else 0.0
    freshness = round(_freshness_score(items, freshness_days), 2)
    evidence_count = len(items)

    overall = (
        min(1.0, 0.10 * evidence_count + 0.15 * min(independent / 3.0, 1.0))
        + 0.25 * quality
        + 0.15 * freshness
        + 0.15 * entity_match
        + 0.10 * contact_confidence
        + 0.10 * opportunity_confidence
    )
    return {
        "evidence_count": evidence_count,
        "independent_source_count": independent,
        "source_quality": quality,
        "freshness": freshness,
        "entity_match_confidence": round(max(0.0, min(1.0, entity_match)), 2),
        "contact_confidence": round(max(0.0, min(1.0, contact_confidence)), 2),
        "opportunity_confidence": round(max(0.0, min(1.0, opportunity_confidence)), 2),
        "overall_confidence": round(max(0.0, min(1.0, overall)), 2),
        "source_detail": detail,
    }


def claim_type_score(text: str) -> str:
    """Heuristic default claim type when the AI has not labeled it.

    Direct statements (announced/launched/funded/awarded/hired) -> FACT.
    Interpretive words (may/could/suggests/likely) -> INFERENCE.
    Speculative (might need/could benefit) -> HYPOTHESIS.
    """
    low = text.lower()
    if any(w in low for w in ["might", "may need", "could benefit", "possibly", "perhaps", "potential need"]):
        return "HYPOTHESIS"
    if any(w in low for w in ["may", "could", "suggests", "likely", "appears", "seems", "probably", "implies"]):
        return "INFERENCE"
    if any(w in low for w in ["announced", "launched", "funded", "awarded", "hired", "published",
                              "reported", "stated", "released", "opened", "signed"]):
        return "FACT"
    return "FACT"


# ---------------------------------------------------------------------------
# Opportunity signals (spec §16)
# ---------------------------------------------------------------------------
@dataclass
class OpportunitySignal:
    signal_type: str
    evidence: str
    source: str
    url: str = ""
    strength: float = 0.5
    freshness: str | None = None
    confidence: float = 0.5
    detected_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict:
        return {
            "signal_type": self.signal_type, "evidence": self.evidence,
            "source": self.source, "url": self.url, "strength": self.strength,
            "freshness": self.freshness, "confidence": self.confidence,
            "detected_at": self.detected_at,
        }


# Keyword -> signal type mapping used to label evidence (spec §16)
SIGNAL_KEYWORDS: dict[str, list[str]] = {
    "HIRING_SIGNAL": ["hiring", "vacanc", "recruit", "internship", "graduate program", "open positions", "careers"],
    "FUNDING_SIGNAL": ["grant", "funding", "donor", "foundation awarded", "received funding", "investment", "series"],
    "EXPANSION_SIGNAL": ["expansion", "opening new", "expanding", "branch", "new office", "entering the"],
    "DIGITAL_TRANSFORMATION": ["digital transformation", "digitization", "moderniz", "digitalization"],
    "TECHNOLOGY_PROCUREMENT": ["procurement", "tender", "rfp", "rfq", "request for proposal", "request for quotation", "software"],
    "TRAINING_SIGNAL": ["training", "capacity building", "upskill", "digital skills", "workshop", "bootcamp"],
    "WORKFORCE_DEVELOPMENT": ["workforce", "talent pipeline", "youth employment", "employability"],
    "RURAL_DEVELOPMENT": ["rural", "community", "village", "underserved", "last mile"],
    "GRANT_SIGNAL": ["call for proposals", "call for applications", "grant opportunity", "request for applications"],
    "TENDER_SIGNAL": ["tender", "bidding", "procurement notice", "request for bids"],
    "PARTNERSHIP_SIGNAL": ["partnership", "partner with", "collaboration", "consortium", "cooperation"],
    "WEBSITE_SOFTWARE_NEED": ["website", "web application", "lms", "platform", "system development", "app development", "dashboard"],
    "ADVERTISING_SIGNAL": ["advertise", "promotion", "visibility", "marketing campaign"],
    "LEADERSHIP_CHANGE": ["appointed", "named ceo", "new director", "new manager", "leadership"],
}


def detect_signals(evidence: list[Evidence] | list[dict]) -> list[dict]:
    """Map collected evidence to typed opportunity signals (spec §16)."""
    items = [Evidence.from_dict(e) if isinstance(e, dict) else e for e in evidence]
    signals: list[OpportunitySignal] = []
    for ev in items:
        low = ev.claim.lower()
        matched = [stype for stype, words in SIGNAL_KEYWORDS.items() if any(w in low for w in words)]
        for stype in matched:
            signals.append(OpportunitySignal(
                signal_type=stype, evidence=ev.claim, source=ev.source or ev.url,
                url=ev.url, strength=min(1.0, 0.5 + ev.confidence * 0.4),
                freshness=ev.published, confidence=ev.confidence,
            ))
    # dedupe: same signal type + same normalized evidence
    seen: set[tuple[str, str]] = set()
    unique: list[dict] = []
    for s in signals:
        key = (s.signal_type, _normalized_snippet(s.evidence))
        if key in seen:
            continue
        seen.add(key)
        unique.append(s.to_dict())
    return unique


def opportunity_confidence(signals: list[dict], independent_sources: int) -> float:
    """Derive an opportunity-confidence 0..1 from detected signals."""
    if not signals:
        return 0.0
    strengths = [float(s.get("strength") or 0.5) for s in signals]
    base = sum(strengths) / len(strengths)
    diversity_bonus = min(0.15, 0.05 * independent_sources)
    return round(max(0.0, min(1.0, base + diversity_bonus)), 2)
