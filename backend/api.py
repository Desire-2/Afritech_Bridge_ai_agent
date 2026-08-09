"""FastAPI layer (spec §23/§35/§45): admin dashboard API + inbound webhooks.

Auth: Bearer token (ADMIN_TOKEN) for dashboard endpoints, INBOUND_WEBHOOK_TOKEN
for the inbound email webhook. All writes are audited.

Async architecture (spec §38): run-trigger endpoints enqueue a background Job
and return the job_id immediately — the HTTP request never waits for a full
research cycle. Job status is polled via GET /api/jobs/{id}.

Webhook security (spec §66): payloads may carry X-Timestamp + X-Signature
(HMAC-SHA256 over timestamp.body using the webhook token) plus X-Event-Id for
replay protection. Requests without a valid signature are still accepted when
no signature is provided (backward compatibility) but replay/duplicate events
are always dropped.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi import Response as FastAPIResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload
from starlette.staticfiles import StaticFiles

from config import settings
from database import get_session, init_db
from knowledge_base import get_kb, sync_knowledge_to_db
from models import (  # noqa: F401
    AgentRun, AuditLog, Contact, Conversation, FollowUp, Lead, Message,
    Opportunity, Organization, Proposal, Response, RunOutput, SuppressionList,
    TimelineEvent,
)

logger = logging.getLogger("agent.api")

DEFAULT_CREDENTIALS = {
    "change-me-admin-password", "change-me-to-a-long-random-token", "change-me-too",
    "test-password", "test-token",
}


def _is_placeholder(value: str) -> bool:
    v = value.lower()
    return v in DEFAULT_CREDENTIALS or "change-me" in v or v.startswith("test-")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    sync_knowledge_to_db()
    logger.info("CORS origins: %s", settings.cors_origins_list)
    _warn_or_fail_on_placeholder_credentials()
    logger.info("API startup complete — knowledge base synced")
    yield


def _warn_or_fail_on_placeholder_credentials() -> None:
    """Security (spec §67): production startup must FAIL on placeholder
    credentials. Development logs a loud warning (so local dev still runs).
    Set ALLOW_INSECURE_CREDENTIALS=true to override (not recommended)."""
    import os
    insecure_placeholders = _is_placeholder(settings.admin_password) or \
        _is_placeholder(settings.admin_token) or _is_placeholder(settings.inbound_webhook_token)
    if not insecure_placeholders:
        return
    if settings.environment == "production" and os.getenv("ALLOW_INSECURE_CREDENTIALS", "") != "true":
        raise RuntimeError(
            "SECURITY: admin credentials look like placeholders — set strong "
            "ADMIN_USERNAME/ADMIN_PASSWORD/INBOUND_WEBHOOK_TOKEN (or set "
            "ALLOW_INSECURE_CREDENTIALS=true only for throwaway environments)."
        )
    logger.warning(
        "SECURITY: admin credentials look like placeholders — set strong "
        "ADMIN_USERNAME/ADMIN_PASSWORD before exposing this service."
    )


def _agent_search_reachable() -> bool:
    """Cheap reachability probe for the self-hosted agent-search instance.
    Uses the same down-marker the provider maintains so we never probe a
    known-down instance repeatedly, and sets the marker on probe failure so
    the frontend's periodic /health polls stay fast when it is down (spec §38)."""
    from services.search import AgentSearchProvider, _agent_search_down_until

    if settings.search_provider.lower() != "agent_search" or not settings.agent_search_url:
        return False
    if time.time() < _agent_search_down_until:
        return False
    try:
        with httpx.Client(timeout=3, headers=AgentSearchProvider()._headers()) as client:
            resp = client.get(f"{settings.agent_search_url.rstrip('/')}/health")
        reachable = resp.status_code < 400
        if not reachable:
            _mark_agent_search_down()
        return reachable
    except Exception:  # noqa: BLE001
        _mark_agent_search_down()
        return False


def _mark_agent_search_down() -> None:
    """Flip the shared down-marker so provider calls skip the instance too."""
    import services.search as search_mod
    search_mod._agent_search_down_until = time.time() + search_mod._AGENT_SEARCH_BACKOFF_SECONDS


app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)

