"""Master Orchestrator (spec §24/§42/§43/§45).

Coordinates all agents in the autonomous workflow. Each step is isolated so
one failed step never stops the cycle. Steps record AgentRun rows with run
management fields (parent_run_id, job_id, stage, duration, retry_count) and
RunOutput links (spec §43), so the dashboard can answer "what did this run
actually do?".

Success semantics (spec §45): AgentRun keeps the legacy DONE/FAILED statuses
for backward compatibility (existing clients/tests), and the richer outcome
(SUCCESS/PARTIAL_SUCCESS/NO_OPPORTUNITIES/DEGRADED) is recorded in run.metrics
and on the Job row (see services/job_queue._classify_result).
"""
from __future__ import annotations

import logging
import threading
import traceback
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from config import settings
from database import get_session
from models import AgentRun, Organization, RunOutput
from services.ai_client import RateLimitError

logger = logging.getLogger("agent.orchestrator")

# Thread-local carrying the run_id of the AgentRun currently executing on
# this worker thread (set by _run_tracked). _record_outputs_for_current_run
# uses it so RunOutput rows always attach to the correct run — even when
# multiple jobs run concurrently on different workers (spec §43/§39).
_run_local = threading.local()


def _parse_dt(value: str | None) -> datetime:
    """Parse an ISO timestamp defensively; treat unparseable as due (epoch)."""
    if not value:
        return datetime.fromtimestamp(0, tz=timezone.utc)
    try:
        dt = datetime.fromisoformat(value)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return datetime.fromtimestamp(0, tz=timezone.utc)


def _record_outputs(run_id: int, outputs: list[tuple[str, int, str]]) -> None:
    """Link entities created/updated by a run (spec §43)."""
    if not outputs:
        return
    session = get_session()
    try:
        for entity_type, entity_id, action in outputs:
            session.add(RunOutput(run_id=run_id, entity_type=entity_type,
                                  entity_id=entity_id, action=action))
        session.commit()
    except Exception:  # noqa: BLE001
        session.rollback()
        logger.debug("Failed to record run outputs for run %s", run_id)
    finally:
        session.close()


def _run_tracked(agent_name: str, trigger: str, fn, *args, retry_attempts: int = 0,
                 stage: str | None = None, parent_run_id: int | None = None,
                 job_id: int | None = None, **kwargs) -> dict:
    """Wrap an agent step with failure isolation + AgentRun recording.

    RateLimitError (spec §40) is NOT a failure: the step is marked
    RETRY_SCHEDULED with a retry_at timestamp so the scheduler re-runs it
    later instead of losing the work. retry_attempts carries the running
    retry count across scheduled re-runs so AI_MAX_RETRY_ATTEMPTS is honored.
    """
    session = get_session()
    run = AgentRun(agent_name=agent_name, trigger=trigger, status="RUNNING",
                   stage=stage, parent_run_id=parent_run_id, job_id=job_id,
                   retry_count=retry_attempts)
    session.add(run)
    session.commit()
    run_id = run.id
    session.close()
    started = datetime.now(timezone.utc)
    # Make the run_id visible to the step so its created/updated entities link
    # to THIS run (spec §43), even under concurrent jobs on different workers.
    _run_local.current_run_id = run_id
    try:
        try:
            result = fn(*args, **kwargs)
            session = get_session()
            run = session.get(AgentRun, run_id)
            run.status = "DONE"
            run.finished_at = datetime.now(timezone.utc)
            run.duration_seconds = (run.finished_at - started).total_seconds()
            run.items_processed = int((result or {}).get("items_processed", 0) or 0) if isinstance(result, dict) else 0
            metrics = result if isinstance(result, dict) else {"result": result}
            # Success semantics (spec §45): enrich metrics with the outcome class.
            metrics["outcome"] = _classify_outcome(result)
            run.metrics = metrics
            session.commit()
            session.close()
            return result if isinstance(result, dict) else {"result": result}
        except RateLimitError as exc:
            attempts = retry_attempts + 1
            session = get_session()
            run = session.get(AgentRun, run_id)
            run.finished_at = datetime.now(timezone.utc)
            run.duration_seconds = (run.finished_at - started).total_seconds()
            run.retry_count = attempts
            run.error = str(exc)
            if attempts >= settings.ai_max_retry_attempts:
                run.status = "FAILED"
                run.metrics = {"rate_limited": True, "attempts": attempts, "outcome": "FAILED"}
                session.commit()
                session.close()
                logger.warning(
                    "Agent step %s rate-limited %d times — giving up (FAILED)",
                    agent_name, attempts,
                )
                return {"error": str(exc), "attempts": attempts, "gave_up": True}
            run.status = "RETRY_SCHEDULED"
            retry_at = datetime.now(timezone.utc) + timedelta(seconds=max(30, exc.retry_after))
            run.metrics = {"retry_at": retry_at.isoformat(), "retry_after": exc.retry_after,
                           "rate_limited": True, "attempts": attempts, "outcome": "RETRY_SCHEDULED"}
            session.commit()
            session.close()
            logger.warning(
                "Agent step %s rate-limited (attempt %d) — retry scheduled at %s",
                agent_name, attempts, retry_at.isoformat(),
            )
            return {"error": str(exc), "retry_scheduled": True, "retry_at": retry_at.isoformat(),
                    "attempts": attempts}
        except Exception:  # noqa: BLE001
            session = get_session()
            run = session.get(AgentRun, run_id)
            run.status = "FAILED"
            run.finished_at = datetime.now(timezone.utc)
            run.duration_seconds = (run.finished_at - started).total_seconds()
            run.error = traceback.format_exc()[-3000:]
            session.commit()
            session.close()
            logger.exception("Agent step %s failed", agent_name)
            return {"error": str(run.error)}
    finally:
        _run_local.current_run_id = None


