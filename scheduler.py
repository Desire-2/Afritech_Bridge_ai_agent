"""Scheduling (spec §25): the system operates continuously with configurable
intervals. All intervals come from settings (.env) so no code changes are
needed to reconfigure cadence.
"""
from __future__ import annotations

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from config import settings

logger = logging.getLogger("agent.scheduler")


def build_scheduler() -> BackgroundScheduler:
    from orchestrator import orchestrator

    scheduler = BackgroundScheduler(timezone=settings.timezone)

    # Every hour: check incoming messages/responses (webhook also covers this)
    scheduler.add_job(
        orchestrator._check_inbox, IntervalTrigger(minutes=settings.check_inbox_interval_minutes),
        id="check_inbox", name="Check incoming messages", replace_existing=True,
    )

    # Every 3 hours: urgent opportunities
    scheduler.add_job(
        _urgent_discovery, IntervalTrigger(hours=settings.urgent_search_interval_hours),
        id="urgent_discovery", name="Urgent opportunity search", replace_existing=True,
    )

    # Every 6 hours: research new leads
    scheduler.add_job(
        _research_leads, IntervalTrigger(hours=settings.research_interval_hours),
        id="research_leads", name="Research new leads", replace_existing=True,
    )

    # Daily: full autonomous workflow (spec §43)
    scheduler.add_job(
        orchestrator.run_daily_cycle, CronTrigger(hour=settings.daily_run_hour, minute=0),
        id="daily_cycle", name="Daily autonomous workflow", replace_existing=True,
    )

    # Weekly: analytics & strategy review
    scheduler.add_job(
        orchestrator.run_weekly, CronTrigger(day_of_week=settings.weekly_run_day,
                                             hour=settings.weekly_run_hour, minute=0),
        id="weekly_review", name="Weekly performance review", replace_existing=True,
    )

    # Monthly: strategy optimization
    scheduler.add_job(
        orchestrator.run_monthly, CronTrigger(day=settings.monthly_run_day, hour=8, minute=0),
        id="monthly_strategy", name="Monthly strategy optimization", replace_existing=True,
    )

    return scheduler


def _urgent_discovery() -> dict:
    from services.research import OpportunityDiscoveryAgent
    agent = OpportunityDiscoveryAgent()
    hits = agent.urgent_run()
    logger.info("Urgent discovery: %d hits", len(hits))
    return {"items_processed": len(hits), "hits": hits[:5]}


def _research_leads() -> dict:
    from orchestrator import orchestrator
    return orchestrator._research_and_qualify()


def start_scheduler() -> BackgroundScheduler:
    scheduler = build_scheduler()
    scheduler.start()
    logger.info(
        "Scheduler started — inbox every %dm, urgent every %dh, research every %dh, "
        "daily %02d:00, weekly %s %02d:00",
        settings.check_inbox_interval_minutes, settings.urgent_search_interval_hours,
        settings.research_interval_hours, settings.daily_run_hour,
        settings.weekly_run_day, settings.weekly_run_hour,
    )
    return scheduler
