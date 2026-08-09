"""Tests for the self-hosted AgentSearch provider (spec §4/§38).

Covers: /search result mapping, transparent fallback to Tavily/Brave/offline
when the local instance is down, the down-backoff marker, and fetch_page()
routing through agent-search /read.
"""
from __future__ import annotations

import time
from datetime import timedelta

import httpx
import pytest

import services.search as search_mod
from config import settings
from services.search import (
    AgentSearchProvider,
    OfflineProvider,
    SearchResult,
    TavilyProvider,
    fetch_page,
    filter_recent_results,
    freshness_query,
    get_search_provider,
    search_freshness_window,
)


@pytest.fixture(autouse=True)
def _reset_search_state():
    """Restore the module-level down-marker and provider settings after every
    test. Must mutate search_mod._agent_search_down_until (the module global
    the provider reads), not a local import."""
    search_mod._agent_search_down_until = 0.0
    yield
    search_mod._agent_search_down_until = 0.0
    settings.search_provider = "offline"
    settings.agent_search_url = "http://localhost:3939"
    settings.agent_search_token = ""


class FakeClient:
    """Replacements for httpx.Client that serve canned responses.

    `handlers` is a list of callables; each get()/post() pops the next
    handler. A handler returns an httpx.Response or raises an exception.
    """

    def __init__(self, *args, handlers=None, **kwargs):
        self.handlers = list(handlers or [])
        self.requests = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def _next(self, url):
        self.requests.append(url)
        if self.handlers:
            return self.handlers.pop(0)
        return None

    def get(self, url, **kwargs):
        handler = self._next(url)
        return handler(url, **kwargs) if handler else httpx.Response(200, json={},
                                                                     request=httpx.Request("GET", url))

    def post(self, url, **kwargs):
        handler = self._next(url)
        return handler(url, **kwargs) if handler else httpx.Response(200, json={},
                                                                     request=httpx.Request("POST", url))


def _ok(payload):
    def handler(url, **kwargs):
        return httpx.Response(200, json=payload, request=httpx.Request("GET", url))
    return handler


def _boom(url, **kwargs):
    raise httpx.ConnectError("connection refused", request=httpx.Request("GET", url))


def _html_page(url, **kwargs):
    return httpx.Response(
        200, text="<html><title>Direct</title><body><p>Direct fetch text</p></body></html>",
        request=httpx.Request("GET", url),
    )


def _search_payload() -> dict:
    return {
        "results": [
            {"title": "Rwanda TVET Board", "url": "https://tvetboard.rw",
             "snippet": "Digital skills training programs", "score": 0.93,
             "engines": ["bing", "duckduckgo"]},
            {"title": "Kigali Innovation City", "url": "https://kigaliinnovationcity.rw",
             "snippet": "Tech talent and startups", "score": 0.71, "engines": ["brave"]},
        ],
        "meta": {"total": 2, "engines_used": ["bing", "brave"]},
    }


def test_get_search_provider_returns_agent_search_when_configured(monkeypatch):
    monkeypatch.setattr(settings, "search_provider", "agent_search")
    monkeypatch.setattr(settings, "agent_search_url", "http://localhost:3939")
    provider = get_search_provider()
    assert isinstance(provider, AgentSearchProvider)
    assert provider.base_url == "http://localhost:3939"


def test_freshness_query_uses_rolling_three_month_window(monkeypatch):
    monkeypatch.setattr(settings, "search_recency_months", 3)
    now, cutoff = search_freshness_window()
    query = freshness_query("digital skills Rwanda")
    assert f"after:{cutoff.date().isoformat()}" in query
    assert f"before:{(now + timedelta(days=1)).date().isoformat()}" in query


def test_filter_recent_results_removes_explicitly_stale_items(monkeypatch):
    monkeypatch.setattr(settings, "search_recency_months", 3)
    _, cutoff = search_freshness_window()
    old = SearchResult(title="old", url="https://old.example", published=(cutoff - timedelta(days=1)).isoformat())
    recent = SearchResult(title="recent", url="https://recent.example", published=cutoff.isoformat())
    undated = SearchResult(title="evergreen", url="https://evergreen.example")

    results = filter_recent_results([old, undated, recent])

    assert [result.title for result in results] == ["recent", "evergreen"]
    assert results[0].extra["freshness"] == "recent"
    assert results[1].extra["freshness"] == "unknown"


def test_agent_search_search_maps_results(monkeypatch):
    monkeypatch.setattr(settings, "search_provider", "agent_search")
    fake = FakeClient(handlers=[_ok(_search_payload())])
    monkeypatch.setattr(httpx, "Client", lambda *a, **k: fake)
    provider = AgentSearchProvider()
    results = provider.search("rwanda digital skills")
    assert len(results) == 2
    r = results[0]
    assert isinstance(r, SearchResult)
    assert r.title == "Rwanda TVET Board"
    assert r.url == "https://tvetboard.rw"
    assert r.source == "agent_search"
    assert r.extra["score"] == 0.93
    assert r.extra["engines"] == ["bing", "duckduckgo"]
    assert "/search" in fake.requests[0]


def test_agent_search_sends_bearer_token_when_configured(monkeypatch):
    monkeypatch.setattr(settings, "search_provider", "agent_search")
    monkeypatch.setattr(settings, "agent_search_token", "s3cret")
    provider = AgentSearchProvider()
    assert provider._headers()["Authorization"] == "Bearer s3cret"


