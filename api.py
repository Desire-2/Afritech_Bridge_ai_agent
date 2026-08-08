"""FastAPI layer (spec §23/§35/§45): admin dashboard API + inbound webhooks.

Auth: Bearer token (ADMIN_TOKEN) for dashboard endpoints, INBOUND_WEBHOOK_TOKEN
for the inbound email webhook. All writes are audited.
"""
from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel
from sqlalchemy import select
from starlette.staticfiles import StaticFiles

from config import settings
from database import get_session, init_db
from knowledge_base import get_kb, sync_knowledge_to_db
from models import (  # noqa: F401
    AgentRun, AuditLog, Contact, Conversation, FollowUp, Lead, Message,
    Opportunity, Organization, Proposal, Response, SuppressionList,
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
    if _is_placeholder(settings.admin_password) or _is_placeholder(settings.admin_token):
        logger.warning(
            "SECURITY: admin credentials look like placeholders — set strong "
            "ADMIN_USERNAME/ADMIN_PASSWORD before exposing this service."
        )
    logger.info("API startup complete — knowledge base synced")
    yield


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
    the legacy ADMIN_TOKEN (fallback, so existing scripts/tests still work)."""
    from services.auth import verify_token

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = authorization.split(" ", 1)[1]
    if token == settings.admin_token:
        return
    if not verify_token(token):
        raise HTTPException(status_code=403, detail="Invalid or expired session token")


def require_webhook(authorization: str | None = Header(default=None)) -> None:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = authorization.split(" ", 1)[1]
    if token != settings.inbound_webhook_token:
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
    return {
        "status": "ok",
        "service": settings.app_name,
        "time": datetime.now(timezone.utc).isoformat(),
        "ai_provider": settings.ai_provider,
        "ai_configured": settings.ai_configured,
        "search_provider": settings.search_provider,
        "search_configured": settings.search_configured,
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


# Simple in-memory brute-force throttle: max 5 failed logins per (ip, username)
# per 15 min. Keyed per-user so one user's failed attempts never block another.
_login_failures: dict[tuple[str, str], list[float]] = {}
_LOGIN_MAX_FAILURES = 5
_LOGIN_WINDOW_SECONDS = 900


def _login_throttled(key: tuple[str, str]) -> bool:
    now = time.time()
    fails = [t for t in _login_failures.get(key, []) if now - t < _LOGIN_WINDOW_SECONDS]
    _login_failures[key] = fails
    return len(fails) >= _LOGIN_MAX_FAILURES


def _reset_login_throttle() -> None:
    """Clear the failure ledger (used by tests to avoid cross-test coupling)."""
    _login_failures.clear()


@app.post("/api/auth/login")
def login(body: LoginBody, request: Request) -> dict:
    from services.auth import issue_token, verify_password

    client_ip = request.client.host if request.client else "unknown"
    key = (client_ip, body.username.strip())
    if _login_throttled(key):
        raise HTTPException(status_code=429, detail="Too many login attempts — try again later")
    if not verify_password(body.username.strip(), body.password):
        _login_failures.setdefault(key, []).append(time.time())
        _audit("auth.login_failed", detail=f"username={body.username.strip()}")
        raise HTTPException(status_code=401, detail="Invalid username or password")
    token = issue_token(body.username.strip())
    _audit("auth.login", detail=f"username={body.username.strip()}")
    return {"token": token, "username": body.username.strip(),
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
def list_leads(limit: int = 50, offset: int = 0) -> list[dict]:
    session = get_session()
    try:
        leads = session.execute(select(Lead).order_by(Lead.lead_score.desc()).limit(limit).offset(offset)).scalars().all()
        return [_lead_to_dict(session, l) for l in leads]
    finally:
        session.close()


@app.get("/api/leads/{lead_id}", dependencies=[Depends(require_admin)])
def lead_detail(lead_id: int) -> dict:
    session = get_session()
    try:
        lead = session.get(Lead, lead_id)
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
def list_organizations(limit: int = 50) -> list[dict]:
    session = get_session()
    try:
        orgs = session.execute(select(Organization).order_by(Organization.created_at.desc()).limit(limit)).scalars().all()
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
                 "relevance_score": o.relevance_score, "url": o.url, "status": o.status}
                for o in opps
            ]
        }
    finally:
        session.close()


@app.get("/api/conversations", dependencies=[Depends(require_admin)])
def list_conversations(limit: int = 50) -> list[dict]:
    session = get_session()
    try:
        convs = session.execute(select(Conversation).order_by(Conversation.last_message_at.desc().nullslast()).limit(limit)).scalars().all()
        return [
            {"id": c.id, "subject": c.subject, "status": c.status, "channel": c.channel,
             "lead_id": c.lead_id, "last_message_at": c.last_message_at.isoformat() if c.last_message_at else None}
            for c in convs
        ]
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
# Agent control (manual triggers for ops, still safe)
# ---------------------------------------------------------------------------
@app.post("/api/run/daily", dependencies=[Depends(require_admin)])
def trigger_daily() -> dict:
    from orchestrator import orchestrator
    result = orchestrator.run_daily_cycle(trigger="manual")
    _audit("agent.run", detail="daily cycle triggered manually")
    return {"status": "started", "result": result}


@app.post("/api/run/discovery", dependencies=[Depends(require_admin)])
def trigger_discovery() -> dict:
    from orchestrator import orchestrator
    result = orchestrator._discover()
    _audit("agent.run", detail="discovery triggered manually")
    return {"status": "done", "result": result}


# ---------------------------------------------------------------------------
# Inbound webhook (spec §15): email providers POST replies here
# ---------------------------------------------------------------------------
@app.post("/webhooks/inbound-email", dependencies=[Depends(require_webhook)])
async def inbound_email(request: Request) -> dict:
    payload = await request.json()
    from services.conversation import ConversationAgent
    lead_id = payload.get("lead_id") or payload.get("leadId")
    conversation_id = payload.get("conversation_id") or payload.get("conversationId")
    contact_email = payload.get("from") or payload.get("sender_email")
    raw_text = payload.get("text") or payload.get("body") or ""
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
    payload = await request.json()
    session = get_session()
    try:
        events = payload if isinstance(payload, list) else payload.get("events", [payload])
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
        "validation_status": lead.validation_status, "created_at": lead.created_at.isoformat(),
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
             "email": c.email, "is_primary": c.is_primary, "email_verified": c.email_verified}
            for c in contacts
        ],
    }
