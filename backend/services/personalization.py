"""Personalization engine (spec §11) — every message generated from research."""
from __future__ import annotations

import logging

import yaml

from knowledge_base import get_kb, get_portfolio
from services.ai_client import ai_client

logger = logging.getLogger("agent.personalization")

SERVICE_DESCRIPTIONS = {
    "software": "custom software development — websites, web applications, business systems, LMS platforms, dashboards and digital transformation",
    "training": "practical digital and tech skills training — Microsoft Excel and data skills, web development, software engineering, AI skills and digital productivity",
    "job_placement": "connecting trained and skilled talent with employment opportunities through our job portal and talent ecosystem",
    "rural_digital_skills": "digital literacy and community technology training for rural and underserved communities, delivered with partners",
    "advertising": "recruitment visibility and advertising on our jobs platform",
    "opportunity_intelligence": "technology education, software development, job placement and digital skills partnerships",
    "consulting": "technology and skills-development partnership",
}


def build_outreach_email(profile: dict, org_name: str, contact_name: str | None,
                         service_offer: str, decision_maker_role: str | None,
                         message_strategy: str | None = None) -> dict:
    """Generate a personalized outreach message from the research profile.

    Structure (spec §11/§27/§28):
      Research observation -> Problem/value hypothesis -> Contact role ->
      Matched message strategy -> Specific value proposition -> CTA
    The message strategy (problem-led, partnership-led, hiring-led, ...) is
    chosen from the evidence by the strategy engine (spec §28) — the pitch is
    matched to what the research found, never a generic software pitch.
    Returns {subject, body}.
    """
    from services.strategy_learning import select_message_strategy, strategy_hint

    kb = get_kb()
    company = kb.get("company", {})
    service_desc = SERVICE_DESCRIPTIONS.get(service_offer, SERVICE_DESCRIPTIONS["consulting"])
    portfolio = get_portfolio()

    # Evidence-derived observation (never fabricated)
    observation = _pick_observation(profile)
    pain_point = _pick_pain_point(profile)
    signals = profile.get("signals") or []
    org_type = profile.get("organization_type")
    if not message_strategy:
        message_strategy = select_message_strategy(service_offer, signals, org_type)
    hint = strategy_hint(message_strategy)

    greeting = f"Dear {contact_name}" if contact_name else "Hello"
    role_hint = f", {decision_maker_role}" if decision_maker_role else ""

    system = (
        "You write concise, professional B2B outreach emails for AfriTech Bridge, a "
        "technology and skills-development company in Rwanda (tech education, job "
        "placement, software development, rural digital skills). Rules: (1) reference "
        "a real observation about the prospect from the evidence; (2) never invent facts, "
        "prices, statistics, partnerships, clients, certifications; (3) maximum 160 words; "
        "(4) include a single clear call to action; (5) include a short opt-out sentence; "
        "(6) tone: helpful, specific, no hype. Return ONLY JSON {\"subject\": ..., \"body\": ...}."
    )
    user = (
        f"Prospect: {org_name}\nContact: {contact_name or 'unknown'}\n"
        f"Role: {decision_maker_role or 'unknown'}\n\n"
        f"Research observation: {observation}\nDetected need: {pain_point or 'unspecified'}\n"
        f"Message strategy: {message_strategy} ({hint})\n"
        f"Detected signals: {[s.get('signal_type') for s in signals][:5]}\n\n"
        f"Matched service: {service_desc}\n\n"
        f"Approved portfolio: {yaml.safe_dump(portfolio, allow_unicode=True)}\n"
        f"Approved about: {company.get('about', '')}\n"
        f"Contact email (for signature only): {company.get('contact_email', '')}"
    )
    data = ai_client.complete_json(system, user, cheap=False, temperature=0.6)
    subject = (data.get("subject") or f"Opportunity to support {org_name}")[:150]
    body = data.get("body") or _fallback_body(
        greeting, role_hint, org_name, observation, pain_point, service_desc, portfolio, company
    )
    if not any(w in body for w in ["unsubscribe", "stop future", "opt out", "no longer"]):
        body += "\n\n(You can reply to this email at any time to stop future messages.)"
    return {"subject": subject, "body": body}


def _pick_observation(profile: dict) -> str:
    for key in ["recent_announcements", "current_projects", "funding_signals", "evidence"]:
        items = profile.get(key) or []
        if items:
            item = items[0]
            if isinstance(item, dict):
                return item.get("title") or item.get("snippet") or item.get("claim") or str(item)
            return str(item)
    return f"{profile.get('organization', 'Your organization')} is active in its sector"


def _pick_pain_point(profile: dict) -> str:
    pts = profile.get("pain_points") or []
    if pts:
        return str(pts[0])
    needs = profile.get("technology_needs") or profile.get("training_needs") or []
    if needs:
        return str(needs[0])
    return ""


def _fallback_body(greeting: str, role_hint: str, org_name: str, observation: str,
                   pain_point: str, service_desc: str, portfolio: list, company: dict) -> str:
    lines = [
        f"{greeting}{role_hint},",
        "",
        f"I recently came across {org_name} and noticed that {observation}.",
    ]
    if pain_point:
        lines.append(f"That often means organizations like yours are looking for help with {pain_point}.")
    lines.append(
        f"AfriTech Bridge is a technology and skills-development company in Rwanda. "
        f"We offer {service_desc}. Our portfolio includes {', '.join(p['name'] for p in portfolio)}."
    )
    lines += [
        "",
        "Would a short conversation in the coming days be helpful? You can simply reply to this email.",
        "",
        "Best regards,",
        "AfriTech Bridge",
        company.get("contact_email", ""),
    ]
    return "\n".join(lines)