def test_agent_search_falls_back_to_tavily_when_down(monkeypatch):
    monkeypatch.setattr(settings, "search_provider", "agent_search")
    monkeypatch.setattr(settings, "tavily_api_key", "tavily-key")
    # agent-search GET raises a connection error -> provider must fall back
    # to Tavily, which uses POST (also mocked on the same shared client).
    tavily_payload = {"results": [
        {"title": "T", "url": "https://t.example", "content": "snippet"}]}
    fake = FakeClient(handlers=[_boom, _ok(tavily_payload)])
    monkeypatch.setattr(httpx, "Client", lambda *a, **k: fake)
    provider = AgentSearchProvider()
    results = provider.search("query")
    assert results and results[0].source == "tavily"
    # Down-marker set so subsequent calls skip agent-search for the backoff window
    assert time.time() < search_mod._agent_search_down_until


def test_agent_search_fallback_chain_reaches_brave(monkeypatch):
    monkeypatch.setattr(settings, "search_provider", "agent_search")
    monkeypatch.setattr(settings, "tavily_api_key", "tavily-key")
    monkeypatch.setattr(settings, "brave_api_key", "brave-key")
    brave_payload = {"web": {"results": [
        {"title": "B", "url": "https://b.example", "description": "snippet"}
    ]}}
    fake = FakeClient(handlers=[_boom, _boom, _ok(brave_payload)])
    monkeypatch.setattr(httpx, "Client", lambda *a, **k: fake)

    results = AgentSearchProvider().search("query")

    assert results and results[0].source == "brave"


def test_agent_search_skips_down_instance_within_backoff(monkeypatch):
    search_mod._agent_search_down_until = time.time() + 60
    monkeypatch.setattr(settings, "search_provider", "agent_search")
    # If agent-search were called it would raise; but backoff means the
    # fallback (offline provider, no keys) runs immediately.
    provider = AgentSearchProvider()
    results = provider.search("anything")
    assert results == []  # offline provider with no seed file returns nothing


def test_fetch_page_uses_agent_search_read_when_available(monkeypatch):
    monkeypatch.setattr(settings, "search_provider", "agent_search")
    read_payload = {
        "url": "https://example.org/page",
        "content": "Full extracted article text from agent-search /read.",
        "strategy": "readability",
        "chars": 48,
        "success": True,
    }
    fake = FakeClient(handlers=[_ok(read_payload)])
    monkeypatch.setattr(httpx, "Client", lambda *a, **k: fake)
    result = fetch_page("https://example.org/page")
    assert result["strategy"] == "readability"
    assert "Full extracted article text" in result["text"]


def test_fetch_page_falls_back_to_direct_fetch_when_read_fails(monkeypatch):
    monkeypatch.setattr(settings, "search_provider", "agent_search")
    # /read returns success=False -> provider.read returns None -> direct fetch
    fake = FakeClient(handlers=[_ok({"success": False}), _html_page])
    monkeypatch.setattr(httpx, "Client", lambda *a, **k: fake)
    result = fetch_page("https://example.org/page")
    assert result["status"] == 200
    assert "Direct fetch text" in result["text"]


def test_default_provider_selection_with_agent_search_configured(monkeypatch):
    monkeypatch.setattr(settings, "search_provider", "agent_search")
    monkeypatch.setattr(settings, "agent_search_url", "")
    # Empty URL -> fall back to keyed/offline provider, not a crash
    provider = get_search_provider()
    assert isinstance(provider, (OfflineProvider, TavilyProvider))


def test_offline_selection_ignores_configured_paid_keys(monkeypatch):
    """Spec §2: an explicit offline selection must NEVER resolve to a paid
    provider, even when Tavily/Brave keys are present in .env."""
    monkeypatch.setattr(settings, "search_provider", "offline")
    monkeypatch.setattr(settings, "tavily_api_key", "tavily-key")
    monkeypatch.setattr(settings, "brave_api_key", "brave-key")
    provider = get_search_provider()
    assert isinstance(provider, OfflineProvider)


def test_tavily_selection_requires_explicit_provider_and_key(monkeypatch):
    """Spec §2: paid providers are only used when BOTH the provider and its
    key are explicitly configured; otherwise degrade to offline, never
    silently mix providers."""
    monkeypatch.setattr(settings, "search_provider", "tavily")
    monkeypatch.setattr(settings, "tavily_api_key", "tavily-key")
    assert isinstance(get_search_provider(), TavilyProvider)
    # key present but provider not selected -> offline
    monkeypatch.setattr(settings, "search_provider", "offline")
    assert isinstance(get_search_provider(), OfflineProvider)
    # provider selected but key missing -> offline, not a crash
    monkeypatch.setattr(settings, "search_provider", "tavily")
    monkeypatch.setattr(settings, "tavily_api_key", "")
    assert isinstance(get_search_provider(), OfflineProvider)


def test_agent_search_used_by_default_without_keys(monkeypatch):
    """Spec §2: agent_search is the primary provider and needs no API key."""
    monkeypatch.setattr(settings, "search_provider", "agent_search")
    monkeypatch.setattr(settings, "agent_search_url", "http://localhost:3939")
    monkeypatch.setattr(settings, "tavily_api_key", "")
    monkeypatch.setattr(settings, "brave_api_key", "")
    provider = get_search_provider()
    assert isinstance(provider, AgentSearchProvider)


def test_discovery_search_budget_caps_grid(monkeypatch):
    """Spec §5/§92: discovery never fires the full area x query x geo grid in
    one autonomous cycle — the budget caps total searches."""
    from services.research import OpportunityDiscoveryAgent

    calls = {"n": 0}

    def fake_search(query, max_results=None):
        calls["n"] += 1
        return [SearchResult(title="R", url="https://seed.example", snippet="training program")]

    agent = OpportunityDiscoveryAgent(provider=OfflineProvider())
    monkeypatch.setattr(agent.provider, "search", fake_search)
    hits = agent.run(max_searches=3)
    assert calls["n"] <= 3  # budget caps the number of provider searches
    assert len(hits) <= 3
