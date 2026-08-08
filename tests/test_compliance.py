"""Tests for anti-spam, suppression, and anti-hallucination validation."""
from __future__ import annotations

from services.compliance import ComplianceService, MessageValidator
from services.email import _body_to_html


def test_suppression_email_and_domain():
    svc = ComplianceService()
    svc.suppress(email="lead@example.com", reason="unsubscribe", source="test")
    svc.suppress(domain="blocked.org", reason="bounce", source="test")
    assert svc.is_suppressed("lead@example.com", "example.com")
    assert svc.is_suppressed("anyone@blocked.org", "blocked.org")
    assert not svc.is_suppressed("fresh@example.com", "example.com")


def test_valid_email():
    svc = ComplianceService()
    assert svc.valid_email("person@company.rw")
    assert not svc.valid_email("not-an-email")
    assert not svc.valid_email("")


def test_validator_rejects_price_and_unapproved_links():
    v = MessageValidator()
    org = "Rwanda TVET Board"
    body = f"Hello, for {org} we propose building an LMS for RWF 5,000,000 at https://evil.example.com"
    violations = v.validate(body, org, None, "software")
    assert any("price" in x for x in violations)
    assert any("unapproved link" in x for x in violations)


def test_validator_requires_personalization():
    v = MessageValidator()
    violations = v.validate(
        "Hello, we are a tech company offering generic services to everyone.",
        "Some Specific Org Name", None, "software",
    )
    assert any("does not reference" in x for x in violations)


def test_validator_passes_approved_message():
    v = MessageValidator()
    body = (
        "Dear Manager,\n\nWe noticed Rwanda TVET Board recently published an LMS "
        "procurement notice. AfriTech Bridge builds LMS platforms and has delivered "
        "the AfriTech Bridge LMS (https://study.afritechbridge.online). Would a short "
        "call be helpful? Reply to stop future messages."
    )
    assert v.is_valid(body, "Rwanda TVET Board", "Manager", "software")


def test_email_html_conversion():
    html = _body_to_html("Line one\n\nLine two")
    assert "<p>" in html and "Line one" in html and "Line two" in html