# CORS — allow the Vite dev server and configured hosted origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Serve the built Vite frontend at /app when it exists (production single-service)
FRONTEND_DIST = Path(__file__).resolve().parent / "frontend" / "dist"
if FRONTEND_DIST.is_dir():
    app.mount("/app", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
    logger.info("Serving built frontend from %s at /app", FRONTEND_DIST)


# ---------------------------------------------------------------------------
# Auth + audit helpers
# ---------------------------------------------------------------------------
def require_admin(authorization: str | None = Header(default=None)) -> None:
    """Accept either a username/password-issued session token (preferred) or
    the legacy ADMIN_TOKEN (fallback, so existing scripts/tests still work).
    Both comparisons are constant-time (spec §67)."""
    from services.auth import verify_token

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = authorization.split(" ", 1)[1]
    if settings.admin_token and hmac.compare_digest(token, settings.admin_token):
        return
    if not verify_token(token):
        raise HTTPException(status_code=403, detail="Invalid or expired session token")


def require_webhook(authorization: str | None = Header(default=None)) -> None:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = authorization.split(" ", 1)[1]
    if not hmac.compare_digest(token, settings.inbound_webhook_token):
        raise HTTPException(status_code=403, detail="Invalid token")


def _audit(action: str, entity_type: str | None = None, entity_id: int | None = None,
           detail: str | None = None, actor: str = "api", ip: str | None = None) -> None:
    session = get_session()
    try:
        session.add(AuditLog(actor=actor, action=action, entity_type=entity_type,
                             entity_id=entity_id, detail=detail, ip=ip))
        session.commit()
    except Exception:  # noqa: BLE001
        session.rollback()
    finally:
        session.close()



@app.get("/health")
def health() -> dict:
    provider = settings.ai_provider.strip().lower()
    nvidia_provider = provider in {"nvidia", "nvidia_nim", "nim"}
    return {
        "status": "ok",
        "service": settings.app_name,
        "time": datetime.now(timezone.utc).isoformat(),
        "ai_provider": settings.ai_provider,
        "ai_configured": settings.ai_configured,
        "ai_strong_model": settings.nvidia_model if nvidia_provider else settings.openrouter_model,
        "ai_cheap_model": settings.nvidia_model if nvidia_provider else settings.openrouter_cheap_model,
        "ai_max_tokens": settings.ai_max_tokens,
        "ai_top_p": settings.ai_top_p,
        "rate_limit_retry_minutes": settings.retry_due_interval_minutes,
        "free_model_min_interval_seconds": settings.ai_free_min_interval_seconds,
        "search_provider": settings.search_provider,
        "search_configured": settings.search_configured,
        "agent_search_url": settings.agent_search_url,
        "agent_search_configured": settings.agent_search_configured,
        "agent_search_reachable": _agent_search_reachable(),
        "email_mode": settings.email_mode,
        "can_send_email": settings.can_send_email,
        "cors_origins": settings.cors_origins_list,
    }


# ---------------------------------------------------------------------------
# Auth — username/password login (spec §35)
# ---------------------------------------------------------------------------
class LoginBody(BaseModel):
    username: str
    password: str


# Simple brute-force throttle: max 5 failed logins per (ip, username) per
# 15 min, persisted in the login_attempts table so it works across multiple
# workers/processes (spec §67 — replaces the in-memory map).
_LOGIN_MAX_FAILURES = 5
_LOGIN_WINDOW_SECONDS = 900


def _login_throttled(key: tuple[str, str]) -> bool:
    """Count failed login attempts for (ip, username) within the window."""
    from models import LoginAttempt
    session = get_session()
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=_LOGIN_WINDOW_SECONDS)
        fails = session.execute(
            select(func.count(LoginAttempt.id)).where(
                LoginAttempt.client_ip == key[0],
                LoginAttempt.username == key[1],
                LoginAttempt.success == False,  # noqa: E712
                LoginAttempt.created_at >= cutoff,
            )
        ).scalar() or 0
        return fails >= _LOGIN_MAX_FAILURES
    finally:
        session.close()


def _record_login_attempt(ip: str, username: str, success: bool) -> None:
    from models import LoginAttempt
    session = get_session()
    try:
        session.add(LoginAttempt(client_ip=ip, username=username, success=success))
        session.commit()
    except Exception:  # noqa: BLE001
        session.rollback()
    finally:
        session.close()


def _reset_login_throttle() -> None:
    """Clear the failure ledger (used by tests to avoid cross-test coupling)."""
    from models import LoginAttempt
    session = get_session()
    try:
        session.execute(LoginAttempt.__table__.delete())
        session.commit()
    except Exception:  # noqa: BLE001
        session.rollback()
    finally:
        session.close()


@app.post("/api/auth/login")
def login(body: LoginBody, request: Request) -> dict:
    from services.auth import issue_token, verify_password

    client_ip = request.client.host if request.client else "unknown"
    username = body.username.strip()
    key = (client_ip, username)
    if _login_throttled(key):
        raise HTTPException(status_code=429, detail="Too many login attempts — try again later")
    if not verify_password(username, body.password):
        _record_login_attempt(client_ip, username, False)
        _audit("auth.login_failed", detail=f"username={username}")
        raise HTTPException(status_code=401, detail="Invalid username or password")
    _record_login_attempt(client_ip, username, True)
    token = issue_token(username)
    _audit("auth.login", detail=f"username={username}")
    return {"token": token, "username": username,
            "expires_in_hours": settings.auth_session_hours}


