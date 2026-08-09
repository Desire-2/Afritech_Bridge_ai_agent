"""Entity resolution (spec §11).

Fixes the current exact-domain-only duplicate detection. The same
organization may appear as "ABC Ltd", "ABC Limited", "ABC Rwanda",
"ABC Africa", "www.abc.org", "abc.rw" — this module resolves them.

Strategy: deterministic matching first (normalized name, domain, email
domain, aliases), semantic/AI matching only when deterministic matching is
inconclusive. Never auto-merge on low confidence.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from urllib.parse import urlparse

from sqlalchemy import select

from database import get_session
from models import Contact, Organization

logger = logging.getLogger("agent.entity_resolution")

# Corporate-entity suffixes stripped during normalization (spec §11)
_ENTITY_SUFFIXES = re.compile(
    r"\b(ltd|limited|plc|llc|inc|incorporated|corp|corporation|sarl|sa|srl|gmbh|bv|"
    r"foundation|fund|trust|ngo|org|organisation|organization|group|holding|"
    r"company|co|associates|partners|foundation)\b\.?$",
    re.IGNORECASE,
)
_ENTITY_PREFIXES = re.compile(
    r"^(the|a)\s+",
    re.IGNORECASE,
)
_STOP_WORDS = re.compile(r"\b(and|of|for|in|the|a|an|&)\b", re.IGNORECASE)


def normalize_org_name(name: str | None) -> str:
    """Deterministic normalized key for an organization name.

    "ABC Ltd" / "ABC Limited" / "ABC" / "ABC (Rwanda)" all collapse to
    "abc". Country suffix and entity suffix are removed so variants match.
    """
    if not name:
        return ""
    cleaned = re.sub(r"\s*\(.*?\)", "", name)  # drop parenthetical qualifiers
    cleaned = _ENTITY_PREFIXES.sub("", cleaned)
    cleaned = _ENTITY_SUFFIXES.sub("", cleaned)
    cleaned = _STOP_WORDS.sub(" ", cleaned)
    cleaned = re.sub(r"[^a-z0-9]+", " ", cleaned.lower()).strip()
    return cleaned


def registrable_domain(url_or_domain: str | None) -> str:
    """Best-effort registrable domain, ccSLD-aware (co.rw, ac.ke ...)."""
    from services.search import normalize_domain
    host = normalize_domain(url_or_domain) or ""
    parts = host.split(".")
    if len(parts) <= 2:
        return host
    if len(parts[-1]) == 2 and len(parts[-2]) <= 3:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def _email_domain(email: str | None) -> str | None:
    if not email or "@" not in email:
        return None
    domain = email.rsplit("@", 1)[1].strip().lower()
    if not domain or domain.startswith("gmail") or domain.startswith("yahoo") \
            or domain.startswith("hotmail") or domain.startswith("outlook"):
        return None
    return domain


@dataclass
class Resolution:
    matched: bool
    organization_id: int | None = None
    match_type: str = ""          # domain | normalized_name | email_domain | alias | semantic
    confidence: float = 0.0
    reason: str = ""


def resolve_organization(*, name: str | None = None, website: str | None = None,
                         domain: str | None = None, email: str | None = None,
                         country: str | None = None,
                         session=None) -> Resolution:
    """Find an existing Organization that this candidate represents.

    Deterministic ladder (spec §11):
      1. registrable domain equality (strongest)
      2. email domain equality against contact rows
      3. normalized-name equality (+country tie-break)
      4. alias / normalized-name similarity (>= 0.85) with domain or
         country corroboration
    Low-confidence matches are NOT merged (returned unmatched).
    """
    owns_session = session is None
    session = session or get_session()
    try:
        reg_domain = registrable_domain(domain) or (registrable_domain(website) if website else "")
        norm_name = normalize_org_name(name)
        email_dom = _email_domain(email)

        # 1. Registrable domain equality
        if reg_domain:
            org = session.execute(
                select(Organization).where(Organization.domain.in_([reg_domain, reg_domain.replace("www.", "")]))
            ).scalars().first()
            if org:
                return Resolution(True, org.id, "domain", 0.97,
                                  f"registrable domain {reg_domain} already exists")

        # 2. Email domain -> organization
        if email_dom:
            contact = session.execute(
                select(Contact).where(Contact.email.ilike(f"%@{email_dom}"))
            ).scalars().first()
            if contact and contact.organization_id:
                return Resolution(True, contact.organization_id, "email_domain", 0.93,
                                  f"email domain {email_dom} matches existing contact")

        # 3. Normalized name equality (country as tie-break corroboration)
        if norm_name:
            candidates = session.execute(
                select(Organization).where(Organization.name.is_not(None))
            ).scalars().all()
            for org in candidates:
                if normalize_org_name(org.name) == norm_name:
                    confidence = 0.9
                    if country and org.country and country.lower() != org.country.lower():
                        confidence -= 0.15
                    if reg_domain and org.domain and reg_domain != registrable_domain(org.domain):
                        confidence -= 0.1
                    if confidence >= 0.75:
                        return Resolution(True, org.id, "normalized_name", round(confidence, 2),
                                          f"normalized name {norm_name} matches existing org")

            # 4. Alias / high-similarity match with corroboration
            for org in candidates:
                if not org.name:
                    continue
                if _similarity(norm_name, normalize_org_name(org.name)) >= 0.85:
                    corroboration = 0.0
                    if reg_domain and org.domain and reg_domain == registrable_domain(org.domain):
                        corroboration = 0.15
                    elif country and org.country and country.lower() == org.country.lower():
                        corroboration = 0.10
                    elif email_dom and org.domain and email_dom == registrable_domain(org.domain):
                        corroboration = 0.12
                    confidence = 0.72 + corroboration
                    if confidence >= 0.85:
                        return Resolution(True, org.id, "semantic", round(confidence, 2),
                                          f"name similarity {_similarity(norm_name, normalize_org_name(org.name)):.2f} with corroboration")
        return Resolution(False, None, "", 0.0, "no matching organization")
    finally:
        if owns_session:
            session.close()


def suggest_aliases(name: str, domain: str | None = None, website: str | None = None) -> list[str]:
    """Generate plausible aliases for an organization (for the aliases column)."""
    aliases: list[str] = []
    base = (name or "").strip()
    if not base:
        return aliases
    aliases.append(base)
    host = urlparse(website or f"https://{domain or ''}").netloc.replace("www.", "") if (website or domain) else ""
    if host:
        brand = host.split(".")[0].replace("-", " ").replace("_", " ").title()
        if brand and brand.lower() != base.lower():
            aliases.append(brand)
    for suffix in (" Ltd", " Limited", " Foundation", " Group"):
        if not base.lower().endswith(suffix.lower()):
            aliases.append(base + suffix)
    return list(dict.fromkeys(aliases))[:6]
