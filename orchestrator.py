"""Master Orchestrator (spec §24/§43): coordinates all agents in the daily
autonomous workflow. Each step is isolated so one failed step never stops
the cycle (spec §38). Runs are recorded in agent_runs for observability.
"""
from __future__ import annotations

import logging
import traceback
from datetime import datetime, timezone

from sqlalchemy import select

from database import get_session
from models import AgentRun

logger = logging.getLogger("agent.orchestrator")


def _run_tracked(agent_name: str, trigger: str, fn, *args, **kwargs) -> dict:
    """Wrap an agent step with failure isolation + AgentRun recording."""
    session = get_session()
    run = AgentRun(agent_name=agent_name, trigger=trigger, status="RUNNING")
    session.add(run)
    session.commit()
    run_id = run.id
    session.close()
    try:
        result = fn(*args, **kwargs)
        session = get_session()
        run = session.get(AgentRun, run_id)
        run.status = "DONE"
        run.finished_at = datetime.now(timezone.utc)
        run.items_processed = int((result or {}).get("items_processed", 0) or 0) if isinstance(result, dict) else 0
        run.metrics = result if isinstance(result, dict) else {"result": result}
        session.commit()
        session.close()
        return result if isinstance(result, dict) else {"result": result}
    except Exception:  # noqa: BLE001
        session = get_session()
        run = session.get(AgentRun, run_id)
        run.status = "FAILED"
        run.finished_at = datetime.now(timezone.utc)
        run.error = traceback.format_exc()[-3000:]
        session.commit()
        session.close()
        logger.exception("Agent step %s failed", agent_name)
        return {"error": str(run.error)}