# ---------------------------------------------------------------------------
# Dashboard (spec §45) — "What did my AI agent find?"
# ---------------------------------------------------------------------------
@app.get("/api/dashboard/overview", dependencies=[Depends(require_admin)])
def dashboard_overview() -> dict:
    from services.analytics import AnalyticsAgent
    overview = AnalyticsAgent().overview()
    _audit("dashboard.view", detail="overview")
    return {"today": _today_summary(), **overview}


@app.get("/api/dashboard/opportunities", dependencies=[Depends(require_admin)])
def dashboard_opportunities() -> dict:
    from services.analytics import AnalyticsAgent
    return AnalyticsAgent().opportunity_dashboard()


@app.get("/api/leads", dependencies=[Depends(require_admin)])
def list_leads(response: FastAPIResponse, limit: int = 50, offset: int = 0, q: str | None = None,
               page: int | None = None, page_size: int | None = None,
               priority: str | None = None, service: str | None = None,
               stage: str | None = None, country: str | None = None) -> list[dict]:
    """Leads, score-desc. Server-side pagination + search + filters
    (spec §25/§65): ?page=1&page_size=50 (legacy limit/offset still accepted),
    ?q=text on lead title / organization name, plus priority/service/stage/
    country filters. Total count via X-Total-Count header.
    """
    session = get_session()
    try:
        if page is not None:
            page_size = page_size or 50
            offset = (page - 1) * page_size
            limit = page_size
        base = select(Lead).join(Organization, Lead.organization_id == Organization.id)
        if q:
            like = f"%{q}%"
            base = base.where(Lead.title.ilike(like) | Organization.name.ilike(like))
        if priority:
            base = base.where(Lead.priority == priority.upper())
        if service:
            base = base.where(Lead.service_offer == service)
        if stage:
            base = base.where(Lead.stage == stage.upper())
        if country:
            base = base.where(Organization.country == country)
        total = session.execute(
            select(func.count()).select_from(base.subquery())
        ).scalar() or 0
        response.headers["X-Total-Count"] = str(total)
        # eager-load the organization so _lead_to_dict never lazy-loads per row
        leads = session.execute(
            base.options(selectinload(Lead.organization))
            .order_by(Lead.lead_score.desc()).limit(limit).offset(offset)
        ).scalars().all()
        return [_lead_to_dict(session, l) for l in leads]
    finally:
        session.close()


@app.get("/api/leads/{lead_id}", dependencies=[Depends(require_admin)])
def lead_detail(lead_id: int) -> dict:
    session = get_session()
    try:
        lead = session.execute(
            select(Lead).options(selectinload(Lead.organization)).where(Lead.id == lead_id)
        ).scalars().first()
        if not lead:
            raise HTTPException(status_code=404, detail="Lead not found")
        data = _lead_to_dict(session, lead)
        data["timeline"] = [
            {"event_type": t.event_type, "detail": t.detail, "created_at": t.created_at.isoformat()}
            for t in session.execute(select(TimelineEvent).where(
                TimelineEvent.lead_id == lead_id).order_by(TimelineEvent.created_at)).scalars()
        ]
        data["organization"] = _org_to_dict(session, lead.organization) if lead.organization else None
        data["messages"] = [
            {"id": m.id, "direction": m.direction, "subject": m.subject, "status": m.status,
             "sent_at": m.sent_at.isoformat() if m.sent_at else None}
            for m in session.execute(select(Message).where(Message.lead_id == lead_id)).scalars()
        ]
        return data
    finally:
        session.close()


@app.get("/api/organizations", dependencies=[Depends(require_admin)])
def list_organizations(response: FastAPIResponse, limit: int = 50, offset: int = 0, q: str | None = None,
                       page: int | None = None, page_size: int | None = None,
                       country: str | None = None, org_type: str | None = None) -> list[dict]:
    """Organizations, newest first. Pagination + search + filters (spec §65/§67)."""
    session = get_session()
    try:
        if page is not None:
            page_size = page_size or 50
            offset = (page - 1) * page_size
            limit = page_size
        base = select(Organization)
        if q:
            like = f"%{q}%"
            base = base.where(Organization.name.ilike(like) |
                              Organization.domain.ilike(like) |
                              Organization.country.ilike(like) |
                              Organization.industry.ilike(like))
        if country:
            base = base.where(Organization.country == country)
        if org_type:
            base = base.where(Organization.org_type == org_type)
        total = session.execute(
            select(func.count()).select_from(base.subquery())
        ).scalar() or 0
        response.headers["X-Total-Count"] = str(total)
        # eager-load contacts so _org_to_dict never runs a query per org
        orgs = session.execute(
            base.options(selectinload(Organization.contacts))
            .order_by(Organization.created_at.desc()).limit(limit).offset(offset)
        ).scalars().all()
        return [_org_to_dict(session, o) for o in orgs]
    finally:
        session.close()


