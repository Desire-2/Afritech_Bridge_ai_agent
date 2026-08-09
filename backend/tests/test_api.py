"""API tests: auth, dashboard, leads, webhook classification."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def _startup():
    # ensure tables + KB sync before each test module
    from database import init_db
    from knowledge_base import sync_knowledge_to_db
    init_db()
    sync_knowledge_to_db()


def test_health_public():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_dashboard_requires_auth():
    assert client.get("/api/dashboard/overview").status_code == 401
    assert client.get("/api/dashboard/overview", headers={"Authorization": "Bearer wrong"}).status_code == 403


def test_dashboard_overview_auth_ok():
    r = client.get("/api/dashboard/overview", headers={"Authorization": "Bearer test-token"})
    assert r.status_code == 200
    data = r.json()
    assert "totals" in data
    assert "pipeline" in data
    assert "today" in data


def test_login_with_username_password():
    # Valid credentials (configured in conftest.py) -> session token works on dashboard
    r = client.post("/api/auth/login", json={"username": "admin", "password": "test-password"})
    assert r.status_code == 200
    body = r.json()
    assert body["token"]
    assert body["username"] == "admin"
    assert body["expires_in_hours"] > 0
    r2 = client.get("/api/dashboard/overview", headers={"Authorization": f"Bearer {body['token']}"})
    assert r2.status_code == 200


def test_login_wrong_password_rejected():
    r = client.post("/api/auth/login", json={"username": "admin", "password": "nope"})
    assert r.status_code == 401


def test_login_unknown_user_rejected():
    r = client.post("/api/auth/login", json={"username": "ghost", "password": "test-password"})
    assert r.status_code == 401


def test_legacy_admin_token_still_works():
    # Backward compatibility: the configured ADMIN_TOKEN remains accepted.
    r = client.get("/api/dashboard/overview", headers={"Authorization": "Bearer test-token"})
    assert r.status_code == 200


def test_dashboard_ui_served():
    r = client.get("/dashboard", headers={"Authorization": "Bearer test-token"})
    assert r.status_code == 200
    assert "AfriTech Bridge AI Agent" in r.text


def test_leads_endpoint():
    from database import get_session
    from models import Lead, Organization
    s = get_session()
    org = Organization(name="Test Org", domain="test.org", country="Rwanda", is_demo=True)
    s.add(org)
    s.commit()
    s.add(Lead(organization_id=org.id, title="Test lead", stage="QUALIFIED", lead_score=80,
               priority="HIGH", category=["SOFTWARE_CLIENT"], service_offer="software"))
    s.commit()
    s.close()
    r = client.get("/api/leads", headers={"Authorization": "Bearer test-token"})
    assert r.status_code == 200
    assert any(l["lead_score"] == 80 for l in r.json())


def test_inbound_webhook_classifies_and_replies():
    from database import get_session
    from models import Lead, Organization
    s = get_session()
    org = Organization(name="Webhook Org", domain="webhook.org", country="Rwanda", is_demo=True)
    s.add(org)
    s.commit()
    s.add(Lead(organization_id=org.id, title="Webhook lead", stage="CONTACTED", lead_score=70,
               priority="HIGH"))
    s.commit()
    lead_id = s.query(Lead).first().id
    s.close()

    r = client.post("/webhooks/inbound-email",
                    headers={"Authorization": "Bearer test-webhook"},
                    json={"lead_id": lead_id, "from": "prospect@webhook.org",
                          "text": "Sounds interesting. Can we have a call to discuss further?"})
    assert r.status_code == 200
    body = r.json()
    assert body["classification"] in ("INTERESTED", "MEETING_REQUEST", "POSITIVE")
    assert body.get("reply")


def test_inbound_webhook_requires_token():
    r = client.post("/webhooks/inbound-email", json={"text": "hi"})
    assert r.status_code in (401, 403)


def test_retry_failed_reruns_only_failed_steps():
    from database import get_session
    from models import AgentRun
    from services.job_queue import job_status, run_worker_cycle
    s = get_session()
    s.add(AgentRun(agent_name="opportunity_discovery", trigger="schedule", status="FAILED", error="boom"))
    s.add(AgentRun(agent_name="research", trigger="schedule", status="DONE", items_processed=3))
    s.commit()
    failed_id = s.query(AgentRun).filter(AgentRun.status == "FAILED").first().id
    s.close()

    # Async contract (spec §38): enqueue returns a job_id immediately.
    r = client.post("/api/run/retry-failed", headers={"Authorization": "Bearer test-token"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "queued"
    assert body["job_id"]
    # Run the worker cycle to execute the queued job, then verify outcome.
    stats = run_worker_cycle()
    assert stats.get("claimed") == 1
    result = job_status(body["job_id"])["result"] or {}
    assert result["retried_steps"] == ["opportunity_discovery"]

    # A fresh run was recorded for the retried step; the old FAILED run is
    # marked RETRIED (audit trail kept, but not re-queued on a second click).
    s = get_session()
    runs = s.query(AgentRun).all()
    s.close()
    retried = [x for x in runs if x.trigger == "manual-retry"]
    assert len(retried) == 1 and retried[0].agent_name == "opportunity_discovery"
    assert retried[0].status == "DONE"
    assert any(x.id == failed_id and x.status == "RETRIED" for x in runs)


def test_retry_failed_with_no_failures():
    from services.job_queue import job_status, run_worker_cycle
    r = client.post("/api/run/retry-failed", headers={"Authorization": "Bearer test-token"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "queued" and body["job_id"]
    stats = run_worker_cycle()
    assert stats.get("claimed") == 1
    result = job_status(body["job_id"])["result"] or {}
    assert result["retried_steps"] == []
    assert "nothing to retry" in result.get("note", "")


def test_health_exposes_ai_model_info():
    r = client.get("/health")
    assert r.status_code == 200
    data = r.json()
    assert "ai_strong_model" in data and "ai_cheap_model" in data and "ai_max_tokens" in data


def test_retry_due_reruns_only_due_rate_limited_steps():
    from datetime import datetime, timedelta, timezone
    from database import get_session
    from models import AgentRun
    from services.job_queue import job_status, run_worker_cycle
    s = get_session()
    past = datetime.now(timezone.utc) - timedelta(minutes=10)
    future = datetime.now(timezone.utc) + timedelta(hours=1)
    s.add(AgentRun(agent_name="research", trigger="schedule", status="RETRY_SCHEDULED",
                   metrics={"retry_at": past.isoformat(), "rate_limited": True, "attempts": 1},
                   error="Rate limited"))
    s.add(AgentRun(agent_name="outreach", trigger="schedule", status="RETRY_SCHEDULED",
                   metrics={"retry_at": future.isoformat(), "rate_limited": True, "attempts": 1},
                   error="Rate limited"))
    s.commit()
    s.close()

    # Async contract (spec §38/§40): enqueue then run the worker cycle.
    r = client.post("/api/run/retry-due", headers={"Authorization": "Bearer test-token"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "queued" and body["job_id"]
    stats = run_worker_cycle()
    assert stats.get("claimed") == 1
    # Only the due (past retry_at) step was re-run.
    result = job_status(body["job_id"])["result"] or {}
    assert result["retried_steps"] == ["research"]

    s = get_session()
    runs = s.query(AgentRun).all()
    s.close()
    due_old = [x for x in runs if x.agent_name == "research" and x.trigger == "schedule"]
    assert due_old and due_old[0].status == "RETRIED"
    fresh = [x for x in runs if x.agent_name == "research" and x.trigger == "scheduler-retry"]
    assert len(fresh) == 1 and fresh[0].status == "DONE"
    # The not-yet-due step was left untouched.
    future_old = [x for x in runs if x.agent_name == "outreach"]
    assert future_old and future_old[0].status == "RETRY_SCHEDULED"


def test_retry_due_with_nothing_scheduled():
    from services.job_queue import job_status, run_worker_cycle
    r = client.post("/api/run/retry-due", headers={"Authorization": "Bearer test-token"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "queued" and body["job_id"]
    stats = run_worker_cycle()
    assert stats.get("claimed") == 1
    result = job_status(body["job_id"])["result"] or {}
    assert result["retried_steps"] == []
    assert "nothing to retry" in result.get("note", "")
