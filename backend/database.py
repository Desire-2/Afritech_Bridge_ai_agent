"""Database engine/session management (SQLAlchemy 2.0).

SQLite by default (zero-config, files under ./data), PostgreSQL via
DATABASE_URL in production — matching the rest of the AfriTech Bridge stack.
"""
from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from config import BASE_DIR, settings

logger = logging.getLogger("agent.db")

# Ensure the data directory exists for SQLite
if settings.database_url.startswith("sqlite"):
    (BASE_DIR / "data").mkdir(parents=True, exist_ok=True)


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


def _build_engine() -> Engine:
    url = settings.database_url
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    kwargs: dict = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):
        # Enable foreign keys + WAL for reliability on SQLite
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, connection_record):  # noqa: ANN001
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return engine


engine = _build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db() -> None:
    """Create all tables. Imported models register themselves on Base."""
    from models import (  # noqa: F401  (ensures all models are imported)
        AgentRun,
        AgentTask,
        AuditLog,
        Contact,
        Conversation,
        FollowUp,
        Grant,
        Job,
        JobOpportunity,
        KnowledgeEntry,
        Lead,
        LoginAttempt,
        Meeting,
        Message,
        Opportunity,
        Organization,
        OutreachCampaign,
        Partnership,
        Proposal,
        ResearchReport,
        Response,
        RunOutput,
        SearchCache,
        StrategyMemory,
        StrategySignal,
        SuppressionList,
        Tender,
        TimelineEvent,
    )

    Base.metadata.create_all(bind=engine)
    # Non-destructive upgrades for pre-existing databases (spec §41/§95)
    try:
        from migrations import run_migrations
        run_migrations()
    except Exception:  # noqa: BLE001
        logger.exception("Schema migration pass failed (continuing)")
    logger.info("Database initialized (%s)", "sqlite" if settings.database_url.startswith("sqlite") else "postgres")


def get_session() -> Session:
    return SessionLocal()


def session_scope():
    """Context manager yielding a session, committing on success, rolling back
    on error and always closing."""
    from contextlib import contextmanager

    @contextmanager
    def _scope():
        session = SessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    return _scope()


# Ensure base data dirs exist
(BASE_DIR / "data").mkdir(parents=True, exist_ok=True)
(BASE_DIR / "logs").mkdir(parents=True, exist_ok=True)
