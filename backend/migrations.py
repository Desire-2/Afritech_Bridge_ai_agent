"""Idempotent schema migrations (spec §41/§95).

The project uses SQLAlchemy ``create_all`` for new databases, but existing
SQLite/PostgreSQL databases need incremental, non-destructive upgrades.
This module adds new columns/indexes that landed after the original schema
was deployed. Every statement is idempotent:

  - SQLite: ``ALTER TABLE ... ADD COLUMN`` wrapped in a try/except for
    duplicate-column errors (SQLite has no IF NOT EXISTS for columns).
  - PostgreSQL: ``ADD COLUMN IF NOT EXISTS`` / ``CREATE INDEX IF NOT EXISTS``.

New tables are handled automatically by ``create_all``; this file only
covers columns on pre-existing tables.
"""
from __future__ import annotations

import logging

from sqlalchemy import text

from database import engine

logger = logging.getLogger("agent.migrations")

# (table, column, ddl_type) — ddl_type must be valid for both SQLite and
# PostgreSQL. NULLable so existing rows are unaffected.
_ADD_COLUMNS: list[tuple[str, str, str]] = [
    # Lead scoring 2.0 — transparent breakdown (spec §21)
    ("leads", "score_breakdown", "JSON"),
    ("leads", "research_depth", "INTEGER"),
    # Contact verification pipeline states (spec §13)
    ("contacts", "verification_state", "VARCHAR(30)"),
    ("contacts", "verification_confidence", "FLOAT"),
    # Run management (spec §42/§43)
    ("agent_runs", "parent_run_id", "INTEGER"),
    ("agent_runs", "job_id", "INTEGER"),
    ("agent_runs", "stage", "VARCHAR(50)"),
    ("agent_runs", "retry_count", "INTEGER"),
    ("agent_runs", "duration_seconds", "FLOAT"),
    # Organizations: aliases + entity resolution (spec §11)
    ("organizations", "aliases", "JSON"),
    ("organizations", "normalized_name", "VARCHAR(300)"),
    # Messages: conversation memory / replies linking (spec §31/§33)
    ("messages", "conversation_id", "INTEGER"),
    ("messages", "in_reply_to_message_id", "INTEGER"),
    # Opportunities: deadline intelligence + signals (spec §20)
    ("opportunities", "deadline_status", "VARCHAR(20)"),
    ("opportunities", "signals", "JSON"),
    ("opportunities", "eligibility_score", "INTEGER"),
    ("opportunities", "fit_score", "INTEGER"),
    # Follow-ups: context-aware timing (spec §34)
    ("followups", "context", "VARCHAR(50)"),
    # NOTE: TIMESTAMP (not DATETIME) — DATETIME is SQLite-only and makes the
    # whole migration pass fail on PostgreSQL with "type datetime does not
    # exist". TIMESTAMP is portable across both dialects.
    ("followups", "retry_at", "TIMESTAMP"),
    # Leads: multilingual + signal evidence (spec §14/§16)
    ("leads", "languages", "JSON"),
    ("leads", "signals", "JSON"),
    ("leads", "confidence_report", "JSON"),
]


def run_migrations() -> int:
    """Apply pending column migrations. Returns number of columns added.

    Every column addition runs in its own savepoint so a single failure (e.g.
    a bad DDL type for the active dialect) never aborts the whole pass — the
    rest of the columns still get added and the failure is logged. This is
    exactly what previously happened with DATETIME on PostgreSQL: one invalid
    type rolled back every pending migration.
    """
    added = 0
    dialect = engine.dialect.name
    with engine.begin() as conn:
        for table, column, ddl_type in _ADD_COLUMNS:
            # Savepoint per column: a failure here rolls back only this column.
            with conn.begin_nested():
                try:
                    exists = _column_exists(conn, table, column, dialect)
                    if exists:
                        continue
                    if dialect == "postgresql":
                        conn.execute(text(
                            f'ALTER TABLE {table} ADD COLUMN IF NOT EXISTS '
                            f'"{column}" {ddl_type}'
                        ))
                    else:
                        conn.execute(text(
                            f'ALTER TABLE {table} ADD COLUMN "{column}" {ddl_type}'
                        ))
                    added += 1
                    logger.info("Migrated: added %s.%s (%s)", table, column, ddl_type)
                except Exception as exc:  # noqa: BLE001 — per-column, non-fatal
                    logger.warning(
                        "Migration skipped %s.%s (%s): %s", table, column, ddl_type, exc
                    )

    # Indexes (PostgreSQL only — SQLite tables are fresh via create_all)
    if dialect == "postgresql":
        with engine.begin() as conn:
            conn.execute(text(
                'CREATE INDEX IF NOT EXISTS ix_organizations_normalized_name '
                'ON organizations (normalized_name)'
            ))
    if added:
        logger.info("Schema migrations complete: %d column(s) added", added)
    return added


def _column_exists(conn, table: str, column: str, dialect: str) -> bool:
    """Probe whether a column already exists (works for both dialects)."""
    try:
        if dialect == "postgresql":
            row = conn.execute(text(
                "SELECT 1 FROM information_schema.columns "
                "WHERE table_name = :t AND column_name = :c"
            ), {"t": table, "c": column}).first()
            return row is not None
        # SQLite: PRAGMA table_info
        cols = {r[1] for r in conn.execute(text(f'PRAGMA table_info({table})'))}
        return column in cols
    except Exception:  # noqa: BLE001 — table may not exist yet
        return False


def cleanup_stale_runs(max_age_minutes: int = 120) -> int:
    """Watchdog (spec §44): mark RUNNING AgentRuns older than the timeout as
    STALE so the system never shows infinite RUNNING states. Returns count."""
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import update

    from models import AgentRun

    cutoff = datetime.now(timezone.utc) - timedelta(minutes=max_age_minutes)
    with engine.begin() as conn:
        result = conn.execute(
            update(AgentRun)
            .where(AgentRun.status == "RUNNING", AgentRun.started_at < cutoff)
            .values(status="STALE", finished_at=datetime.now(timezone.utc),
                    error="Watchdog: run exceeded timeout and was marked stale")
        )
    return result.rowcount or 0
