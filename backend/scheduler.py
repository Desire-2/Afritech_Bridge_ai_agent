"""Scheduling (spec §25/§39): the system operates continuously with
configurable intervals. Scheduled work is ENQUEUED to the background job
queue (services/job_queue.py) rather than run inline, so the scheduler only
needs to be alive for the enqueue tick — the actual work survives API restarts
and runs on the worker process(es). The in-process APScheduler handles cron
cadence; in production run a dedicated worker for the queue.
"""
from __future__ import annotations

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from config import settings

logger = logging.getLogger("agent.scheduler")


def _enqueue(job_type: str, key: str) -> None:
    """Enqueue a job with a daily idempotency key so multiple scheduler ticks
    (or restarts) never duplicate the same scheduled run (spec §40)."""
    from datetime import datetime, timezone
    from services.job_queue import enqueue
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    enqueue(job_type, idempotency_key=f"sched:{job_type}:{day}", max_attempts=2)


def build_scheduler() -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone=settings.timezone)

    # Every hour: check incoming messages/responses (webhook also covers this)
    scheduler.add_job(
        lambda: _enqueue("daily_cycle", "check_inbox"),
        IntervalTrigger(minutes=settings.check_inbox_interval_minutes),
        id="check_inbox", name="Check incoming messages", replace_existing=True,
    )

    # Every 3 hours: urgent opportunities
    scheduler.add_job(
        lambda: _enqueue("discovery", "urgent"),
        IntervalTrigger(hours=settings.urgent_search_interval_hours),
        id="urgent_discovery", name="Urgent opportunity search", replace_existing=True,
    )

    # Every 6 hours: research new leads
    scheduler.add_job(
        lambda: _enqueue("research", "research"),
        IntervalTrigger(hours=settings.research_interval_hours),
        id="research_leads", name="Research new leads", replace_existing=True,
    )

    # Rate-limit recovery: re-run RETRY_SCHEDULED steps whose cooldown has passed
    scheduler.add_job(
        _retry_due_scheduled, IntervalTrigger(minutes=settings.retry_due_interval_minutes),
        id="retry_due", name="Retry rate-limited agent steps", replace_existing=True,
    )

    # Daily: full autonomous workflow (spec §43)
    scheduler.add_job(
        lambda: _enqueue("daily_cycle", "daily"),
        CronTrigger(hour=settings.daily_run_hour, minute=0),
        id="daily_cycle", name="Daily autonomous workflow", replace_existing=True,
    )

    # Weekly: analytics & strategy review
    scheduler.add_job(
        _weekly_scheduled, CronTrigger(day_of_week=settings.weekly_run_day,
                                       hour=settings.weekly_run_hour, minute=0),
        id="weekly_review", name="Weekly performance review", replace_existing=True,
    )

    # Monthly: strategy optimization (learning loop, spec §25/§30)
    scheduler.add_job(
        _monthly_scheduled, CronTrigger(day=settings.monthly_run_day, hour=8, minute=0),
        id="monthly_strategy", name="Monthly strategy optimization", replace_existing=True,
    )

    # Watchdog: recover stale RUNNING jobs + AgentRuns (spec §44)
    scheduler.add_job(
        _watchdog, IntervalTrigger(minutes=5), id="watchdog",
        name="Recover stale jobs", replace_existing=True,
    )

    return scheduler


def _retry_due_scheduled() -> dict:
    from orchestrator import orchestrator
    return orchestrator.retry_due(trigger="scheduler-retry")


def _weekly_scheduled() -> dict:
    from orchestrator import orchestrator
    return orchestrator.run_weekly()


def _monthly_scheduled() -> dict:
    from orchestrator import orchestrator
    return orchestrator.run_monthly()


def _watchdog() -> dict:
    from services.job_queue import recover_stale_jobs
    jobs = recover_stale_jobs()
    runs = 0
    try:
        from services.job_queue import cleanup_stale_agent_runs
        runs = cleanup_stale_agent_runs()
    except Exception:  # noqa: BLE001
        logger.exception("AgentRun watchdog failed")
    return {"jobs_recovered": jobs, "runs_marked_stale": runs}


def start_scheduler() -> BackgroundScheduler:
    scheduler = build_scheduler()
    scheduler.start()
    logger.info(
        "Scheduler started — jobs enqueued: inbox every %dm, urgent every %dh, "
        "research every %dh, daily %02d:00, weekly %s %02d:00, watchdog 5m",
        settings.check_inbox_interval_minutes, settings.urgent_search_interval_hours,
        settings.research_interval_hours, settings.daily_run_hour,
        settings.weekly_run_day, settings.weekly_run_hour,
    )
    return scheduler


if __name__ == "__main__":
    """Standalone scheduler process (spec §39): `python -m scheduler` runs only
    the APScheduler cadence — work is enqueued to the DB-backed job queue and
    executed by the worker process(es). Survives API restarts; safe to run one
    instance per environment (idempotency keys prevent duplicate scheduled
    runs)."""
    import logging as _logging

    _logging.basicConfig(
        level=getattr(_logging, settings.log_level.upper(), _logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    from database import init_db
    from knowledge_base import sync_knowledge_to_db

    init_db()
    sync_knowledge_to_db()
    scheduler = start_scheduler()
    logger.info("Standalone scheduler running — Ctrl+C to stop")
    try:
        import signal
        import time
        signal.pause()
    except (KeyboardInterrupt, SystemExit):
        scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")