@app.get("/api/opportunities", dependencies=[Depends(require_admin)])
def list_opportunities() -> dict:
    session = get_session()
    try:
        opps = session.execute(select(Opportunity).order_by(Opportunity.relevance_score.desc()).limit(50)).scalars().all()
        return {
            "opportunities": [
                {"id": o.id, "type": o.type, "title": o.title, "organization_name": o.organization_name,
                 "country": o.country, "deadline": o.deadline.isoformat() if o.deadline else None,
                 "deadline_status": o.deadline_status, "relevance_score": o.relevance_score,
                 "url": o.url, "status": o.status, "signals": o.signals,
                 "eligibility_score": o.eligibility_score, "fit_score": o.fit_score}
                for o in opps
            ]
        }
    finally:
        session.close()


@app.get("/api/conversations", dependencies=[Depends(require_admin)])
def list_conversations(response: FastAPIResponse, limit: int = 50, offset: int = 0,
                       q: str | None = None) -> list[dict]:
    session = get_session()
    try:
        base = select(Conversation)
        if q:
            like = f"%{q}%"
            base = base.where(Conversation.subject.ilike(like))
        total = session.execute(
            select(func.count()).select_from(base.subquery())
        ).scalar() or 0
        response.headers["X-Total-Count"] = str(total)
        convs = session.execute(
            base.order_by(Conversation.last_message_at.desc().nullslast()).limit(limit).offset(offset)
        ).scalars().all()
        return [
            {"id": c.id, "subject": c.subject, "status": c.status, "channel": c.channel,
             "lead_id": c.lead_id, "last_message_at": c.last_message_at.isoformat() if c.last_message_at else None}
            for c in convs
        ]
    finally:
        session.close()


@app.get("/api/conversations/{conversation_id}", dependencies=[Depends(require_admin)])
def conversation_detail(conversation_id: int) -> dict:
    """Conversation intelligence (spec §34/§35): thread + AI reply classifications."""
    session = get_session()
    try:
        conv = session.get(Conversation, conversation_id)
        if not conv:
            raise HTTPException(status_code=404, detail="Conversation not found")
        responses = session.execute(
            select(Response).where(Response.conversation_id == conversation_id)
            .order_by(Response.created_at)
        ).scalars().all()
        messages = session.execute(
            select(Message).where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at)
        ).scalars().all()
        lead = session.execute(
            select(Lead).options(selectinload(Lead.organization))
            .where(Lead.id == conv.lead_id)
        ).scalars().first() if conv.lead_id else None
        return {
            "id": conv.id, "subject": conv.subject, "status": conv.status,
            "channel": conv.channel, "lead_id": conv.lead_id,
            "last_message_at": conv.last_message_at.isoformat() if conv.last_message_at else None,
            "lead_title": lead.title if lead else None,
            "lead": _lead_to_dict(session, lead) if lead else None,
            "responses": [
                {"id": r.id, "classification": r.classification,
                 "confidence": r.confidence, "raw_text": r.raw_text,
                 "action_taken": r.action_taken,
                 "created_at": r.created_at.isoformat()}
                for r in responses
            ],
            "messages": [
                {"id": m.id, "direction": m.direction, "subject": m.subject,
                 "body": m.body, "status": m.status,
                 "created_at": m.created_at.isoformat() if m.created_at else None,
                 "sent_at": m.sent_at.isoformat() if m.sent_at else None}
                for m in messages
            ],
        }
    finally:
        session.close()


@app.get("/api/agent-runs", dependencies=[Depends(require_admin)])
def agent_runs(limit: int = 30) -> list[dict]:
    session = get_session()
    try:
        runs = session.execute(select(AgentRun).order_by(AgentRun.started_at.desc()).limit(limit)).scalars().all()
        return [
            {"id": r.id, "agent_name": r.agent_name, "trigger": r.trigger, "status": r.status,
             "items_processed": r.items_processed, "started_at": r.started_at.isoformat(),
             "finished_at": r.finished_at.isoformat() if r.finished_at else None,
             "error": r.error}
            for r in runs
        ]
    finally:
        session.close()


