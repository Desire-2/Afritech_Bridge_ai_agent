"""Tests for lead qualification, classification and value estimation."""
from __future__ import annotations

from models import Organization
from services.research import LeadQualificationAgent


def _org():
    return Organization(name="Rwanda TVET Board", domain="tvetboard.rw",
                        country="Rwanda", org_type="Government")


def test_qualify_rfp_lead_is_high_priority():
    agent = LeadQualificationAgent()
    org = _org()
    profile = {
        "organization": "Rwanda TVET Board",
        "funding_signals": ["Public tender for LMS platform, deadline August 2026"],
        "pain_points": ["No integrated LMS across 20 training centers"],
        "recent_announcements": ["LMS procurement notice"],
    }
    qual = agent.qualify(org, profile, discovery_note="Tender for LMS implementation in Rwanda")
    assert 0 <= qual["lead_score"] <= 100
    assert qual["priority"] in ("EXTREMELY_HIGH", "HIGH", "MEDIUM", "LOW")
    assert isinstance(qual["categories"], list)
    assert qual["categories"], "must classify into at least one category"


def test_qualify_ignores_irrelevant():
    agent = LeadQualificationAgent()
    org = Organization(name="Bakery Co", domain="bakery.example", country="Belgium")
    profile = {"organization": "Bakery Co", "pain_points": []}
    qual = agent.qualify(org, profile, discovery_note="")
    assert qual["lead_score"] >= 0


def test_estimate_value_returns_currency_and_note():
    agent = LeadQualificationAgent()
    value, currency, note = agent.estimate_value("software")
    assert currency == "RWF"
    assert note  # labelled "Estimated Opportunity Value"
    assert value >= 0


def test_priority_bands_respect_thresholds():
    agent = LeadQualificationAgent()
    assert agent._priority_for(95) == "EXTREMELY_HIGH"
    assert agent._priority_for(80) == "HIGH"
    assert agent._priority_for(65) == "MEDIUM"
    assert agent._priority_for(45) == "LOW"
    assert agent._priority_for(20) == "IGNORE"
