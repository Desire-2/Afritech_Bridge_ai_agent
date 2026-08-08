"""Entrypoint: starts the FastAPI dashboard API + the autonomous scheduler.

Usage:
    python run.py                     # dev (uvicorn, reload)
    gunicorn api:app -c gunicorn.conf.py   # production
"""
from __future__ import annotations

import logging
import os
import sys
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


def main() -> None:
    from database import init_db
    from knowledge_base import sync_knowledge_to_db
    from scheduler import start_scheduler

    init_db()
    synced = sync_knowledge_to_db()
    logger.info("Knowledge base synced: %d entries", synced)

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


if __name__ == "__main__":
    main()
