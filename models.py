"""ORM models for the AfriTech Bridge Autonomous AI Agent (spec §22 CRM).

Entities:
Organization, Contact, Lead, Opportunity, ResearchReport, OutreachCampaign,
Message, Conversation, FollowUp, Response, Grant, Tender, JobOpportunity,
Partnership, Meeting, Proposal, SuppressionList, AgentTask, AgentRun,
KnowledgeEntry (approved knowledge base), StrategySignal (learning loop),
TimelineEvent (per-lead activity timeline), AuditLog.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Pipeline stages (spec §45)
# ---------------------------------------------------------------------------
PIPELINE_STAGES = [
    "DISCOVERED", "RESEARCHING", "QUALIFIED", "CONTACTED",
    "ENGAGED", "MEETING", "PROPOSAL", "WON", "LOST",
]

LEAD_CATEGORIES = [
    "SOFTWARE_CLIENT", "TRAINING_CLIENT", "JOB_PLACEMENT_PARTNER", "EMPLOYER",
    "RURAL_DIGITAL_SKILLS_PARTNER", "NGO_PARTNER", "GOVERNMENT_PARTNER", "DONOR",
    "GRANT_OPPORTUNITY", "TENDER", "RFP", "RURAL_DIGITAL_PROJECT",
    "EDUCATION_PARTNER", "CORPORATE_PARTNER", "STARTUP", "STRATEGIC_PARTNER",
    "ADVERTISING_CLIENT", "OTHER",
]

RESPONSE_CLASSES = [
    "POSITIVE", "INTERESTED", "REQUEST_FOR_INFORMATION", "REQUEST_FOR_PROPOSAL",
    "MEETING_REQUEST", "PRICE_REQUEST", "NEGOTIATION", "NOT_NOW", "NOT_INTERESTED",
    "REFERRAL", "OUT_OF_OFFICE", "UNSUBSCRIBE", "WRONG_CONTACT", "SPAM", "OTHER",
]

POSITIVE_RESPONSE_CLASSES = {
    "POSITIVE", "INTERESTED", "REQUEST_FOR_INFORMATION", "REQUEST_FOR_PROPOSAL",
    "MEETING_REQUEST", "PRICE_REQUEST", "NEGOTIATION", "REFERRAL",
}

AGENT_NAMES = [
    "master_orchestrator", "research", "opportunity_discovery", "lead_qualification",
    "decision_maker_research", "software_sales", "training_sales", "job_placement",
    "rural_digital_skills", "grant_tender", "outreach", "conversation", "followup",
    "proposal", "analytics",
]


# ---------------------------------------------------------------------------
# Core CRM entities
# ---------------------------------------------------------------------------
class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    website: Mapped[str | None] = mapped_column(String(500))
    domain: Mapped[str | None] = mapped_column(String(200), index=True)
    country: Mapped[str | None] = mapped_column(String(100), index=True)
    region: Mapped[str | None] = mapped_column(String(100))  # e.g. "East Africa"
    industry: Mapped[str | None] = mapped_column(String(200))
    org_type: Mapped[str | None] = mapped_column(String(100))  # NGO, Startup, Govt, ...
    size_band: Mapped[str | None] = mapped_column(String(50))  # 1-10, 11-50, ...
    description: Mapped[str | None] = mapped_column(Text)
    mission: Mapped[str | None] = mapped_column(Text)
    current_projects: Mapped[list | None] = mapped_column(JSON)      # spec §9
    recent_announcements: Mapped[list | None] = mapped_column(JSON)
    technology_needs: Mapped[list | None] = mapped_column(JSON)
    training_needs: Mapped[list | None] = mapped_column(JSON)
    employment_needs: Mapped[list | None] = mapped_column(JSON)
    digital_inclusion_needs: Mapped[list | None] = mapped_column(JSON)
    funding_signals: Mapped[list | None] = mapped_column(JSON)
    open_positions: Mapped[list | None] = mapped_column(JSON)
    decision_makers: Mapped[list | None] = mapped_column(JSON)
    pain_points: Mapped[list | None] = mapped_column(JSON)
    digital_maturity: Mapped[int | None] = mapped_column(Integer)  # 1-5
    source: Mapped[str | None] = mapped_column(String(200))
    source_url: Mapped[str | None] = mapped_column(String(500))
    evidence: Mapped[list | None] = mapped_column(JSON)            # sources w/ timestamps
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    contacts: Mapped[list["Contact"]] = relationship(back_populates="organization")
    leads: Mapped[list["Lead"]] = relationship(back_populates="organization")


class Contact(Base):
    __tablename__ = "contacts"
    __table_args__ = (UniqueConstraint("organization_id", "email", name="uq_contact_org_email"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    full_name: Mapped[str | None] = mapped_column(String(200))
    role: Mapped[str | None] = mapped_column(String(200))
    role_type: Mapped[str | None] = mapped_column(String(50))  # CEO, HR Manager, Head of ICT...
    email: Mapped[str | None] = mapped_column(String(254), index=True)
    phone: Mapped[str | None] = mapped_column(String(50))
    linkedin: Mapped[str | None] = mapped_column(String(500))
    source: Mapped[str | None] = mapped_column(String(200))
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    verification_method: Mapped[str | None] = mapped_column(String(100))
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    is_opted_out: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    organization: Mapped[Organization] = relationship(back_populates="contacts")


class Lead(Base):
    __tablename__ = "leads"
    __table_args__ = (Index("ix_lead_org_stage", "organization_id", "stage"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    title: Mapped[str] = mapped_column(String(300), default="")  # human summary
    category: Mapped[list | None] = mapped_column(JSON)          # one or more LEAD_CATEGORIES
    service_offer: Mapped[str | None] = mapped_column(String(200))  # matched AfriTech service
    stage: Mapped[str] = mapped_column(String(30), default="DISCOVERED", index=True)
    status: Mapped[str | None] = mapped_column(String(50))       # active / paused / lost / won
    lead_score: Mapped[int] = mapped_column(Integer, default=0)
    confidence_score: Mapped[int] = mapped_column(Integer, default=0)
    priority: Mapped[str | None] = mapped_column(String(20))     # EXTREMELY_HIGH/HIGH/MEDIUM/LOW/IGNORE
    estimated_value: Mapped[float | None] = mapped_column(Float)
    estimated_value_currency: Mapped[str | None] = mapped_column(String(10), default="RWF")
    value_estimate_note: Mapped[str | None] = mapped_column(Text)  # "Estimated Opportunity Value"
    opportunity_summary: Mapped[str | None] = mapped_column(Text)
    pain_points: Mapped[list | None] = mapped_column(JSON)
    afritech_solution: Mapped[list | None] = mapped_column(JSON)
    evidence: Mapped[list | None] = mapped_column(JSON)          # [{"claim","source","url","fetched_at"}]
    decision_maker_id: Mapped[int | None] = mapped_column(ForeignKey("contacts.id"))
    # NOTE: plain Integer on purpose — keeps DDL acyclic (research_reports.lead_id
    # is the FK side). A bidirectional FK would break create_all on PostgreSQL.
    research_report_id: Mapped[int | None] = mapped_column(Integer)
    validation_status: Mapped[str | None] = mapped_column(String(30))  # VALIDATED / EXCEPTION
    validation_notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    organization: Mapped[Organization] = relationship(back_populates="leads")
    timeline: Mapped[list["TimelineEvent"]] = relationship(
        back_populates="lead", cascade="all, delete-orphan", order_by="TimelineEvent.created_at"
    )
    messages: Mapped[list["Message"]] = relationship(back_populates="lead")


class TimelineEvent(Base):
    __tablename__ = "timeline_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(50), index=True)  # DISCOVERED, EMAIL_SENT, REPLY...
    detail: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    lead: Mapped[Lead] = relationship(back_populates="timeline")


class ResearchReport(Base):
    """Structured research profile per lead (spec §9 / §31)."""
    __tablename__ = "research_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id"), index=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    profile: Mapped[dict] = mapped_column(JSON)  # the §9 research profile dict
    sources: Mapped[list | None] = mapped_column(JSON)  # [{"url","title","fetched_at"}]
    recommended_outreach: Mapped[str | None] = mapped_column(Text)
    followup_strategy: Mapped[list | None] = mapped_column(JSON)
    confidence: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---------------------------------------------------------------------------
# Outreach (spec §13/§14)
# ---------------------------------------------------------------------------
class OutreachCampaign(Base):
    __tablename__ = "outreach_campaigns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(300), default="")
    purpose: Mapped[str | None] = mapped_column(String(200))  # e.g. software_sales, job_placement
    channel: Mapped[str] = mapped_column(String(30), default="email")
    status: Mapped[str] = mapped_column(String(30), default="DRAFT")  # DRAFT/RUNNING/PAUSED/DONE
    target_lead_count: Mapped[int] = mapped_column(Integer, default=0)
    sent_count: Mapped[int] = mapped_column(Integer, default=0)
    reply_count: Mapped[int] = mapped_column(Integer, default=0)
    config: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    messages: Mapped[list["Message"]] = relationship(back_populates="campaign")


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (Index("ix_message_lead_created", "lead_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int | None] = mapped_column(ForeignKey("outreach_campaigns.id"), index=True)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id"), index=True)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("contacts.id"), index=True)
    channel: Mapped[str] = mapped_column(String(30), default="email")
    direction: Mapped[str] = mapped_column(String(10), default="outbound")  # outbound/inbound
    subject: Mapped[str | None] = mapped_column(String(500))
    body: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="DRAFT")  # see spec §13 list
    # status: DRAFT, VALIDATED, QUEUED, SENT, DELIVERED, BOUNCED, OPENED, CLICKED, REPLIED, FAILED, EXCEPTION
    provider_message_id: Mapped[str | None] = mapped_column(String(200))
    tracking_id: Mapped[str | None] = mapped_column(String(64), index=True)
    headers: Mapped[dict | None] = mapped_column(JSON)  # List-Unsubscribe etc.
    error: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    clicked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    campaign: Mapped[OutreachCampaign | None] = relationship(back_populates="messages")
    lead: Mapped[Lead | None] = relationship(back_populates="messages")


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id"), index=True)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("contacts.id"), index=True)
    channel: Mapped[str] = mapped_column(String(30), default="email")
    subject: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(30), default="OPEN")  # OPEN/ACTIVE/STALE/CLOSED
    next_followup_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    summary: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    followups: Mapped[list["FollowUp"]] = relationship(back_populates="conversation")
    responses: Mapped[list["Response"]] = relationship(back_populates="conversation")


class FollowUp(Base):
    __tablename__ = "followups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[int | None] = mapped_column(ForeignKey("conversations.id"), index=True)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id"), index=True)
    sequence_number: Mapped[int] = mapped_column(Integer, default=1)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(30), default="SCHEDULED")  # SCHEDULED/SENT/CANCELLED
    strategy: Mapped[str | None] = mapped_column(String(100))  # value-add / final-polish
    body_preview: Mapped[str | None] = mapped_column(Text)
    message_id: Mapped[int | None] = mapped_column(ForeignKey("messages.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    conversation: Mapped[Conversation | None] = relationship(back_populates="followups")


class Response(Base):
    __tablename__ = "responses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[int | None] = mapped_column(ForeignKey("conversations.id"), index=True)
    message_id: Mapped[int | None] = mapped_column(ForeignKey("messages.id"))
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id"), index=True)
    raw_text: Mapped[str] = mapped_column(Text)
    classification: Mapped[str] = mapped_column(String(50), default="OTHER")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    action_taken: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    conversation: Mapped[Conversation | None] = relationship(back_populates="responses")


# ---------------------------------------------------------------------------
# Opportunity intelligence (spec §17)
# ---------------------------------------------------------------------------
class Opportunity(Base):
    """Non-direct-sales opportunities: grants, tenders, RFPs, partnerships, projects."""
    __tablename__ = "opportunities"
    __table_args__ = (UniqueConstraint("type", "external_id", name="uq_opportunity_type_ext"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    type: Mapped[str] = mapped_column(String(30), index=True)  # GRANT/TENDER/RFP/PARTNERSHIP/PROJECT/OTHER
    title: Mapped[str] = mapped_column(String(400))
    organization_name: Mapped[str | None] = mapped_column(String(300))
    funder: Mapped[str | None] = mapped_column(String(300))
    country: Mapped[str | None] = mapped_column(String(100), index=True)
    url: Mapped[str | None] = mapped_column(String(500))
    deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    amount: Mapped[float | None] = mapped_column(Float)
    currency: Mapped[str | None] = mapped_column(String(10), default="USD")
    category: Mapped[str | None] = mapped_column(String(100))  # digital_education, youth_employment...
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="OPEN")  # OPEN/CLOSED/APPLIED/WON
    relevance_score: Mapped[int] = mapped_column(Integer, default=0)
    external_id: Mapped[str | None] = mapped_column(String(200), default="")
    evidence: Mapped[list | None] = mapped_column(JSON)
    source: Mapped[str | None] = mapped_column(String(200))
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Grant(Base):
    """Grants (denormalized convenience view over Opportunity)."""
    __tablename__ = "grants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    opportunity_id: Mapped[int | None] = mapped_column(ForeignKey("opportunities.id"))
    title: Mapped[str] = mapped_column(String(400))
    funder: Mapped[str | None] = mapped_column(String(300))
    country: Mapped[str | None] = mapped_column(String(100), index=True)
    url: Mapped[str | None] = mapped_column(String(500))
    deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    amount: Mapped[float | None] = mapped_column(Float)
    area: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(30), default="OPEN")
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Tender(Base):
    __tablename__ = "tenders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    opportunity_id: Mapped[int | None] = mapped_column(ForeignKey("opportunities.id"))
    title: Mapped[str] = mapped_column(String(400))
    organization_name: Mapped[str | None] = mapped_column(String(300))
    country: Mapped[str | None] = mapped_column(String(100), index=True)
    url: Mapped[str | None] = mapped_column(String(500))
    deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    category: Mapped[str | None] = mapped_column(String(100))  # software/ict/training
    estimated_value: Mapped[float | None] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(30), default="OPEN")
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class JobOpportunity(Base):
    __tablename__ = "job_opportunities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(400))
    company: Mapped[str | None] = mapped_column(String(300), index=True)
    company_url: Mapped[str | None] = mapped_column(String(500))
    country: Mapped[str | None] = mapped_column(String(100), index=True)
    category: Mapped[str | None] = mapped_column(String(50), index=True)  # Frontend, Backend, ...
    employment_type: Mapped[str | None] = mapped_column(String(30))  # full-time/internship/remote...
    url: Mapped[str | None] = mapped_column(String(500))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(30), default="OPEN")
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Partnership(Base):
    __tablename__ = "partnerships"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[int | None] = mapped_column(ForeignKey("organizations.id"), index=True)
    partnership_type: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(30), default="PROPOSED")  # PROPOSED/ACTIVE/DECLINED
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Meeting(Base):
    __tablename__ = "meetings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id"), index=True)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("contacts.id"))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    proposed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30), default="REQUESTED")  # REQUESTED/PROPOSED/BOOKED/DONE/CANCELLED
    duration_minutes: Mapped[int] = mapped_column(Integer, default=30)
    meeting_link: Mapped[str | None] = mapped_column(String(500))
    notes: Mapped[str | None] = mapped_column(Text)
    action_items: Mapped[list | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Proposal(Base):
    __tablename__ = "proposals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id"), index=True)
    conversation_id: Mapped[int | None] = mapped_column(ForeignKey("conversations.id"))
    status: Mapped[str] = mapped_column(String(30), default="DRAFT")  # DRAFT/SENT/ACCEPTED/REJECTED
    title: Mapped[str | None] = mapped_column(String(300))
    content: Mapped[str | None] = mapped_column(Text)  # markdown
    template_name: Mapped[str | None] = mapped_column(String(100))
    pricing_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------------------
# Compliance / anti-spam (spec §29)
# ---------------------------------------------------------------------------
class SuppressionList(Base):
    __tablename__ = "suppression_list"
    __table_args__ = (UniqueConstraint("value", "kind", name="uq_suppression_value_kind"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), default="email")  # email | domain
    value: Mapped[str] = mapped_column(String(300), index=True)
    reason: Mapped[str | None] = mapped_column(String(200))  # unsubscribe/bounce/complaint
    source: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---------------------------------------------------------------------------
# Knowledge base (spec §27) - versioned approved claims
# ---------------------------------------------------------------------------
class KnowledgeEntry(Base):
    __tablename__ = "knowledge_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(120), index=True)      # e.g. services.software
    category: Mapped[str] = mapped_column(String(80), index=True)  # company/services/portfolio/...
    content: Mapped[str] = mapped_column(Text)
    version: Mapped[str] = mapped_column(String(20), default="1")
    status: Mapped[str] = mapped_column(String(20), default="approved")  # approved/draft
    approved_by: Mapped[str | None] = mapped_column(String(100))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


# ---------------------------------------------------------------------------
# Agent infrastructure (spec §24/§38/§39)
# ---------------------------------------------------------------------------
class AgentRun(Base):
    __tablename__ = "agent_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    agent_name: Mapped[str] = mapped_column(String(80), index=True)
    trigger: Mapped[str | None] = mapped_column(String(50))  # schedule/manual
    status: Mapped[str] = mapped_column(String(20), default="RUNNING")  # RUNNING/DONE/FAILED
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    items_processed: Mapped[int] = mapped_column(Integer, default=0)
    metrics: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)


class AgentTask(Base):
    __tablename__ = "agent_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    agent_name: Mapped[str] = mapped_column(String(80), index=True)
    task_type: Mapped[str] = mapped_column(String(100))
    payload: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="QUEUED")  # QUEUED/RUNNING/DONE/FAILED
    result: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor: Mapped[str] = mapped_column(String(100), default="agent")
    action: Mapped[str] = mapped_column(String(200))
    entity_type: Mapped[str | None] = mapped_column(String(50))
    entity_id: Mapped[int | None] = mapped_column(Integer)
    detail: Mapped[str | None] = mapped_column(Text)
    ip: Mapped[str | None] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class StrategySignal(Base):
    """Learning-loop observations (spec §30/§44)."""
    __tablename__ = "strategy_signals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    signal_type: Mapped[str] = mapped_column(String(80), index=True)
    observation: Mapped[str] = mapped_column(Text)
    detail: Mapped[dict | None] = mapped_column(JSON)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    applied: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
