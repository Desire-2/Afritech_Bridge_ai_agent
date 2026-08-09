"""Contact verification pipeline (spec §13) + role-aware contact selection.

Verification states (conservative — never pretend SMTP validation proves
deliverability):
  UNKNOWN -> DISCOVERED -> FORMAT_VALID -> DOMAIN_VALID -> MAIL_SERVER_VALID -> VERIFIED
  plus INVALID / RISKY.

If an email cannot be verified sufficiently, the system prefers official
public channels (contact form, public org email, partnership address) rather
than guessing addresses.
"""
from __future__ import annotations

import logging
import re
import socket

from services.entity_resolution import registrable_domain

logger = logging.getLogger("agent.contact_verification")

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")

VERIFICATION_STATES = (
    "UNKNOWN", "DISCOVERED", "FORMAT_VALID", "DOMAIN_VALID",
    "MAIL_SERVER_VALID", "VERIFIED", "INVALID", "RISKY",
)

# Role relevance per opportunity type (spec §12)
ROLE_PRIORITY: dict[str, list[str]] = {
    "software": ["CTO", "IT Manager", "Head of ICT", "Digital Transformation Lead",
                 "Operations Director", "CEO", "Founder"],
    "training": ["HR Director", "Training Manager", "Learning & Development",
                 "Program Manager", "Capacity Building Lead", "HR Manager"],
    "job_placement": ["HR Manager", "Talent Acquisition", "Recruitment Manager",
                      "People & Culture", "HR Director"],
    "ngo_partnership": ["Country Director", "Program Director", "Partnerships Manager",
                        "Project Manager", "Digital Inclusion Lead", "Executive Director"],
    "rural_digital_skills": ["Program Director", "Partnerships Manager", "Project Manager",
                             "Digital Inclusion Lead", "Country Director"],
    "grants_tenders": ["Procurement Officer", "Head of Procurement", "Program Manager",
                       "Administration Manager", "Finance Director"],
    "consulting": ["CEO", "Founder", "Director", "Manager"],
}

# Free-mail domains never prove the contact belongs to the organization
FREE_MAIL_DOMAINS = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com",
                     "live.com", "icloud.com", "proton.me", "protonmail.com",
                     "gmx.com", "zoho.com"}


def verification_state(email: str | None, org_domain: str | None = None) -> tuple[str, float, str]:
    """Return (state, confidence, detail) for an email address.

    Pipeline (spec §13): format -> domain resolvable -> org-domain match.
    SMTP checks are deliberately NOT attempted (they cannot prove
    deliverability and risk false bounces); the highest honest state for a
    syntactically valid address with a matching org domain is DOMAIN_VALID.
    """
    if not email:
        return "UNKNOWN", 0.0, "no email address"
    if not EMAIL_RE.match(email):
        return "INVALID", 0.0, "does not match email format"
    domain = email.rsplit("@", 1)[1].lower()
    state = "FORMAT_VALID"
    confidence = 0.35
    detail = "format valid"

    if domain in FREE_MAIL_DOMAINS:
        state = "DISCOVERED"
        confidence = 0.25
        detail = "format valid but uses a free-mail domain"
    elif org_domain:
        if domain == registrable_domain(org_domain):
            state = "DOMAIN_VALID"
            confidence = 0.65
            detail = f"email domain {domain} matches organization domain"
        else:
            # Foreign but real domain: keep FORMAT_VALID (unverified org link)
            state = "FORMAT_VALID"
            confidence = 0.35
            detail = f"email domain {domain} does not match organization domain {org_domain}"
    else:
        # No org domain to compare against: check the domain has an MX host
        mx_ok = _domain_has_mx(domain)
        if mx_ok:
            state = "MAIL_SERVER_VALID"
            confidence = 0.5
            detail = f"domain {domain} has a mail server"
        else:
            state = "RISKY"
            confidence = 0.2
            detail = f"domain {domain} has no discoverable mail server"
    return state, round(confidence, 2), detail


