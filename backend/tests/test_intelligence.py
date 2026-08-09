"""Tests for the new intelligence layer (spec §7-§24)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from models import Contact, Organization


# ---------------------------------------------------------------------------
# Countries (spec §14/§15)
# ---------------------------------------------------------------------------
def test_country_detection_word_boundary():
    from services.countries import detect_country
    # "Tanzania" must not match inside "Tanzanian"; explicit mention wins
    assert detect_country(text="A Tanzanian NGO launched a program") is None or \
        detect_country(text="A Tanzanian NGO launched a program") != "Tanzania"
    assert detect_country(text="Program in Tanzania for youth employment") == "Tanzania"


def test_country_detection_tld_and_iso():
    from services.countries import country_name, detect_country, iso2
    assert detect_country(url="https://www.gov.rw/ministry") == "Rwanda"
    assert country_name("RW") == "Rwanda"
    assert iso2("Kenya") == "KE"


def test_research_languages_per_country():
    from services.countries import research_languages
    assert research_languages("Rwanda") == ["en", "fr", "rw"]
    assert research_languages("Tanzania") == ["en", "sw"]  # English first, Swahili second
    assert research_languages("DRC") == ["en", "fr", "sw"]
    assert research_languages(None) == ["en"]


# ---------------------------------------------------------------------------
# Evidence (spec §7/§8/§9/§10)
# ---------------------------------------------------------------------------
def test_source_quality_scores():
    from services.evidence import source_quality
    assert source_quality("https://www.gov.rw") >= 0.9
    assert source_quality("https://news.bbc.co.uk") >= 0.8
    assert source_quality("https://unknown-site.example.com") <= 0.5


def test_count_independent_sources_detects_syndication():
    from services.evidence import Evidence, count_independent_sources
    same_claim = "Organization announced a new digital literacy program"
    evidence = [
        Evidence(claim=same_claim, url="https://a.example/news/1", confidence=0.8),
        Evidence(claim=same_claim, url="https://b.example/syndicated/1", confidence=0.7),
        Evidence(claim="Organization received donor funding for the program",
                 url="https://c.example/funding", confidence=0.9),
    ]
    count, detail = count_independent_sources(evidence)
    # a and b are syndicated copies -> only a counts; c is independent
    assert count == 2
    assert len(detail["syndicated"]) >= 1


def test_claim_type_heuristic():
    from services.evidence import claim_type_score
    assert claim_type_score("Organization announced a new program") == "FACT"
    assert claim_type_score("They may need a website soon") == "HYPOTHESIS"
    assert claim_type_score("Hiring suggests expansion") == "INFERENCE"


def test_research_confidence_report():
    from services.evidence import Evidence, research_confidence
    evidence = [
        Evidence(claim="Announced digital skills program", url="https://www.gov.rw/news",
                 published=datetime.now(timezone.utc).isoformat(), confidence=0.9),
        Evidence(claim="Launched youth employment initiative", url="https://ngo.org",
                 published=datetime.now(timezone.utc).isoformat(), confidence=0.8),
    ]
    conf = research_confidence(evidence, entity_match=0.9)
    assert conf["evidence_count"] == 2
    assert conf["independent_source_count"] >= 1
    assert 0 <= conf["overall_confidence"] <= 1
    assert conf["source_quality"] >= 0.3


# ---------------------------------------------------------------------------
# Entity resolution (spec §11)
# ---------------------------------------------------------------------------
def test_normalize_org_name_collapses_variants():
    from services.entity_resolution import normalize_org_name
    assert normalize_org_name("ABC Ltd") == normalize_org_name("ABC Limited")
    assert normalize_org_name("ABC (Rwanda)") == normalize_org_name("ABC")


def test_entity_resolution_matches_by_domain(session):
    from services.entity_resolution import resolve_organization
    org = Organization(name="ABC Ltd", domain="abc.rw", country="Rwanda")
    session.add(org)
    session.commit()
    res = resolve_organization(name="ABC Rwanda", domain="abc.rw", session=session)
    assert res.matched and res.match_type == "domain"


def test_entity_resolution_matches_by_normalized_name(session):
    from services.entity_resolution import resolve_organization
    session.add(Organization(name="ABC Limited", domain="abc-old.rw", country="Rwanda"))
    session.commit()
    res = resolve_organization(name="ABC Ltd", domain="abc-new.rw", country="Rwanda",
                               session=session)
    assert res.matched and res.match_type in ("normalized_name", "semantic")


def test_entity_resolution_does_not_merge_unknown(session):
    from services.entity_resolution import resolve_organization
    session.add(Organization(name="XYZ Foundation", domain="xyz.org"))
    session.commit()
    res = resolve_organization(name="Completely Different Org", domain="other.org",
                               session=session)
    assert not res.matched


# ---------------------------------------------------------------------------
# Contact verification (spec §13)
# ---------------------------------------------------------------------------
def test_verification_states():
    from services.contact_verification import is_outreach_ready, verification_state
    state, conf, detail = verification_state("procurement@tvetboard.rw", "tvetboard.rw")
    assert state == "DOMAIN_VALID"
    assert is_outreach_ready(state)
    state2, _, _ = verification_state("not-an-email")
    assert state2 == "INVALID"
    assert not is_outreach_ready(state2)
    state3, _, _ = verification_state("someone@gmail.com", "org.rw")
    assert state3 == "DISCOVERED"  # free mail domain never proves org link


def test_pick_best_contact_prefers_relevant_role():
    from services.contact_verification import pick_best_contact
    contacts = [
        {"id": 1, "full_name": "A", "email": "a@org.rw", "role": "Receptionist",
         "verification_state": "DOMAIN_VALID", "is_opted_out": False},
        {"id": 2, "full_name": "B", "email": "b@org.rw", "role": "HR Manager",
         "verification_state": "DOMAIN_VALID", "is_opted_out": False},
        {"id": 3, "full_name": "C", "email": "c@org.rw", "role": "CTO",
         "verification_state": "FORMAT_VALID", "is_opted_out": False},
    ]
    # For training, HR Manager outranks CTO; role relevance drives the pick
    best = pick_best_contact(contacts, "training")
    assert best and best["id"] == 2


def test_pick_best_contact_skips_opted_out():
    from services.contact_verification import pick_best_contact
    contacts = [
        {"id": 1, "email": "a@org.rw", "role": "CEO", "verification_state": "VERIFIED",
         "is_opted_out": True},
        {"id": 2, "email": "b@org.rw", "role": "CTO", "verification_state": "DOMAIN_VALID",
         "is_opted_out": False},
    ]
    best = pick_best_contact(contacts, "software")
    assert best and best["id"] == 2


# ---------------------------------------------------------------------------
# Lead scoring 2.0 (spec §21/§22)
# ---------------------------------------------------------------------------
def test_score_lead_transparent_breakdown():
    from services.lead_scoring import score_lead
    evidence = [{"claim": "Organization announced a digital skills training program",
                 "url": "https://www.gov.rw/news", "published": datetime.now(timezone.utc).isoformat()}]
    signals = [{"signal_type": "TRAINING_SIGNAL", "confidence": 0.9, "strength": 0.8}]
    result = score_lead(service_offer="training", evidence=evidence, signals=signals,
                        country="Rwanda", org_type="Government", size_band="51-200",
                        contacts=[{"email": "x@org.rw", "verification_state": "DOMAIN_VALID"}])
    assert 0 <= result["lead_score"] <= 100
    assert "relevance_to_afritech" in result["breakdown"]
    # Rwanda tier1 + strong training signal + government -> high score
    assert result["lead_score"] >= 60
    # every dimension carries weight + score so the dashboard can explain it
    for dim, dim_data in result["breakdown"].items():
        assert "score" in dim_data and "weight" in dim_data


def test_recommend_service_matches_signals():
    from services.lead_scoring import recommend_service
    services = recommend_service([{"signal_type": "HIRING_SIGNAL"},
                                  {"signal_type": "WORKFORCE_DEVELOPMENT"}])
    assert services[0]["service"] == "job_placement"
    assert services[0]["primary"]


# ---------------------------------------------------------------------------
# Research plan (spec §6/§23/§24)
# ---------------------------------------------------------------------------
def test_build_plan_multilingual_queries():
    from services.research_plan import build_plan
    plan = build_plan("training_partner", "Rwanda Youth Skills", country="Rwanda", depth=3)
    assert plan.minimum_sources >= 3
    assert plan.use_deep_search is False  # depth 3 < 4
    languages = {q["language"] for q in plan.queries}
    assert "en" in languages


def test_decide_depth_only_high_potential():
    from services.research_plan import decide_depth
    assert decide_depth(lead_score=92, priority="EXTREMELY_HIGH") == 5
    assert decide_depth(lead_score=40, priority="LOW") == 2
    assert decide_depth(has_funding_signal=True) == 3


def test_should_continue_research():
    from services.research_plan import ResearchPlan, should_continue_research
    plan = ResearchPlan(objective="training_partner", entity="Org", minimum_sources=3,
                        confidence_threshold=0.5)
    weak_evidence = [{"claim": "Unknown org page", "url": "https://u.example/page",
                      "confidence": 0.3}]
    stop, reason = should_continue_research(weak_evidence, plan)
    assert stop is True  # not enough independent evidence -> keep researching