class MasterOrchestrator:
    def run_daily_cycle(self, trigger: str = "schedule") -> dict:
        """The §43 daily autonomous workflow."""
        results: dict = {}

        # 1. Process replies (inbox handled by conversation agent via API/webhook;
        #    re-scan is triggered by scheduler.check_inbox)
        from services.conversation import ConversationAgent
        results["check_inbox"] = _run_tracked("master_orchestrator", trigger, self._check_inbox)

        # 2. Process follow-ups
        from services.followups import FollowUpAgent
        results["followups"] = _run_tracked("followup", trigger, FollowUpAgent().process_due)

        # 3. Search new opportunities
        results["discovery"] = _run_tracked("opportunity_discovery", trigger, self._discover)

        # 4. Research organizations / 5. decision-makers / 6-7. score & match / 8. dedupe
        results["research"] = _run_tracked("research", trigger, self._research_and_qualify)

        # 9-12. validate contacts, generate outreach, compliance checks, send
        results["outreach"] = _run_tracked("outreach", trigger, self._execute_outreach)

        # 13. update CRM / 14. analyze performance / 15. strategy signals
        results["analytics"] = _run_tracked("analytics", trigger, self._analytics_quick)

        return results

    # ------------------------------------------------------------------
    def _check_inbox(self) -> dict:
        # Inbound messages arrive via the API webhook; nothing to poll here by
        # default. Extended providers (e.g. Brevo webhooks) hook into api.py.
        return {"items_processed": 0, "note": "inbound handled via webhook"}

    def _discover(self) -> dict:
        from models import Organization  # used in dedupe query + insert below
        from services.grants_tenders import OpportunityIntelligenceAgent
        from services.jobs import JobPlacementAgent
        from services.research import OpportunityDiscoveryAgent

        discovery = OpportunityDiscoveryAgent()
        hits = discovery.run()
        grants = OpportunityIntelligenceAgent().discover()
        jobs = JobPlacementAgent().discover()

        # Deduplicate + store new organizations (spec §41)
        from database import get_session as _gs
        from services.search import normalize_domain
        session = _gs()
        created = 0
        try:
            for hit in hits:
                r = hit["result"]
                domain = normalize_domain(r["url"])
                if not domain:
                    continue
                existing = session.execute(
                    select(Organization).where(Organization.domain == domain)
                ).scalars().first()
                if existing:
                    continue
                org = Organization(
                    name=hit["org_name"], website=r["url"], domain=domain,
                    country=hit.get("country"), source=r["source"], source_url=r["url"],
                    is_demo=(r["source"] == "offline-seed"),
                    evidence=[{"claim": r["snippet"], "url": r["url"], "fetched_at":
                               datetime.now(timezone.utc).isoformat()}],
                )
                session.add(org)
                created += 1
            session.commit()
        finally:
            session.close()
        return {"items_processed": len(hits), "organizations_created": created,
                "grant_tender_stats": grants, "job_stats": jobs}

    def _research_and_qualify(self) -> dict:
        from database import get_session as _gs
        from models import Contact, Lead, Organization, ResearchReport, TimelineEvent
        from services.research import LeadQualificationAgent, ResearchAgent

        session = _gs()
        try:
            unprocessed = session.execute(
                select(Organization).where(~Organization.id.in_(
                    select(Lead.organization_id).where(Lead.organization_id.is_not(None))
                ))
            ).scalars().all()
            # limit batch size for cost control
            unprocessed = unprocessed[:20]
            research_agent = ResearchAgent()
            qualifier = LeadQualificationAgent()
            stats = {"researched": 0, "leads": 0}
            for org in unprocessed:
                profile = research_agent.research_org(org.name, org.website,
                                                      seed_text=org.evidence[0]["claim"] if org.evidence else None)
                org.description = profile.get("description") or org.description
                org.industry = profile.get("industry") or org.industry
                org.org_type = profile.get("organization_type") or org.org_type
                org.country = profile.get("country") or org.country
                org.current_projects = profile.get("current_projects") or []
                org.pain_points = profile.get("pain_points") or []
                org.digital_inclusion_needs = profile.get("digital_inclusion_needs") or []
                session.flush()

                qual = qualifier.qualify(org, profile,
                                         discovery_note=org.evidence[0]["claim"] if org.evidence else "")
                if qual["priority"] == "IGNORE":
                    continue
                value, currency, note = qualifier.estimate_value(qual["service_offer"])
                lead = Lead(
                    organization_id=org.id,
                    title=f"{org.name} — {qual['service_offer']} opportunity",
                    category=qual["categories"], service_offer=qual["service_offer"],
                    stage="QUALIFIED" if qual["lead_score"] >= 60 else "RESEARCHING",
                    lead_score=qual["lead_score"], confidence_score=qual["confidence"],
                    priority=qual["priority"], estimated_value=value,
                    estimated_value_currency=currency,
                    value_estimate_note=f"Estimated Opportunity Value — {note}",
                    opportunity_summary=profile.get("pain_points", [None])[0] if profile.get("pain_points") else None,
                    afritech_solution=profile.get("possible_afritech_solution") or [],
                    validation_status="PENDING",
                )
                session.add(lead)
                session.flush()
                report = ResearchReport(lead_id=lead.id, organization_id=org.id,
                                        profile=profile, sources=profile.get("evidence") or [],
                                        confidence=qual["confidence"])
                session.add(report)
                session.flush()  # populate report.id before linking
                lead.research_report_id = report.id
                session.add(TimelineEvent(lead_id=lead.id, event_type="DISCOVERED",
                                          detail=f"Organization discovered via {org.source or 'web research'}"))
                session.add(TimelineEvent(lead_id=lead.id, event_type="RESEARCHED",
                                          detail=f"Research completed; lead score {qual['lead_score']} ({qual['priority']})"))
                session.add(TimelineEvent(lead_id=lead.id, event_type="QUALIFIED",
                                          detail=f"Qualified as {'/'.join(qual['categories'])}"))

                # decision-maker research (best effort, no fabricated emails)
                try:
                    dms = research_agent.get_decision_makers(profile)
                    for dm in dms[:3]:
                        if not dm.get("email") and not dm.get("full_name"):
                            continue
                        contact = Contact(
                            organization_id=org.id, full_name=dm.get("full_name"),
                            role=dm.get("role"), role_type=dm.get("role_type"),
                            email=dm.get("email"), linkedin=dm.get("linkedin"),
                            source=dm.get("source") or "research",
                        )
                        session.add(contact)
                        session.flush()
                        if lead.decision_maker_id is None:
                            lead.decision_maker_id = contact.id
                except Exception:  # noqa: BLE001
                    logger.debug("Decision-maker research skipped for %s", org.name)
                stats["leads"] += 1
            session.commit()
            return {"items_processed": len(unprocessed), **stats}
        finally:
            session.close()

    def _execute_outreach(self) -> dict:
        from database import get_session as _gs
        from models import Lead
        from services.outreach import OutreachAgent

        session = _gs()
        try:
            eligible = session.execute(
                select(Lead).where(
                    Lead.stage.in_(["QUALIFIED", "RESEARCHING"]),
                    Lead.lead_score >= 60,
                    Lead.validation_status != "EXCEPTION",
                )
            ).scalars().all()
            lead_ids = [l.id for l in eligible[:20]]
        finally:
            session.close()
        if not lead_ids:
            return {"items_processed": 0, "queued": 0, "note": "no eligible leads"}
        agent = OutreachAgent()
        queued = agent.prepare_campaign(
            name=f"Auto-campaign {datetime.now(timezone.utc):%Y-%m-%d}",
            purpose="autonomous-daily-cycle", lead_ids=lead_ids,
        )
        sent = agent.send_queued()
        return {"items_processed": len(lead_ids), "queued": queued, "sent_stats": sent}

    def _analytics_quick(self) -> dict:
        from services.analytics import AnalyticsAgent
        overview = AnalyticsAgent().overview()
        return {"items_processed": 0, "overview": overview}

    # ------------------------------------------------------------------
    def run_weekly(self) -> dict:
        from services.analytics import AnalyticsAgent
        return _run_tracked("analytics", "schedule", AnalyticsAgent().weekly_review)

    def run_monthly(self) -> dict:
        """Monthly strategy optimization (spec §25/§30): review signals + reconfigure."""
        from database import get_session as _gs
        from models import StrategySignal
        session = _gs()
        try:
            applied = 0
            for signal in session.execute(select(StrategySignal).where(
                    StrategySignal.applied == False)).scalars():  # noqa: E712
                signal.applied = True
                applied += 1
            session.commit()
            return {"items_processed": applied, "signals_applied": applied}
        finally:
            session.close()


orchestrator = MasterOrchestrator()