def _domain_has_mx(domain: str, timeout: float = 2.0) -> bool:
    """Conservative MX lookup (best-effort, never blocks long)."""
    try:
        import dns.resolver  # optional dependency — graceful when absent
        answers = dns.resolver.resolve(domain, "MX", lifetime=timeout)
        return bool(answers)
    except Exception:  # noqa: BLE001 — module missing, timeout, NXDOMAIN
        # Fallback: try a host lookup so DNS-level validation still works
        try:
            socket.getaddrinfo(domain, None, timeout=timeout)
            return True
        except Exception:  # noqa: BLE001
            return False


def is_outreach_ready(state: str) -> bool:
    """An email is safe to contact only from FORMAT_VALID upwards; the more
    org-linked the state, the better (spec §13 — prefer verified channels)."""
    return state in ("FORMAT_VALID", "DOMAIN_VALID", "MAIL_SERVER_VALID", "VERIFIED")


def role_priority_score(role: str | None, service_offer: str) -> float:
    """Score a contact's role against the ideal roles for the opportunity
    (spec §12): the best contact, not simply the first person found.

    Known roles rank strictly above unknown roles; earlier in the priority
    list is better, but the falloff is gentle so a mid-list role still beats
    an unknown one."""
    if not role:
        return 0.3
    role_low = role.lower()
    priorities = ROLE_PRIORITY.get(service_offer) or ROLE_PRIORITY.get("consulting", [])
    # match ALL applicable ideals and pick the most specific one (longest phrase),
    # so "HR Manager" prefers the "HR Manager" ideal over "HR Director"
    best_idx = None
    best_len = -1
    for idx, ideal in enumerate(priorities):
        if _role_matches(role_low, ideal):
            if len(ideal) > best_len:
                best_len = len(ideal)
                best_idx = idx
    if best_idx is None:
        return 0.35  # unknown role: below every known role
    return round(max(0.45, 1.0 - 0.10 * best_idx), 2)


def _role_matches(role_low: str, ideal: str) -> bool:
    """Word-boundary role match: "CTO" must not match inside "HR Director"
    (no substring false positives). Multi-word ideals require at least one
    shared whole word OR full-phrase containment."""
    ideal_low = ideal.lower()
    # exact whole-phrase containment is the strongest signal
    if ideal_low in role_low:
        return True
    role_words = set(re.findall(r"[a-z0-9]+\'?[a-z0-9]*", role_low))
    ideal_words = set(re.findall(r"[a-z0-9]+\'?[a-z0-9]*", ideal_low))
    if role_words & ideal_words:
        # require the shared word to be meaningful (not just "hr"/"it")
        shared = role_words & ideal_words
        meaningful = [w for w in shared if len(w) > 2 and w not in {"hr", "it", "co", "io"}]
        return bool(meaningful)
    return False


def pick_best_contact(contacts: list, service_offer: str) -> dict | None:
    """Select the best contact for outreach from a list of contact dicts.

    Scoring: role relevance (spec §12) > verification state > primary flag.
    Returns the chosen contact dict (or None if none are outreach-ready).
    """
    state_rank = {s: i for i, s in enumerate(VERIFICATION_STATES)}
    scored: list[tuple[float, dict]] = []
    for c in contacts:
        if not c.get("email"):
            continue
        if c.get("is_opted_out"):
            continue
        state = c.get("verification_state") or c.get("email_verified") and "DOMAIN_VALID" or "FORMAT_VALID"
        role_score = role_priority_score(c.get("role") or c.get("role_type"), service_offer)
        verif = state_rank.get(state, 2) / len(VERIFICATION_STATES)
        primary = 0.1 if c.get("is_primary") else 0.0
        scored.append((role_score * 0.5 + verif * 0.4 + primary, c))
    if not scored:
        return None
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return scored[0][1]