def _classify_outcome(result) -> str:
    """Success semantics (spec §45): empty results != productive success."""
    if not isinstance(result, dict):
        return "SUCCESS"
    if result.get("error"):
        return "DEGRADED"
    total = 0
    for key in ("items_processed", "organizations_created", "leads", "queued",
                "sent", "executed", "grants", "tenders", "signals_applied"):
        total += int(result.get(key, 0) or 0)
    return "NO_OPPORTUNITIES" if total == 0 else "SUCCESS"


class MasterOrchestrator:
    def run_daily_cycle(self, trigger: str = "schedule") -> dict:
        """The §43 daily autonomous workflow. Runs are parented under a parent
        run so the dashboard can see the whole cycle and its children."""
        parent_run = AgentRun(agent_name="master_orchestrator", trigger=trigger,
                              status="RUNNING", stage="daily_cycle")
        session = get_session()
        try:
            session.add(parent_run)
            session.commit()
            parent_id = parent_run.id
        finally:
            session.close()

        results: dict = {}

        # 1. Process replies / 2. follow-ups
        from services.followups import FollowUpAgent
        results["check_inbox"] = _run_tracked("master_orchestrator", trigger, self._check_inbox,
                                              stage="inbox", parent_run_id=parent_id)
        results["followups"] = _run_tracked("followup", trigger, FollowUpAgent().process_due,
                                            stage="followups", parent_run_id=parent_id)

        # 3. Search new opportunities (grants/tenders/jobs + org discovery)
        results["discovery"] = _run_tracked("opportunity_discovery", trigger, self._discover,
                                            stage="discovery", parent_run_id=parent_id)

        # 4-8. Research + qualify + score (evidence-first, spec §7)
        results["research"] = _run_tracked("research", trigger, self._research_and_qualify,
                                           stage="research", parent_run_id=parent_id)

        # 9-12. Outreach
        results["outreach"] = _run_tracked("outreach", trigger, self._execute_outreach,
                                           stage="outreach", parent_run_id=parent_id)

        # 13-15. Analytics + learning
        results["analytics"] = _run_tracked("analytics", trigger, self._analytics_quick,
                                            stage="analytics", parent_run_id=parent_id)

        session = get_session()
        try:
            run = session.get(AgentRun, parent_id)
            run.status = "DONE"
            run.finished_at = datetime.now(timezone.utc)
            run.metrics = {"children": list(results.keys()), "outcome": _classify_outcome(results)}
            session.commit()
        finally:
            session.close()
        return results

    # ------------------------------------------------------------------
    def _check_inbox(self) -> dict:
        # Inbound messages arrive via the API webhook; nothing to poll here by
        # default. Extended providers (e.g. Brevo webhooks) hook into api.py.
        return {"items_processed": 0, "note": "inbound handled via webhook"}

    def _discover(self) -> dict:
        from models import Organization, RunOutput  # noqa: F401
        from services.entity_resolution import resolve_organization
        from services.grants_tenders import OpportunityIntelligenceAgent
        from services.jobs import JobPlacementAgent
        from services.research import OpportunityDiscoveryAgent
        from services.strategy_learning import boosted_queries

        discovery = OpportunityDiscoveryAgent(queries_override=boosted_queries())
        hits = discovery.run()
        grants = OpportunityIntelligenceAgent().discover()
        jobs = JobPlacementAgent().discover()

        # Entity-resolved deduplication (spec §11) instead of exact-domain-only
        from database import get_session as _gs
        from services.search import normalize_domain
        session = _gs()
        created = 0
        outputs: list[tuple[str, int, str]] = []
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
                # entity resolution: name-based duplicates against known orgs
                resolution = resolve_organization(
                    name=hit["org_name"], website=r["url"], domain=domain,
                    country=hit.get("country"), session=session,
                )
                if resolution.matched:
                    continue
                org = Organization(
                    name=hit["org_name"], website=r["url"], domain=domain,
                    country=hit.get("country"), source=r["source"], source_url=r["url"],
                    is_demo=(r["source"] == "offline-seed"),
                    evidence=[{"claim": r["snippet"], "url": r["url"], "fetched_at":
                               datetime.now(timezone.utc).isoformat()}],
                )
                session.add(org)
                session.flush()
                outputs.append(("Organization", org.id, "created"))
                created += 1
            session.commit()
        finally:
            session.close()
        _record_outputs_for_current_run(outputs)
        return {"items_processed": len(hits), "organizations_created": created,
                "grant_tender_stats": grants, "job_stats": jobs}

    def _research_and_qualify(self) -> dict:
        from database import get_session as _gs
        from models import Contact, Lead, Organization, ResearchReport, TimelineEvent
        from services.contact_verification import verification_state
        from services.research_plan import build_plan, execute_plan
        from services.lead_scoring import score_lead, recommend_service

        session = _gs()
        outputs: list[tuple[str, int, str]] = []
        try:
            unprocessed = session.execute(
                select(Organization).where(~Organization.id.in_(
                    select(Lead.organization_id).where(Lead.organization_id.is_not(None))
                ))
            ).scalars().all()
            # limit batch size for cost control
            unprocessed = unprocessed[:20]
            stats = {"researched": 0, "leads": 0}
            for org in unprocessed:
                # evidence-first research plan (spec §5/§6/§7)
                plan = build_plan("partnership", org.name, country=org.country, depth=2)
                result = execute_plan(plan)
                evidence = result["evidence"]
                signals = result["signals"]
                conf_report = result["confidence"]

                org.description = (evidence[0].get("claim") or "") if evidence else None
                org.evidence = evidence or org.evidence or []
                session.flush()

                if not evidence:
                    continue  # no public evidence — do not fabricate a lead

                # service recommendation (spec §77) + transparent scoring (§21)
                services = recommend_service(signals, org.org_type)
                primary_service = services[0]["service"] if services else "consulting"
                contacts_rows = session.execute(
                    select(Contact).where(Contact.organization_id == org.id)
                ).scalars().all()
                contact_infos = [{
                    "email": c.email, "role": c.role or c.role_type,
                    "verification_state": c.verification_state or "FORMAT_VALID",
                    "is_opted_out": c.is_opted_out, "is_primary": c.is_primary,
                } for c in contacts_rows]

                scoring = score_lead(
                    service_offer=primary_service, evidence=evidence, signals=signals,
                    country=org.country, org_type=org.org_type,
                    size_band=org.size_band, contacts=contact_infos,
                )
                if scoring["priority"] == "IGNORE":
                    continue
                value, currency, note = _estimate_value(primary_service)
                lead = Lead(
                    organization_id=org.id,
                    title=f"{org.name} — {primary_service} opportunity",
                    category=_category_for(primary_service, signals),
                    service_offer=primary_service,
                    stage="QUALIFIED" if scoring["lead_score"] >= 60 else "RESEARCHING",
                    lead_score=scoring["lead_score"],
                    confidence_score=scoring["confidence"],
                    priority=scoring["priority"],
                    estimated_value=value, estimated_value_currency=currency,
                    value_estimate_note=f"Estimated Opportunity Value — {note}",
                    opportunity_summary=_opportunity_summary(evidence, signals),
                    afritech_solution=[s["service"] for s in services],
                    score_breakdown=scoring["breakdown"],
                    confidence_report=conf_report,
                    signals=signals,
                    evidence=evidence,
                    validation_status="PENDING",
                )
                session.add(lead)
                session.flush()
                report = ResearchReport(lead_id=lead.id, organization_id=org.id,
                                        profile={"evidence": evidence, "signals": signals,
                                                 "confidence": conf_report,
                                                 "score_breakdown": scoring["breakdown"]},
                                        sources=evidence, confidence=scoring["confidence"])
                session.add(report)
                session.flush()
                lead.research_report_id = report.id
                session.add(TimelineEvent(lead_id=lead.id, event_type="DISCOVERED",
                                          detail=f"Evidence-based lead (confidence {conf_report['overall_confidence']:.0%}, {conf_report['independent_source_count']} independent sources)"))
                session.add(TimelineEvent(lead_id=lead.id, event_type="QUALIFIED",
                                          detail=f"Score {scoring['lead_score']} ({scoring['priority']}) — {'; '.join(scoring['reasons'][:3])}"))
                outputs.append(("Lead", lead.id, "created"))
                outputs.append(("ResearchReport", report.id, "created"))
                stats["leads"] += 1

                # Decision-maker research (spec §12) with verification (§13):
                # best effort — never fabricate emails; prefer verified channels.
                try:
                    from services.research import ResearchAgent
                    dms = ResearchAgent().get_decision_makers({"organization": org.name,
                                                               "evidence": evidence})
                    for dm in dms[:3]:
                        email = dm.get("email")
                        state, conf, _detail = verification_state(email, org.domain)
                        contact = Contact(
                            organization_id=org.id, full_name=dm.get("full_name"),
                            role=dm.get("role"), role_type=dm.get("role_type"),
                            email=email, linkedin=dm.get("linkedin"),
                            source=dm.get("source") or "research",
                            verification_state=state, verification_confidence=conf,
                            email_verified=(state in ("DOMAIN_VALID", "VERIFIED")),
                            verification_method=f"pipeline:{state}",
                        )
                        session.add(contact)
                        session.flush()
                        outputs.append(("Contact", contact.id, "created"))
                        if lead.decision_maker_id is None:
                            lead.decision_maker_id = contact.id
                except RateLimitError:
                    raise  # must reach _run_tracked so the retry gets scheduled
                except Exception:  # noqa: BLE001
                    logger.debug("Decision-maker research skipped for %s", org.name)
            session.commit()
            _record_outputs_for_current_run(outputs)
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
    def _step_runners(self) -> dict[str, callable]:
        """Map agent_name -> the same per-step runner the daily cycle uses."""
        from services.followups import FollowUpAgent
        return {
            "master_orchestrator": self._check_inbox,
            "followup": FollowUpAgent().process_due,
            "opportunity_discovery": self._discover,
            "research": self._research_and_qualify,
            "outreach": self._execute_outreach,
            "analytics": self._analytics_quick,
        }

    def _run_steps(self, names: list[str], trigger: str, attempts: dict[str, int] | None = None) -> dict:
        """Re-run a list of agent steps, recording a fresh AgentRun each."""
        if not names:
            return {"items_processed": 0, "retried_steps": [], "note": "nothing to retry"}
        attempts = attempts or {}
        runners = self._step_runners()
        results: dict = {}
        for name in names:
            fn = runners.get(name)
            if fn is None:
                results[name] = {"error": f"no runner configured for step {name}"}
                continue
            results[name] = _run_tracked(name, trigger, fn, retry_attempts=attempts.get(name, 0))
        return {"items_processed": len(names), "retried_steps": names, "results": results}

    def retry_failed(self, trigger: str = "manual-retry") -> dict:
        """Re-run ONLY the agent steps whose last run FAILED (spec §38/§48)."""
        from database import get_session as _gs
        from models import AgentRun

        session = _gs()
        try:
            failed = session.execute(
                select(AgentRun).where(AgentRun.status == "FAILED")
            ).scalars().all()
            names = sorted({r.agent_name for r in failed})
            for run in failed:
                run.status = "RETRIED"
            session.commit()
        finally:
            session.close()
        return self._run_steps(names, trigger)

    def retry_due(self, trigger: str = "scheduler-retry") -> dict:
        """Re-run agent steps whose rate-limit retry is now due (spec §40)."""
        from database import get_session as _gs
        from models import AgentRun

        now = datetime.now(timezone.utc)
        session = _gs()
        try:
            scheduled = session.execute(
                select(AgentRun).where(AgentRun.status == "RETRY_SCHEDULED")
            ).scalars().all()
            due: list[AgentRun] = []
            names: set[str] = set()
            attempts: dict[str, int] = {}
            for run in scheduled:
                retry_at = (run.metrics or {}).get("retry_at")
                if retry_at and _parse_dt(retry_at) <= now:
                    due.append(run)
                    names.add(run.agent_name)
                    attempts[run.agent_name] = max(
                        attempts.get(run.agent_name, 0),
                        int((run.metrics or {}).get("attempts", 0) or 0),
                    )
            for run in due:
                run.status = "RETRIED"
            session.commit()
        finally:
            session.close()
        return self._run_steps(sorted(names), trigger, attempts=attempts)

    # ------------------------------------------------------------------
    def run_weekly(self) -> dict:
        from services.analytics import AnalyticsAgent
        return _run_tracked("analytics", "schedule", AnalyticsAgent().weekly_review)

    def run_monthly(self) -> dict:
        """Monthly strategy optimization (spec §25/§30): the learning loop now
        actually changes behavior — StrategyMemory rates are recomputed and the
        orchestrator biases future research toward what worked."""
        from services.strategy_learning import refresh_strategy_memory
        return _run_tracked("analytics", "schedule", refresh_strategy_memory)


