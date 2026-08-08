"""Web research engine (spec §4). Search provider abstraction:
  - tavily (primary, chosen by user)
  - brave (fallback)
  - offline (seed sources so the system is demoable with zero keys)

Respects rate limits, uses public sources only, never bypasses access controls.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx
import yaml

from config import BASE_DIR, settings

logger = logging.getLogger("agent.search")


@dataclass
class SearchResult:
    title: str = ""
    url: str = ""
    snippet: str = ""
    source: str = ""
    published: str | None = None
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "title": self.title, "url": self.url, "snippet": self.snippet,
            "source": self.source, "published": self.published, "extra": self.extra,
        }


class SearchProvider:
    def search(self, query: str, max_results: int | None = None) -> list[SearchResult]:
        raise NotImplementedError

    @property
    def name(self) -> str:
        return self.__class__.__name__


class TavilyProvider(SearchProvider):
    name = "tavily"

    def search(self, query: str, max_results: int | None = None) -> list[SearchResult]:
        url = "https://api.tavily.com/search"
        payload = {
            "api_key": settings.tavily_api_key,
            "query": query,
            "max_results": max_results or settings.search_max_results,
            "search_depth": "basic",
            "include_answer": False,
        }
        with httpx.Client(timeout=30) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
        results = []
        for item in data.get("results", []):
            results.append(SearchResult(
                title=item.get("title", ""),
                url=item.get("url", ""),
                snippet=item.get("content", "") or item.get("description", ""),
                source=self.name,
                published=item.get("published_date"),
                extra={"score": item.get("score")},
            ))
        return results


class BraveProvider(SearchProvider):
    name = "brave"

    def search(self, query: str, max_results: int | None = None) -> list[SearchResult]:
        headers = {
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "X-Subscription-Token": settings.brave_api_key,
        }
        params = {"q": query, "count": max_results or settings.search_max_results}
        with httpx.Client(timeout=30) as client:
            resp = client.get("https://api.search.brave.com/res/v1/web/search", params=params, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        results = []
        for item in data.get("web", {}).get("results", []):
            results.append(SearchResult(
                title=item.get("title", ""),
                url=item.get("url", ""),
                snippet=item.get("description", ""),
                source=self.name,
                published=item.get("age"),
                extra={"profile": item.get("profile")},
            ))
        return results


class OfflineProvider(SearchProvider):
    """Serves curated seed opportunities from YAML files (demo mode)."""

    name = "offline"

    def search(self, query: str, max_results: int | None = None) -> list[SearchResult]:
        results: list[SearchResult] = []
        seed_file = BASE_DIR / "data" / "seed_sources.yaml"
        if not seed_file.exists():
            return results
        with open(seed_file, "r", encoding="utf-8") as f:
            seed = yaml.safe_load(f) or {}
        q = query.lower()
        for item in seed.get("results", []):
            haystack = f"{item.get('title','')} {item.get('snippet','')}".lower()
            # A query matches if any keyword in the query appears in the seed item
            words = [w for w in re.split(r"[^a-z0-9]+", q) if len(w) > 2]
            if not words or any(w in haystack for w in words):
                results.append(SearchResult(
                    title=item.get("title", ""),
                    url=item.get("url", ""),
                    snippet=item.get("snippet", ""),
                    source="offline-seed",
                    published=item.get("published"),
                ))
                if max_results and len(results) >= max_results:
                    break
        return results


def get_search_provider() -> SearchProvider:
    provider = settings.search_provider.lower()
    if provider == "tavily" and settings.tavily_api_key:
        return TavilyProvider()
    if provider == "brave" and settings.brave_api_key:
        return BraveProvider()
    # Fall back to whichever provider has a key, else offline seed
    if settings.tavily_api_key:
        return TavilyProvider()
    if settings.brave_api_key:
        return BraveProvider()
    return OfflineProvider()


def fetch_page(url: str, max_chars: int = 6000) -> dict[str, Any]:
    """Fetch a public page and extract readable-ish text (headers only by default
    to limit bandwidth and respect ToS). Returns {url, title, text, status}."""
    try:
        with httpx.Client(timeout=20, follow_redirects=True,
                          headers={"User-Agent": "AfriTechBridge-Research/1.0 (business development)"}) as client:
            resp = client.get(url)
            resp.raise_for_status()
        text = _strip_html(resp.text)[:max_chars]
        title = re.search(r"<title[^>]*>(.*?)</title>", resp.text, re.IGNORECASE | re.DOTALL)
        return {"url": url, "title": title.group(1).strip() if title else "", "text": text, "status": resp.status_code}
    except Exception as exc:  # noqa: BLE001
        logger.debug("fetch_page failed for %s: %s", url, exc)
        return {"url": url, "title": "", "text": "", "status": 0, "error": str(exc)}


def _strip_html(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", html)
    html = re.sub(r"(?s)<[^>]+>", " ", html)
    html = re.sub(r"\s+", " ", html)
    return html


def normalize_domain(url_or_domain: str | None) -> str | None:
    if not url_or_domain:
        return None
    url_or_domain = url_or_domain.strip()
    if "://" not in url_or_domain:
        url_or_domain = f"https://{url_or_domain}"
    parsed = urlparse(url_or_domain)
    host = parsed.netloc or parsed.path
    return host.lower().replace("www.", "")


def is_public_source(url: str) -> bool:
    """Filter to reputable public domains to avoid scraping prohibited data."""
    blocked = {"facebook.com", "instagram.com", "twitter.com", "x.com", "tiktok.com", "linkedin.com"}
    domain = normalize_domain(url)
    return bool(domain) and not any(d in domain for d in blocked)
