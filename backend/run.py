"""Entrypoint: starts the FastAPI dashboard API + the autonomous scheduler
+ the background job worker (spec §38/§39).

Usage:
    python run.py                        # dev: API + scheduler + in-process worker
    python -m services.job_queue         # dedicated worker process (production)
    gunicorn api:app -c gunicorn.conf.py # production API (scheduler/worker separate)
"""
from __future__ import annotations

import logging
import os
import sys
import threading
from pathlib import Path

# Ensure imports work from anywhere
sys.path.insert(0, str(Path(__file__).resolve().parent))

import uvicorn  # noqa: E402

from config import settings  # noqa: E402

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("agent.run")


def start_worker_thread() -> threading.Thread | None:
    """Run the job worker in-process when no dedicated worker is configured.
    AGENT_WORKER=0 disables it (production: run `python -m services.job_queue`)."""
    if os.getenv("AGENT_WORKER", "1") == "0":
        return None
    from services.job_queue import run_worker
    thread = threading.Thread(target=run_worker, name="agent-worker", daemon=True)
    thread.start()
    logger.info("Background job worker started (in-process; AGENT_WORKER=0 to disable)")
    return thread


def main() -> None:
    from database import init_db
    from knowledge_base import sync_knowledge_to_db
    from scheduler import start_scheduler

    init_db()
    synced = sync_knowledge_to_db()
    logger.info("Knowledge base synced: %d entries", synced)

    worker = None
    if os.getenv("AGENT_WORKER", "1") != "0":
        worker = start_worker_thread()

    scheduler = None
    if os.getenv("AGENT_SCHEDULER", "1") != "0":
        scheduler = start_scheduler()
        logger.info("Autonomous scheduler running")

    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))
    logger.info("Starting dashboard API on http://%s:%s/dashboard", host, port)
    try:
        uvicorn.run("api:app", host=host, port=port, reload=False)
    finally:
        if scheduler:
            scheduler.shutdown(wait=False)
        if worker:
            worker.join(timeout=2)


if __name__ == "__main__":
    main()