def _estimate_value(service_offer: str) -> tuple[float, str, str]:
    from services.research import LeadQualificationAgent
    return LeadQualificationAgent().estimate_value(service_offer)


def _category_for(service_offer: str, signals: list[dict]) -> list[str]:
    mapping = {
        "software": ["SOFTWARE_CLIENT"],
        "training": ["TRAINING_CLIENT"],
        "job_placement": ["EMPLOYER", "JOB_PLACEMENT_PARTNER"],
        "rural_digital_skills": ["RURAL_DIGITAL_SKILLS_PARTNER", "NGO_PARTNER"],
        "partnership": ["STRATEGIC_PARTNER"],
    }
    return mapping.get(service_offer, ["OTHER"])


def _opportunity_summary(evidence: list[dict], signals: list[dict]) -> str | None:
    signal = signals[0] if signals else None
    if signal:
        return signal.get("evidence", "")
    return evidence[0].get("claim") if evidence else None


def _record_outputs_for_current_run(outputs: list[tuple[str, int, str]]) -> None:
    """Record RunOutput rows against the AgentRun currently executing on this
    worker thread (spec §43). Uses the thread-local run_id set by _run_tracked
    so outputs never attach to a concurrent job's run (spec §39)."""
    if not outputs:
        return
    run_id = getattr(_run_local, "current_run_id", None)
    if not run_id:
        logger.debug("No active run on this thread — skipping run-output links")
        return
    session = get_session()
    try:
        for entity_type, entity_id, action in outputs:
            session.add(RunOutput(run_id=run_id, entity_type=entity_type,
                                  entity_id=entity_id, action=action))
        session.commit()
    except Exception:  # noqa: BLE001
        session.rollback()
    finally:
        session.close()


orchestrator = MasterOrchestrator()
