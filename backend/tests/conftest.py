"""Shared test fixtures: in-memory SQLite + offline providers."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Force offline/dry-run modes for all tests regardless of local .env.
# NOTE: use a FILE-based SQLite (not :memory:) so the TestClient worker
# thread shares the same database as the fixtures.
TEST_DB = Path(os.environ.get("TEST_DB_PATH", "/tmp/agent_test.db"))
TEST_DB.unlink(missing_ok=True)
os.environ["SEARCH_PROVIDER"] = "offline"
os.environ["AI_PROVIDER"] = "offline"
os.environ["EMAIL_MODE"] = "log"
os.environ["OUTREACH_DRY_RUN"] = "true"
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB}"
os.environ["AGENT_SCHEDULER"] = "0"
os.environ["ADMIN_TOKEN"] = "test-token"  # legacy fallback
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD"] = "test-password"
os.environ["INBOUND_WEBHOOK_TOKEN"] = "test-webhook"

# Make tests deterministic and independent of any local .env: pydantic-settings
# gives the .env file priority over shell env vars, so disable the file source.
os.environ["PYDANTIC_SETTINGS_SOURCE"] = "env-only"

from config import get_settings  # noqa: E402

# Reload settings with env-only sources so the test values above win.
get_settings.cache_clear()
import config  # noqa: E402

# Force pydantic-settings to ignore the .env file for this process.
try:
    _old_env_file = config.Settings.model_config.get("env_file")
    config.Settings.model_config["env_file"] = None
    _old_env_file_encoding = config.Settings.model_config.get("env_file_encoding")
    config.Settings.model_config["env_file_encoding"] = None
except Exception:  # noqa: BLE001
    pass

config.settings = config.get_settings()

from database import Base, engine, get_session, init_db  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _db():
    init_db()
    yield
    engine.dispose()


@pytest.fixture()
def session():
    s = get_session()
    yield s
    s.close()


@pytest.fixture(autouse=True)
def _clean_tables():
    """Clean all tables between tests (SQLite in-memory shares one connection)."""
    yield
    from database import engine as eng
    with eng.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())


@pytest.fixture(autouse=True)
def _reset_login_throttle():
    """Clear the in-memory login-failure ledger between tests so failed-login
    tests on 127.0.0.1 can never throttle a later successful-login test."""
    yield
    from api import _reset_login_throttle
    _reset_login_throttle()