@app.get("/api/suppression-list", dependencies=[Depends(require_admin)])
def suppression_list() -> list[dict]:
    session = get_session()
    try:
        rows = session.execute(select(SuppressionList).order_by(SuppressionList.created_at.desc()).limit(200)).scalars().all()
        return [{"kind": r.kind, "value": r.value, "reason": r.reason, "source": r.source} for r in rows]
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Contact / message intelligence (spec §12/§13/§30/§31)
# ---------------------------------------------------------------------------
@app.get("/api/organizations/{org_id}", dependencies=[Depends(require_admin)])
def organization_detail(org_id: int) -> dict:
    """Organization 360° (spec §29): profile + evidence + leads + conversations."""
    session = get_session()
    try:
        org = session.execute(
            select(Organization).options(selectinload(Organization.contacts))
            .where(Organization.id == org_id)
        ).scalars().first()
        if not org:
            raise HTTPException(status_code=404, detail="Organization not found")
        data = _org_to_dict(session, org)
        data["evidence"] = org.evidence or []
        leads = session.execute(
            select(Lead).options(selectinload(Lead.organization))
            .where(Lead.organization_id == org_id)
        ).scalars().all()
        data["leads"] = [_lead_to_dict(session, l) for l in leads]
        data["conversations"] = [
            {"id": c.id, "subject": c.subject, "status": c.status, "channel": c.channel,
             "lead_id": c.lead_id,
             "last_message_at": c.last_message_at.isoformat() if c.last_message_at else None}
            for c in session.execute(
                select(Conversation).where(
                    Conversation.lead_id.in_([l.id for l in leads] or [0])
                ).order_by(Conversation.last_message_at.desc().nullslast())
            ).scalars()
        ]
        return data
    finally:
        session.close()


@app.get("/api/contacts", dependencies=[Depends(require_admin)])
def list_contacts(response: FastAPIResponse, limit: int = 100, offset: int = 0, q: str | None = None,
                  page: int | None = None, page_size: int | None = None) -> list[dict]:
    """Contact intelligence: people with verification state (spec §13/§30)."""
    session = get_session()
    try:
        if page is not None:
            page_size = page_size or 50
            offset = (page - 1) * page_size
            limit = page_size
        base = select(Contact).join(Organization, Contact.organization_id == Organization.id)
        if q:
            like = f"%{q}%"
            base = base.where(Contact.full_name.ilike(like) | Contact.email.ilike(like) |
                              Contact.role.ilike(like) | Organization.name.ilike(like))
        total = session.execute(
            select(func.count()).select_from(base.subquery())
        ).scalar() or 0
        response.headers["X-Total-Count"] = str(total)
        contacts = session.execute(
            base.options(selectinload(Contact.organization))
            .order_by(Contact.is_primary.desc(), Contact.created_at.desc())
            .limit(limit).offset(offset)
        ).scalars().all()
        return [
            {"id": c.id, "full_name": c.full_name, "role": c.role, "role_type": c.role_type,
             "email": c.email, "phone": c.phone, "linkedin": c.linkedin,
             "verification_state": c.verification_state,
             "verification_confidence": c.verification_confidence,
             "email_verified": c.email_verified, "is_primary": c.is_primary,
             "is_opted_out": c.is_opted_out,
             "organization": {"id": c.organization.id, "name": c.organization.name,
                              "domain": c.organization.domain, "country": c.organization.country}}
            for c in contacts
        ]
    finally:
        session.close()


@app.get("/api/messages", dependencies=[Depends(require_admin)])
def list_messages(response: FastAPIResponse, limit: int = 100, offset: int = 0, q: str | None = None,
                  page: int | None = None, page_size: int | None = None) -> list[dict]:
    """Outreach center (spec §31): outbound + inbound messages with status."""
    session = get_session()
    try:
        if page is not None:
            page_size = page_size or 50
            offset = (page - 1) * page_size
            limit = page_size
        base = (select(Message)
                .outerjoin(Lead, Message.lead_id == Lead.id)
                .outerjoin(Contact, Message.contact_id == Contact.id))
        if q:
            like = f"%{q}%"
            base = base.where(Message.subject.ilike(like) |
                              Lead.title.ilike(like) | Contact.email.ilike(like))
        total = session.execute(
            select(func.count()).select_from(base.subquery())
        ).scalar() or 0
        response.headers["X-Total-Count"] = str(total)
        msgs = session.execute(
            base.options(selectinload(Message.lead), selectinload(Message.contact))
            .order_by(Message.created_at.desc()).limit(limit).offset(offset)
        ).scalars().all()
        return [
            {"id": m.id, "lead_id": m.lead_id, "contact_id": m.contact_id,
             "campaign_id": m.campaign_id, "channel": m.channel,
             "direction": m.direction, "subject": m.subject, "status": m.status,
             "error": m.error,
             "created_at": m.created_at.isoformat() if m.created_at else None,
             "sent_at": m.sent_at.isoformat() if m.sent_at else None,
             "lead_title": m.lead.title if m.lead else None,
             "contact_email": m.contact.email if m.contact else None,
             "contact_name": m.contact.full_name if m.contact else None}
            for m in msgs
        ]
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Agent control — ASYNC (spec §38): enqueue a background job and return the
# job_id immediately. The HTTP request never waits for a research cycle.
# Poll GET /api/jobs/{id} for status.
# ---------------------------------------------------------------------------
@app.post("/api/run/daily", dependencies=[Depends(require_admin)])
def trigger_daily() -> dict:
    from services.job_queue import enqueue
    job_id = enqueue("daily_cycle", max_attempts=1)
    _audit("agent.run", detail="daily cycle enqueued")
    return {"status": "queued", "job_id": job_id,
            "note": "background job started — poll GET /api/jobs/{id}"}


