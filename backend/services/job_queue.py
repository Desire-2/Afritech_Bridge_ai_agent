"""Background job queue (spec §38/§39/§40/§44).

A DB-backed queue with an in-process worker loop. The HTTP API enqueues jobs
and returns the job_id immediately (never blocks for minutes); a background
worker executes them. The queue survives API restarts (rows persist), is safe
with multiple workers (optimistic claim + heartbeat), and a watchdog recovers
stale RUNNING jobs.

Idempotency (spec §40): every job carries an idempotency_key; enqueueing a
job whose key already exists returns the existing job_id. If a worker crashes
after side effects but before the job is marked done, the watchdog re-queues
it once (max_attempts) — never an unbounded loop.

Distributed deployment: run one or more `python -m services.job_queue --worker`
processes; they coordinate through the jobs table. No Redis required (spec §89
local-first), though a Redis/Celery deployment can be layered on later without
changing the API contract.
"""
from __future__ import annotations

import logging
import os
import socket
import threading
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from config import settings
from database import get_session
from models import AgentRun, Job

logger = logging.getLogger("agent.jobs")

WORKER_NAME = os.getenv("AGENT_WORKER_NAME", f"worker-{socket.gethostname()}-{os.getpid()}")
STALE_AFTER_SECONDS = int(os.getenv("AGENT_JOB_STALE_SECONDS", "600"))
POLL_INTERVAL_SECONDS = float(os.getenv("AGENT_JOB_POLL_SECONDS", "2"))


# ---------------------------------------------------------------------------
# Enqueue
# ---------------------------------------------------------------------------
def enqueue(job_type: str, payload: dict | None = None, *,
            idempotency_key: str | None = None, max_attempts: int = 2) -> int:
    """Create a job and return its id. If idempotency_key matches an existing
    job (any status), return that job's id instead (spec §40). The unique
    index on idempotency_key makes concurrent duplicate enqueues safe: on an
    IntegrityError race the winner's job id is returned."""
    from sqlalchemy.exc import IntegrityError
    session = get_session()
    try:
        if idempotency_key:
            existing = session.execute(
                select(Job).where(Job.idempotency_key == idempotency_key)
            ).scalars().first()
            if existing:
                return existing.id
        job = Job(job_type=job_type, payload=payload or {},
                  status="QUEUED", max_attempts=max_attempts,
                  idempotency_key=idempotency_key)
        session.add(job)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            # another worker inserted the same key first
            existing = session.execute(
                select(Job).where(Job.idempotency_key == idempotency_key)
            ).scalars().first()
            if existing:
                return existing.id
            raise
        session.refresh(job)
        return job.id
    finally:
        session.close()


def job_status(job_id: int) -> dict | None:
    session = get_session()
    try:
        job = session.get(Job, job_id)
        if not job:
            return None
        return {
            "id": job.id, "job_type": job.job_type, "status": job.status,
            "attempts": job.attempts, "max_attempts": job.max_attempts,
            "result": job.result, "error": job.error, "claimant": job.claimant,
            "created_at": job.created_at.isoformat() if job.created_at else None,
            "started_at": job.started_at.isoformat() if job.started_at else None,
            "finished_at": job.finished_at.isoformat() if job.finished_at else None,
        }
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Claim / finish (multi-worker safe via optimistic update)
# ---------------------------------------------------------------------------
def _claim_next() -> Job | None:
    """Atomically claim the oldest QUEUED job. Optimistic: select candidate,
    then UPDATE ... WHERE status='QUEUED' — a second worker racing on the same
    row sees rowcount 0 and skips it."""
    session = get_session()
    try:
        candidate = session.execute(
            select(Job).where(Job.status == "QUEUED").order_by(Job.created_at).limit(1)
        ).scalars().first()
        if candidate is None:
            return None
        now = datetime.now(timezone.utc)
        result = session.execute(
            update(Job)
            .where(Job.id == candidate.id, Job.status == "QUEUED")
            .values(status="RUNNING", claimant=WORKER_NAME,
                    started_at=now, heartbeat_at=now, attempts=Job.attempts + 1)
        )
        if result.rowcount == 0:
            return None  # another worker claimed it
        session.commit()
        session.refresh(candidate)
        return candidate
    finally:
        session.close()


def _finish(job_id: int, status: str, result: dict | None = None, error: str | None = None) -> None:
    session = get_session()
    try:
        session.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(status=status, result=result, error=error,
                    finished_at=datetime.now(timezone.utc))
        )
        session.commit()
    finally:
        session.close()


def _heartbeat(job_id: int) -> None:
    session = get_session()
    try:
        session.execute(
            update(Job).where(Job.id == job_id).values(heartbeat_at=datetime.now(timezone.utc))
        )
        session.commit()
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Watchdog (spec §44)
# ---------------------------------------------------------------------------
def recover_stale_jobs() -> int:
    """Re-queue or fail jobs stuck RUNNING past the stale timeout (worker crash,
    process kill). Jobs under max_attempts are re-queued; others FAILED.
    Returns number of jobs recovered."""
    session = get_session()
    recovered = 0
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=STALE_AFTER_SECONDS)
        stale = session.execute(
            select(Job).where(Job.status == "RUNNING", Job.heartbeat_at < cutoff)
        ).scalars().all()
        for job in stale:
            if job.attempts >= job.max_attempts:
                session.execute(
                    update(Job).where(Job.id == job.id)
                    .values(status="FAILED", error="watchdog: max attempts exceeded",
                            finished_at=datetime.now(timezone.utc))
                )
                logger.warning("Job %d watchdog-FAILED after %d attempts", job.id, job.attempts)
            else:
                session.execute(
                    update(Job).where(Job.id == job.id)
                    .values(status="QUEUED", claimant=None, heartbeat_at=None,
                            error="watchdog: recovered stale run")
                )
                logger.warning("Job %d watchdog-requeued (attempt %d)", job.id, job.attempts + 1)
            recovered += 1
        session.commit()
    finally:
        session.close()
    return recovered


