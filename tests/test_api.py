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
