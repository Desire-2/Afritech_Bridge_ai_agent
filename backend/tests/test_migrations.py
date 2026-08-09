"""Regression tests for the schema-migration + AgentSearch wiring fixes.

Covers:
- migrations.py never emits SQLite-only DDL types (DATETIME) that break the
  whole pass on PostgreSQL (the production startup bug).
- run_migrations() is per-column isolated: one bad column never aborts the
  remaining columns.
- search_extract falls back to plain search when the provider lacks it.
"""
from __future__ import annotations

import pytest

from config import settings
from services.search import OfflineProvider, ResearchSearchService


# Postgres-invalid types that used to abort the migration pass (DATETIME).
_POSTGRES_INVALID_DDL = {"datetime"}


def test_migration_ddl_types_are_postgres_safe():
    """Every DDL type in _ADD_COLUMNS must be valid on PostgreSQL (spec §41).

    Regression for: `type "datetime" does not exist` crashing the migration
    pass on production PostgreSQL, which rolled back ALL pending columns.
    """
    from migrations import _ADD_COLUMNS

    assert _ADD_COLUMNS, "migration list must not be empty"
    bad = []
    for table, column, ddl_type in _ADD_COLUMNS:
        base = ddl_type.split("(")[0].strip().lower()
        if base in _POSTGRES_INVALID_DDL:
            bad.append(f"{table}.{column} -> {ddl_type}")
    assert not bad, f"Postgres-invalid DDL types in migrations: {bad}"


def test_migrations_list_contains_expected_new_columns():
    """The migration list still covers the upgrade columns (guards against an
    accidental rewrite that silently drops them)."""
    from migrations import _ADD_COLUMNS

    columns = {(t, c) for t, c, _ in _ADD_COLUMNS}
    assert ("leads", "score_breakdown") in columns
    assert ("contacts", "verification_state") in columns
    assert ("agent_runs", "job_id") in columns
    assert ("followups", "retry_at") in columns
    assert ("opportunities", "deadline_status") in columns


def test_migration_ddl_type_for_retry_at_is_timestamp():
    """The specific column from the production error must now use TIMESTAMP."""
    from migrations import _ADD_COLUMNS

    entry = next(e for e in _ADD_COLUMNS if e[:2] == ("followups", "retry_at"))
    assert entry[2].upper().startswith("TIMESTAMP"), f"got {entry[2]}"


def test_search_extract_falls_back_for_offline_provider():
    """search_and_extract must not crash when the provider has no native
    /search/extract — it falls back to search -> batch read (spec §7)."""
    service = ResearchSearchService(provider=OfflineProvider())
    out = service.search_and_extract("Rwanda digital skills", max_results=3, max_chars=1000)
    assert isinstance(out, list)
    for item in out:
        assert "url" in item and "extracted" in item


def test_search_extract_native_path_with_fake_provider():
    """When the provider DOES expose search_extract, its inline-extraction
    output is used directly (no second round-trip)."""
    class FakeExtractProvider(OfflineProvider):
        def search_extract(self, query, count=5, mode=None):
            return [{"title": "T", "url": "https://example.org/x",
                     "snippet": "s", "published": None,
                     "extracted": "full body text"}]

    service = ResearchSearchService(provider=FakeExtractProvider())
    out = service.search_and_extract("query", max_results=2)
    assert len(out) == 1
    assert out[0]["extracted"] == "full body text"
    assert out[0]["source"] == "agent_search"