def cleanup_stale_agent_runs(max_age_minutes: int | None = None) -> int:
    """Watchdog for AgentRun rows stuck in RUNNING (spec §44)."""
    from migrations import cleanup_stale_runs
    return cleanup_stale_runs(max_age_minutes or settings.daily_run_hour * 15 or 120)


# ---------------------------------------------------------------------------
# Handlers (spec §38): map job_type -> orchestrator callable
# ---------------------------------------------------------------------------
def _get_handler(job_type: str, job_id: int | None = None):
    """Map job_type -> a callable that runs the step WITH AgentRun tracking
    (spec §42): every job records a run so the dashboard can inspect what it
    produced. The run is linked to the job via job_id."""
    from orchestrator import _run_tracked, orchestrator

    def tracked(name, fn):
        return lambda: _run_tracked(name, "job", fn, job_id=job_id)

    handlers = {
        "daily_cycle": lambda: orchestrator.run_daily_cycle(trigger="job"),
        "discovery": tracked("opportunity_discovery", orchestrator._discover),
        "research": tracked("research", orchestrator._research_and_qualify),
        "outreach": tracked("outreach", orchestrator._execute_outreach),
        "retry_failed": lambda: orchestrator.retry_failed(trigger="manual-retry"),
        "retry_due": lambda: orchestrator.retry_due(trigger="scheduler-retry"),
    }
    return handlers.get(job_type)


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------
# Heartbeat cadence: workers update a long-running job's heartbeat_at every
# few seconds so the watchdog (recover_stale_jobs) never re-claims a job that
# is still alive — multi-worker safe (spec §39/§44).
_HEARTBEAT_INTERVAL_SECONDS = 20

# Job types whose handlers are safe to re-run after a crash/exception. These
# never create side effects twice (they re-query state and only re-run the
# actual work that previously FAILED). Everything else is re-queued only up
# to its own attempts, never unboundedly.
_IDEMPOTENT_JOB_TYPES = {"retry_failed", "retry_due"}


def _heartbeat_loop(job_id: int, stop: threading.Event) -> None:
    """Update heartbeat_at until the job finishes (daemon thread)."""
    while not stop.wait(_HEARTBEAT_INTERVAL_SECONDS):
        try:
            _heartbeat(job_id)
        except Exception:  # noqa: BLE001
            return


def run_worker_cycle() -> dict:
    """Process at most one job (used by the test-friendly run_worker loop and
    by tests directly). Returns stats about the cycle."""
    stats = {"claimed": 0, "done": 0, "failed": 0, "none": False}
    recovered = recover_stale_jobs()
    stats["recovered"] = recovered
    job = _claim_next()
    if job is None:
        stats["none"] = True
        return stats
    stats["claimed"] = 1
    handler = _get_handler(job.job_type, job.id)
    try:
        if handler is None:
            _finish(job.id, "FAILED", error=f"no handler for job type {job.job_type}")
            stats["failed"] = 1
            return stats
        # Heartbeat during execution so a long research cycle is never
        # re-claimed by another worker's watchdog (spec §39/§44).
        stop = threading.Event()
        heartbeat = threading.Thread(
            target=_heartbeat_loop, args=(job.id, stop), daemon=True,
        )
        heartbeat.start()
        try:
            result = handler()
        finally:
            stop.set()
        status = _classify_result(result)
        _finish(job.id, status, result=result)
        stats["done"] = 1
        stats["status"] = status
    except Exception as exc:  # noqa: BLE001
        logger.exception("Job %d (%s) failed", job.id, job.job_type)
        error = f"{exc.__class__.__name__}: {exc}"[:1000]
        if job.attempts < job.max_attempts and job.job_type in _IDEMPOTENT_JOB_TYPES:
            # only idempotent handlers are re-queued for another attempt
            _finish(job.id, "QUEUED", error=error)
            stats["queued_again"] = 1
        else:
            _finish(job.id, "FAILED", error=error)
            stats["failed"] = 1
    return stats


def _classify_result(result: dict) -> str:
    """Success semantics (spec §45): a run that found no opportunities must
    not look identical to a highly productive one."""
    if not isinstance(result, dict):
        return "SUCCESS"
    error = result.get("error")
    if error:
        return "DEGRADED"
    total = 0
    for key in ("items_processed", "organizations_created", "leads", "queued",
                "sent", "executed", "grants", "tenders", "signals_applied"):
        total += int(result.get(key, 0) or 0)
    if total == 0:
        return "NO_OPPORTUNITIES"
    return "SUCCESS"


def run_worker(once: bool = False) -> None:
    """Worker main loop: poll the queue, heartbeat long-running jobs.
    Exit on KeyboardInterrupt."""
    logger.info("Job worker started: %s (stale=%ss)", WORKER_NAME, STALE_AFTER_SECONDS)
    while True:
        try:
            run_worker_cycle()
        except Exception:  # noqa: BLE001
            logger.exception("Worker cycle error")
        if once:
            return
        time.sleep(POLL_INTERVAL_SECONDS)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_worker()