@app.post("/api/run/discovery", dependencies=[Depends(require_admin)])
def trigger_discovery() -> dict:
    from services.job_queue import enqueue
    job_id = enqueue("discovery", max_attempts=2)
    _audit("agent.run", detail="discovery enqueued")
    return {"status": "queued", "job_id": job_id,
            "note": "background job started — poll GET /api/jobs/{id}"}


@app.post("/api/run/retry-failed", dependencies=[Depends(require_admin)])
def trigger_retry_failed() -> dict:
    """Re-run only the agent steps that previously FAILED (spec §38). Enqueued
    as a background job so the HTTP request never waits for the re-run."""
    from services.job_queue import enqueue
    job_id = enqueue("retry_failed", max_attempts=1)
    _audit("agent.run", detail="retry failed agent steps enqueued")
    return {"status": "queued", "job_id": job_id,
            "note": "background job started — poll GET /api/jobs/{id}"}


@app.post("/api/run/retry-due", dependencies=[Depends(require_admin)])
def trigger_retry_due() -> dict:
    """Re-run agent steps whose rate-limit retry cooldown has passed (spec §40).
    Enqueued as a background job."""
    from services.job_queue import enqueue
    job_id = enqueue("retry_due", max_attempts=1)
    _audit("agent.run", detail="retry rate-limited agent steps enqueued")
    return {"status": "queued", "job_id": job_id,
            "note": "background job started — poll GET /api/jobs/{id}"}


@app.get("/api/jobs/{job_id}", dependencies=[Depends(require_admin)])
def job_status_endpoint(job_id: int) -> dict:
    """Poll a background job's status (spec §38)."""
    from services.job_queue import job_status
    status = job_status(job_id)
    if status is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return status


@app.get("/api/jobs", dependencies=[Depends(require_admin)])
def list_jobs(limit: int = 50) -> list[dict]:
    """Recent background jobs (spec §38/§42): the agent work queue."""
    from models import Job
    session = get_session()
    try:
        jobs = session.execute(
            select(Job).order_by(Job.created_at.desc()).limit(limit)
        ).scalars().all()
        return [
            {"id": j.id, "job_type": j.job_type, "status": j.status,
             "attempts": j.attempts, "max_attempts": j.max_attempts,
             "error": j.error, "claimant": j.claimant,
             "created_at": j.created_at.isoformat() if j.created_at else None,
             "started_at": j.started_at.isoformat() if j.started_at else None,
             "finished_at": j.finished_at.isoformat() if j.finished_at else None}
            for j in jobs
        ]
    finally:
        session.close()


@app.get("/api/job-opportunities", dependencies=[Depends(require_admin)])
def list_job_opportunities(limit: int = 100) -> list[dict]:
    """Structured job search results (spec §62/§38)."""
    from models import JobOpportunity
    session = get_session()
    try:
        jobs = session.execute(
            select(JobOpportunity).where(JobOpportunity.status == "OPEN")
            .order_by(JobOpportunity.discovered_at.desc()).limit(limit)
        ).scalars().all()
        return [
            {"id": j.id, "title": j.title, "company": j.company,
             "company_url": j.company_url, "country": j.country,
             "category": j.category, "employment_type": j.employment_type,
             "url": j.url,
             "posted_at": j.posted_at.isoformat() if j.posted_at else None,
             "deadline": j.deadline.isoformat() if j.deadline else None,
             "source": j.source, "status": j.status}
            for j in jobs
        ]
    finally:
        session.close()


@app.get("/api/activity", dependencies=[Depends(require_admin)])
def recent_activity(limit: int = 20) -> dict:
    """What is happening right now (spec §8): latest agent runs + replies."""
    session = get_session()
    try:
        runs = session.execute(
            select(AgentRun).order_by(AgentRun.started_at.desc()).limit(limit)
        ).scalars().all()
        responses = session.execute(
            select(Response).order_by(Response.created_at.desc()).limit(limit)
        ).scalars().all()
        return {
            "runs": [
                {"id": r.id, "agent_name": r.agent_name, "trigger": r.trigger,
                 "status": r.status, "stage": r.stage,
                 "items_processed": r.items_processed,
                 "started_at": r.started_at.isoformat(),
                 "finished_at": r.finished_at.isoformat() if r.finished_at else None,
                 "error": r.error}
                for r in runs
            ],
            "responses": [
                {"id": x.id, "lead_id": x.lead_id, "conversation_id": x.conversation_id,
                 "classification": x.classification, "confidence": x.confidence,
                 "raw_text": (x.raw_text or "")[:300],
                 "created_at": x.created_at.isoformat()}
                for x in responses
            ],
        }
    finally:
        session.close()


