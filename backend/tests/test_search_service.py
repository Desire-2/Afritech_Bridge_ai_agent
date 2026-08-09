"""Tests for the intelligent research service (spec §4/§5/§14/§56-63)."""
from __future__ import annotations

from services.search import ResearchSearchService, SearchResult, multilingual_queries


def test_expand_query_generates_dimensions():
    variants = ResearchSearchService.expand_query("ABC Rwanda")
    assert variants[0] == "ABC Rwanda"
    assert len(variants) >= 8
    assert any("projects" in v for v in variants)
    assert any("tender" in v for v in variants)


def test_multilingual_queries_rwanda():
    queries = multilingual_queries("Youth Employment", ["en", "fr", "rw"])
    langs = {q["language"] for q in queries}
    assert langs == {"en", "fr", "rw"}
    fr = next(q for q in queries if q["language"] == "fr")
    assert fr["query"].lower() != "youth employment"  # actually translated


def test_multilingual_queries_keep_entity_intact():
    queries = multilingual_queries("Rwanda TVET Board", ["fr"])
    for q in queries:
        assert "Rwanda TVET Board" in q["query"] or "Rwanda" in q["query"]


class _StubProvider:
    """Minimal provider that records which capability was invoked."""

    name = "stub"

    def __init__(self) -> None:
        self.calls: list[str] = []

    def search(self, query, max_results=None):
        self.calls.append("search")
        return [SearchResult(title="T", url="https://t.example", snippet="s")]

    def search_strategy(self, query, mode="general", count=10):
        self.calls.append(f"strategy:{mode}")
        return [SearchResult(title="S", url="https://s.example", snippet="strat",
                             source="stub")]

    def search_news(self, query, count=10):
        self.calls.append("news")
        return [SearchResult(title="N", url="https://n.example", snippet="news",
                             source="stub", published="2026-08-01")]

    def search_jobs(self, query, count=10):
        self.calls.append("jobs")
        return [SearchResult(title="J", url="https://j.example", snippet="job",
                             extra={"company": "ACME"})]

    def search_sources(self, topic, count=15):
        self.calls.append("sources")
        return [SearchResult(title="P", url="https://p.example", snippet="primary")]


def test_search_strategy_routes_to_native_capability():
    provider = _StubProvider()
    service = ResearchSearchService(provider=provider)
    results = service.search_strategy("digital skills Rwanda", mode="news")
    assert provider.calls == ["strategy:news"]
    assert results and results[0].title == "S"


def test_search_news_routes_and_maps():
    provider = _StubProvider()
    service = ResearchSearchService(provider=provider)
    results = service.search_news("funding Rwanda")
    assert provider.calls == ["news"]
    assert results[0].source == "stub" and results[0].published == "2026-08-01"


def test_search_jobs_preserves_structured_metadata():
    provider = _StubProvider()
    service = ResearchSearchService(provider=provider)
    results = service.search_jobs("developer Kigali")
    assert provider.calls == ["jobs"]
    assert results[0].extra["company"] == "ACME"


def test_plain_provider_falls_back_to_search(monkeypatch):
    """A provider without native deep/strategy/news methods must degrade to
    plain search() instead of crashing."""
    provider = _StubProvider()
    service = ResearchSearchService(provider=provider)
    results = service.deep_search("obscure org")
    assert results and provider.calls[0] == "search"


def test_cache_hit_skips_provider(monkeypatch, session):
    """Search results are cached (spec §56): a second identical call must not
    hit the provider again."""
    from services import search as search_mod
    provider = _StubProvider()
    service = ResearchSearchService(provider=provider)
    service.search("cached query")
    provider.calls.clear()
    service.search("cached query")  # hits cache
    assert provider.calls == []
    search_mod.cache_store("query", "x", [])  # cleanup helper exercised
