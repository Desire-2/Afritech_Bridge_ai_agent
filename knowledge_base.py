"""Loader for the versioned approved AfriTech Bridge knowledge base (spec §27).

The knowledge base is the single source of truth for the AI agent. Outreach
generation and the anti-hallucination validator both read from here.
"""
from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

import yaml
from sqlalchemy import select

from config import BASE_DIR
from database import get_session
from models import KnowledgeEntry

logger = logging.getLogger("agent.knowledge_base")

KB_PATH = BASE_DIR / "data" / "knowledge_base.yaml"


@lru_cache
def load_knowledge_base() -> dict:
    """Load the YAML knowledge base once per process.

    A missing file must never block startup (spec §38): without approved claims
    the agent stays silent — the compliance validator blocks all outreach —
    while the operator is warned to deploy data/knowledge_base.yaml.
    """
    if not KB_PATH.exists():
        logger.warning(
            "Knowledge base file not found at %s — starting with an EMPTY knowledge "
            "base (outreach will be blocked). Ensure data/knowledge_base.yaml is "
            "committed and deployed.", KB_PATH,
        )
        return {}
    with open(KB_PATH, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    logger.info("Knowledge base loaded: v%s approved by %s", data.get("version"), data.get("approved_by"))
    return data


def get_kb() -> dict:
    return load_knowledge_base()


def get_company() -> dict:
    return get_kb().get("company", {})


def get_services() -> dict:
    return get_kb().get("services", {})


def get_portfolio() -> list:
    return get_kb().get("portfolio", [])


def get_outreach_rules() -> dict:
    return get_kb().get("outreach_rules", {})


def allowed_claims() -> list[str]:
    """Flattened list of everything the agent is allowed to state."""
    kb = get_kb()
    claims: list[str] = []
    company = kb.get("company", {})
    claims.append(company.get("about", ""))
    claims.append(company.get("tagline", ""))
    for svc in kb.get("services", {}).values():
        claims.append(svc.get("description", ""))
        claims.extend(svc.get("offerings", []) or [])
        claims.extend(svc.get("capabilities", []) or [])
        claims.append(svc.get("name", ""))
    for p in kb.get("portfolio", []):
        claims.append(p.get("name", ""))
        claims.append(p.get("description", ""))
    return [c for c in claims if c]


def forbidden_claim_terms() -> list[str]:
    """Terms that must never appear in outreach unless in the KB."""
    rules = get_outreach_rules()
    return [str(t) for t in rules.get("never_claim", [])]


def sync_knowledge_to_db() -> int:
    """Sync the YAML KB into the KnowledgeEntry table (versioned audit trail)."""
    kb = get_kb()
    session = get_session()
    count = 0
    try:
        existing = {e.key: e for e in session.execute(select(KnowledgeEntry)).scalars()}
        for category, block in kb.items():
            if isinstance(block, str):
                _upsert_entry(session, existing, f"{category}", category, block, kb.get("version"), kb.get("approved_by"))
                count += 1
            elif isinstance(block, dict):
                for key, value in block.items():
                    content = yaml.safe_dump(value, allow_unicode=True).strip()
                    _upsert_entry(session, existing, f"{category}.{key}", category, content, kb.get("version"), kb.get("approved_by"))
                    count += 1
            elif isinstance(block, list):
                content = yaml.safe_dump(block, allow_unicode=True).strip()
                _upsert_entry(session, existing, f"{category}", category, content, kb.get("version"), kb.get("approved_by"))
                count += 1
        session.commit()
    except Exception:  # noqa: BLE001
        session.rollback()
        logger.exception("Failed to sync knowledge base to DB")
        raise
    finally:
        session.close()
    return count


def _upsert_entry(session, existing, key, category, content, version, approved_by) -> None:
    entry = existing.get(key)
    if entry is None:
        entry = KnowledgeEntry(key=key, category=category, content=content,
                               version=version or "1", status="approved",
                               approved_by=approved_by or "management")
        session.add(entry)
    else:
        entry.content = content
        entry.category = category
        entry.version = version or entry.version
        entry.approved_by = approved_by or entry.approved_by