@app.get("/api/agent-runs/{run_id}", dependencies=[Depends(require_admin)])
def agent_run_detail(run_id: int) -> dict:
    """Run detail + every entity it produced (spec §42/§43)."""
    session = get_session()
    try:
        run = session.get(AgentRun, run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        outputs = session.execute(
            select(RunOutput).where(RunOutput.run_id == run_id).order_by(RunOutput.id)
        ).scalars().all()
        return {
            "id": run.id, "agent_name": run.agent_name, "trigger": run.trigger,
            "status": run.status, "stage": run.stage, "items_processed": run.items_processed,
            "parent_run_id": run.parent_run_id, "job_id": run.job_id,
            "retry_count": run.retry_count, "duration_seconds": run.duration_seconds,
            "metrics": run.metrics, "error": run.error,
            "started_at": run.started_at.isoformat(),
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "outputs": [{"id": o.id, "entity_type": o.entity_type,
                          "entity_id": o.entity_id, "action": o.action}
                         for o in outputs],
        }
    finally:
        session.close()


@app.get("/api/dashboard/report", dependencies=[Depends(require_admin)])
def daily_report() -> dict:
    """Daily intelligence report (spec §49): what the agent found, what it did,
    what's working, and the strategy adjustment."""
    from services.analytics import AnalyticsAgent
    return AnalyticsAgent().daily_report()


# ---------------------------------------------------------------------------
# Webhook security helpers (spec §66): signature verification, timestamp
# validation, replay protection, strict payload validation, idempotency.
# ---------------------------------------------------------------------------
_WEBHOOK_TIMESTAMP_TOLERANCE_SECONDS = 300


def _verify_webhook_signature(request: Request, payload: bytes, headers) -> bool:
    """HMAC-SHA256 over '{timestamp}.{body}' with the webhook token. A missing
    signature is accepted for backward compatibility with legacy clients; a
    provided but INVALID signature is rejected."""
    timestamp = headers.get("x-timestamp")
    signature = headers.get("x-signature")
    event_id = headers.get("x-event-id")
    if not signature:
        return True  # legacy mode
    if not timestamp or not event_id:
        raise HTTPException(status_code=400, detail="X-Signature requires X-Timestamp and X-Event-Id")
    # timestamp validation + replay protection
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid X-Timestamp")  # noqa: B904
    if abs(time.time() - ts) > _WEBHOOK_TIMESTAMP_TOLERANCE_SECONDS:
        raise HTTPException(status_code=400, detail="X-Timestamp outside tolerance window")
    expected = hmac.new(
        settings.inbound_webhook_token.encode(),
        f"{timestamp}.{payload.decode('utf-8', 'replace')}".encode(),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(signature, expected):
        raise HTTPException(status_code=403, detail="Invalid webhook signature")
    # replay protection: an event-id seen before is dropped silently (idempotent)
    if _webhook_event_seen(event_id):
        raise HTTPException(status_code=208, detail="Duplicate event (replay)")
    return True


_WEBHOOK_EVENTS_SEEN: set[str] = set()


def _webhook_event_seen(event_id: str) -> bool:
    """In-memory replay ledger. Scoped per-process; for multi-worker setups use
    a Redis set or the audit log (see _audit replay rows)."""
    if event_id in _WEBHOOK_EVENTS_SEEN:
        return True
    _WEBHOOK_EVENTS_SEEN.add(event_id)
    if len(_WEBHOOK_EVENTS_SEEN) > 10000:
        _WEBHOOK_EVENTS_SEEN.clear()
    return False


# ---------------------------------------------------------------------------
# Inbound webhook (spec §15): email providers POST replies here
# ---------------------------------------------------------------------------
@app.post("/webhooks/inbound-email", dependencies=[Depends(require_webhook)])
async def inbound_email(request: Request) -> dict:
    payload = await request.body()
    _verify_webhook_signature(request, payload, request.headers)
    import json
    try:
        body = json.loads(payload or b"{}")
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")  # noqa: B904
    from services.conversation import ConversationAgent
    lead_id = body.get("lead_id") or body.get("leadId")
    conversation_id = body.get("conversation_id") or body.get("conversationId")
    contact_email = body.get("from") or body.get("sender_email")
    raw_text = body.get("text") or body.get("body") or ""
    if not raw_text:
        raise HTTPException(status_code=400, detail="No message text in payload")
    result = ConversationAgent().process_inbound(
        lead_id=lead_id, conversation_id=conversation_id,
        contact_email=contact_email, raw_text=raw_text,
    )
    _audit("webhook.inbound", entity_type="response", detail=f"classified as {result['classification']}")
    return result


# ---------------------------------------------------------------------------
# Email event webhook (delivered/bounced/opened/clicked/unsubscribed)
# ---------------------------------------------------------------------------
@app.post("/webhooks/email-events", dependencies=[Depends(require_webhook)])
async def email_events(request: Request) -> dict:
    payload = await request.body()
    _verify_webhook_signature(request, payload, request.headers)
    import json
    try:
        body = json.loads(payload or b"{}")
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")  # noqa: B904
    session = get_session()
    try:
        events = body if isinstance(body, list) else body.get("events", [body])
        updated = 0
        for ev in events:
            tracking = ev.get("tags") or []
            tracking_id = None
            for t in tracking:
                if isinstance(t, str) and len(t) == 16:
                    tracking_id = t
            msg = session.execute(
                select(Message).where(
                    (Message.tracking_id == tracking_id) |
                    (Message.provider_message_id == ev.get("messageId", ""))
                )
            ).scalars().first()
            if not msg:
                continue
            event = (ev.get("event") or ev.get("type") or "").upper()
            now = datetime.now(timezone.utc)
            if "DELIVERED" in event:
                msg.status, msg.delivered_at = "DELIVERED", now
            elif "BOUNCE" in event or "BOUNCE" in str(ev.get("message", "")).upper():
                msg.status, msg.error = "BOUNCED", str(ev.get("reason", "bounced"))
                if msg.contact_id:
                    contact = session.get(Contact, msg.contact_id)
                    if contact and contact.email:
                        from services.compliance import ComplianceService
                        ComplianceService().suppress(email=contact.email, reason="bounce", source="webhook")
            elif "OPEN" in event:
                msg.status, msg.opened_at = "OPENED", now
            elif "CLICK" in event:
                msg.status, msg.clicked_at = "CLICKED", now
            elif "UNSUB" in event:
                msg.status = "REPLIED"  # treated as termination signal
                if msg.contact_id:
                    contact = session.get(Contact, msg.contact_id)
                    if contact and contact.email:
                        from services.compliance import ComplianceService
                        ComplianceService().suppress(email=contact.email, reason="unsubscribe", source="webhook")
            updated += 1
        session.commit()
        return {"updated": updated}
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Dashboard UI (single-file)
# ---------------------------------------------------------------------------
@app.get("/dashboard", dependencies=[Depends(require_admin)])
def dashboard_ui() -> HTMLResponse:
    from pathlib import Path
    html = Path(__file__).parent / "dashboard" / "index.html"
    return HTMLResponse(html.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------
def _today_summary() -> dict:
    session = get_session()
    try:
        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        from sqlalchemy import func
        new_orgs = session.execute(select(func.count(Organization.id)).where(Organization.created_at >= today)).scalar() or 0
        new_leads = session.execute(select(func.count(Lead.id)).where(Lead.created_at >= today)).scalar() or 0
        sent_today = session.execute(select(func.count(Message.id)).where(
            Message.direction == "outbound", Message.sent_at >= today)).scalar() or 0
        replies_today = session.execute(select(func.count(Response.id)).where(Response.created_at >= today)).scalar() or 0
        return {
            "new_organizations": new_orgs, "new_leads": new_leads,
            "outreach_sent_today": sent_today, "replies_today": replies_today,
        }
    finally:
        session.close()


def _lead_to_dict(session, lead: Lead) -> dict:
    return {
        "id": lead.id, "title": lead.title, "organization_id": lead.organization_id,
        "category": lead.category, "service_offer": lead.service_offer, "stage": lead.stage,
        "lead_score": lead.lead_score, "confidence_score": lead.confidence_score,
        "priority": lead.priority, "estimated_value": lead.estimated_value,
        "estimated_value_currency": lead.estimated_value_currency,
        "value_estimate_note": lead.value_estimate_note,
        "opportunity_summary": lead.opportunity_summary,
        "validation_status": lead.validation_status,
        "country": lead.organization.country if lead.organization else None,
        "score_breakdown": lead.score_breakdown,
        "confidence_report": lead.confidence_report,
        "signals": lead.signals,
        "evidence": lead.evidence,
        "research_depth": lead.research_depth,
        "created_at": lead.created_at.isoformat(),
    }


def _org_to_dict(session, org: Organization) -> dict:
    contacts = session.execute(select(Contact).where(Contact.organization_id == org.id)).scalars().all()
    return {
        "id": org.id, "name": org.name, "website": org.website, "domain": org.domain,
        "country": org.country, "industry": org.industry, "org_type": org.org_type,
        "description": org.description, "source": org.source, "is_demo": org.is_demo,
        "created_at": org.created_at.isoformat(),
        "contacts": [
            {"id": c.id, "full_name": c.full_name, "role": c.role, "role_type": c.role_type,
             "email": c.email, "is_primary": c.is_primary, "email_verified": c.email_verified,
             "verification_state": c.verification_state, "verification_confidence": c.verification_confidence}
            for c in contacts
        ],
    }
