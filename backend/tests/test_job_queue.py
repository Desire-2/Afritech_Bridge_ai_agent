"""Tests for the async job queue (spec §38/§39/§40/§44)."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from models import Job


def _seed_job(session, job_type="discovery", status="QUEUED", attempts=0,
              heartbeat=None, idem=None):
    job = Job(job_type=job_type, status=status, attempts=attempts,
              heartbeat_at=heartbeat, idempotency_key=idem,
              max_attempts=2)
    session.add(job)
    session.commit()
    return job.id


def test_enqueue_returns_job_id_immediately(session):
    from services.job_queue import enqueue, job_status
    job_id = enqueue("discovery")
    assert job_id > 0
    status = job_status(job_id)
    assert status["status"] == "QUEUED"
    assert status["job_type"] == "discovery"


def test_idempotency_key_prevents_duplicate_jobs(session):
    from services.job_queue import enqueue
    first = enqueue("daily_cycle", idempotency_key="sched:daily_cycle:2026-08-09")
    second = enqueue("daily_cycle", idempotency_key="sched:daily_cycle:2026-08-09")
    assert first == second


def test_worker_runs_queued_job(session):
    from services.job_queue import run_worker_cycle
    _seed_job(session, job_type="discovery")
    stats = run_worker_cycle()
    assert stats["claimed"] == 1
    assert stats["status"] in ("SUCCESS", "NO_OPPORTUNITIES")
    # job finished with a terminal status
    from database import get_session
    s = get_session()
    try:
        job = s.get(Job, s.query(Job).first().id)
        assert job.status in ("SUCCESS", "NO_OPPORTUNITIES", "DEGRADED")
        assert job.finished_at is not None
    finally:
        s.close()


def test_worker_claim_is_optimistic_single_run(session):
    """A second worker must not claim the same job (optimistic lock)."""
    from services.job_queue import _claim_next
    _seed_job(session, job_type="discovery")
    first = _claim_next()
    assert first is not None
    second = _claim_next()
    assert second is None  # already claimed -> nothing left


def test_watchdog_recovers_stale_running_job(session):
    from services.job_queue import recover_stale_jobs
    stale = datetime.now(timezone.utc) - timedelta(seconds=3600)
    job_id = _seed_job(session, status="RUNNING", attempts=1, heartbeat=stale)
    recovered = recover_stale_jobs()
    assert recovered >= 1
    from database import get_session
    s = get_session()
    try:
        job = s.get(Job, job_id)
        assert job.status == "QUEUED"  # under max_attempts -> re-queued
    finally:
        s.close()


def test_watchdog_fails_exhausted_job(session):
    from services.job_queue import recover_stale_jobs
    stale = datetime.now(timezone.utc) - timedelta(seconds=3600)
    job_id = _seed_job(session, status="RUNNING", attempts=2, heartbeat=stale)  # max=2
    recover_stale_jobs()
    from database import get_session
    s = get_session()
    try:
        job = s.get(Job, job_id)
        assert job.status == "FAILED"
    finally:
        s.close()


def test_no_jobs_returns_none_flag(session):
    from services.job_queue import run_worker_cycle
    stats = run_worker_cycle()
    assert stats["none"] is True


def test_non_idempotent_failure_is_not_requeued(session):
    """Spec §40: a crashed discovery job must NOT be silently re-queued (it
    creates rows) — only idempotent job types are retried automatically."""
    from services.job_queue import run_worker_cycle
    from database import get_session

    _seed_job(session, job_type="discovery")  # attempts=0, max=2
    # Make the discovery handler raise so the failure path runs.
    import services.job_queue as jq
    original = jq._get_handler
    jq._get_handler = lambda *a, **k: (lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    try:
        stats = run_worker_cycle()
    finally:
        jq._get_handler = original
    assert stats["failed"] == 1  # NOT queued_again — non-idempotent
    assert "queued_again" not in stats
    s = get_session()
    try:
        job = s.query(Job).first()
        assert job.status == "FAILED"
    finally:
        s.close()


def test_idempotent_failure_is_requeued_once(session):
    """Spec §40: idempotent job types may be re-queued for another attempt."""
    from services.job_queue import run_worker_cycle
    from database import get_session

    _seed_job(session, job_type="retry_failed")  # idempotent, attempts=0, max=2
    import services.job_queue as jq
    original = jq._get_handler
    jq._get_handler = lambda *a, **k: (lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    try:
        stats = run_worker_cycle()
    finally:
        jq._get_handler = original
    assert stats.get("queued_again") == 1
    s = get_session()
    try:
        job = s.query(Job).first()
        assert job.status == "QUEUED"
        assert job.attempts == 1
    finally:
        s.close()


def test_run_outputs_attach_to_the_active_run(session):
    """Spec §43: RunOutput rows link to the AgentRun executing on THIS thread,
    not the most recent RUNNING row anywhere (multi-worker safety)."""
    from database import get_session
    from models import AgentRun, RunOutput
    from orchestrator import _record_outputs_for_current_run, _run_tracked

    # A stale/concurrent RUNNING run must NOT capture this thread's outputs.
    s = get_session()
    try:
        decoy = AgentRun(agent_name="other_worker", trigger="job", status="RUNNING")
        s.add(decoy)
        s.commit()
        decoy_id = decoy.id
    finally:
        s.close()

    def _step() -> dict:
        _record_outputs_for_current_run([("Organization", 999, "created")])
        return {"items_processed": 1}

    result = _run_tracked("research", "job", _step, job_id=7)
    assert result["items_processed"] == 1

    s = get_session()
    try:
        # Output must be on the run created by _run_tracked, not the decoy.
        real_run = s.query(AgentRun).filter(AgentRun.job_id == 7).first()
        assert real_run is not None
        out = s.query(RunOutput).filter(RunOutput.run_id == real_run.id).all()
        assert len(out) == 1 and out[0].entity_type == "Organization"
        decoy_outputs = s.query(RunOutput).filter(RunOutput.run_id == decoy_id).count()
        assert decoy_outputs == 0
        # Cleanup the decoy so other tests aren't confused.
        s.query(RunOutput).delete()
        s.query(AgentRun).delete()
        s.commit()
    finally:
        s.close()


def test_heartbeat_thread_keeps_long_job_alive(session, monkeypatch):
    """Spec §39/§44: the worker heartbeats during execution so a long job is
    never re-claimed by another worker's watchdog."""
    import threading
    import time as _time
    import services.job_queue as jq
    from services.job_queue import _heartbeat_loop
    from database import get_session

    monkeypatch.setattr(jq, "_HEARTBEAT_INTERVAL_SECONDS", 1)  # fast test
    job_id = _seed_job(session, status="RUNNING")
    stop = threading.Event()
    t = threading.Thread(target=_heartbeat_loop, args=(job_id, stop), daemon=True)
    t.start()
    _time.sleep(2.2)  # > two heartbeat intervals
    stop.set()
    t.join(timeout=2)
    s = get_session()
    try:
        job = s.get(Job, job_id)
        assert job.heartbeat_at is not None
        hb = job.heartbeat_at
        if hb.tzinfo is None:
            hb = hb.replace(tzinfo=timezone.utc)  # SQLite stores naive
        age = (datetime.now(timezone.utc) - hb).total_seconds()
        assert age < 5  # heartbeat refreshed while the job ran
    finally:
        s.close()
