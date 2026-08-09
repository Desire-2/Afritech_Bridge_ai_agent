"""Web research engine (spec §4). Search provider abstraction:
  - agent_search (primary, self-hosted — free, zero API keys)
  - tavily (fallback)
  - brave (fallback)
  - offline (seed sources so the system is demoable with zero keys)

AgentSearch (https://github.com/brcrusoe72/agent-search) bundles SearXNG and
is a drop-in, no-key alternative to Tavily/Exa. If it is unreachable the
provider transparently falls back to Tavily/Brave/offline so the agent never
stops working (spec §38). Respects rate limits, uses public sources only,
never bypasses access controls.
"""
from __future__ import annotations

import logging
import calendar
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlparse

import httpx
import yaml

from config import BASE_DIR, settings

logger = logging.getLogger("agent.search")

# Agent-search self-hosted resilience (spec §38): remember a down instance so
# we don't hammer it on every call; retry after the backoff window.
# Read/written from the scheduler thread and API thread. Benign under CPython
# (atomic float store; worst case one redundant probe), same pattern as the
# AI-client throttle.
_agent_search_down_until: float = 0.0
_AGENT_SEARCH_BACKOFF_SECONDS = 120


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


# Content-type cache TTLs (spec §56/§57): jobs/tenders/news are very fresh,
# org profiles moderate, evergreen documentation longest.
CACHE_TTL_SECONDS = {
    "query": 6 * 3600,      # general query results
    "jobs": 6 * 3600,       # job posting 6-24h
    "tenders": 12 * 3600,   # tender 6-12h
    "news": 12 * 3600,      # news 12-24h
    "org": 7 * 86400,       # organization profile 7 days
    "read": 30 * 86400,     # page content 30 days
    "sources": 90 * 86400,  # source discovery / evergreen 30-90 days
}


def cache_lookup(kind: str, key: str) -> list[dict] | None:
    """Return cached payload if present and unexpired (spec §56)."""
    from datetime import datetime, timezone
    from sqlalchemy import select
    from database import get_session
    from models import SearchCache

    session = get_session()
    try:
        row = session.execute(
            select(SearchCache).where(
                SearchCache.kind == kind, SearchCache.cache_key == key
            )
        ).scalars().first()
        if not row:
            return None
        created = row.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)  # SQLite stores naive
        age = (datetime.now(timezone.utc) - created).total_seconds()
        if age > row.ttl_seconds:
            session.delete(row)
            session.commit()
            return None
        return row.payload
    finally:
        session.close()


def cache_store(kind: str, key: str, payload: list[dict],
                ttl_seconds: int | None = None) -> None:
    """Store/refresh a cache entry (best-effort; failures never block search)."""
    from sqlalchemy import select
    from database import get_session
    from models import SearchCache

    ttl = ttl_seconds or CACHE_TTL_SECONDS.get(kind, 86400)
    session = get_session()
    try:
        row = session.execute(
            select(SearchCache).where(
                SearchCache.kind == kind, SearchCache.cache_key == key
            )
        ).scalars().first()
        if row:
            row.payload = payload
            row.ttl_seconds = ttl
            from models import utcnow
            row.created_at = utcnow()
        else:
            session.add(SearchCache(kind=kind, cache_key=key, payload=payload,
                                    ttl_seconds=ttl))
        session.commit()
    except Exception:  # noqa: BLE001
        session.rollback()
        logger.debug("Cache store failed for %s:%s", kind, key)
    finally:
        session.close()


def search_freshness_window() -> tuple[datetime, datetime]:
    """Return the current UTC time and the rolling freshness cutoff."""
    now = datetime.now(timezone.utc)
    months = max(1, int(settings.search_recency_months))
    month_index = now.year * 12 + now.month - 1 - months
    cutoff_year, cutoff_month_zero = divmod(month_index, 12)
    cutoff_month = cutoff_month_zero + 1
    cutoff_day = min(now.day, calendar.monthrange(cutoff_year, cutoff_month)[1])
    cutoff = now.replace(
        year=cutoff_year,
        month=cutoff_month,
        day=cutoff_day,
        microsecond=0,
    )
    return now, cutoff


def freshness_query(query: str) -> str:
    """Add broadly-supported date operators to an outbound web query."""
    has_after = re.search(r"\bafter:\d{4}-\d{2}-\d{2}\b", query, re.IGNORECASE)
    has_before = re.search(r"\bbefore:\d{4}-\d{2}-\d{2}\b", query, re.IGNORECASE)
    if has_after and has_before:
        return query
    now, cutoff = search_freshness_window()
    # `before` is exclusive on common web engines, so include tomorrow to keep
    # results published today eligible.
    bounds = []
    if not has_after:
        bounds.append(f"after:{cutoff.date().isoformat()}")
    if not has_before:
        tomorrow = (now + timedelta(days=1)).date().isoformat()
        bounds.append(f"before:{tomorrow}")
    return f"{query} {' '.join(bounds)}"


def _subtract_months(value: datetime, months: int) -> datetime:
    month_index = value.year * 12 + value.month - 1 - months
    year, month_zero = divmod(month_index, 12)
    month = month_zero + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


def parse_published_at(value: object, now: datetime | None = None) -> datetime | None:
    """Parse ISO, RFC, common date, and relative age values from search APIs."""
    if value is None or value == "":
        return None
    now = now or datetime.now(timezone.utc)
    if isinstance(value, datetime):
        parsed = value
    else:
        raw = str(value).strip()
        if not raw:
            return None
        lowered = raw.lower()
        if lowered in {"today", "just now"}:
            return now
        if lowered == "yesterday":
            return now - timedelta(days=1)
        relative = re.search(
            r"(?P<count>\d+)\s+(?P<unit>minute|hour|day|week|month|year)s?\s+ago",
            lowered,
        )
        if relative:
            count = int(relative.group("count"))
            unit = relative.group("unit")
            if unit == "month":
                return _subtract_months(now, count)
            if unit == "year":
                return _subtract_months(now, count * 12)
            seconds = {
                "minute": 60,
                "hour": 3600,
                "day": 86400,
                "week": 604800,
            }[unit]
            return now - timedelta(seconds=count * seconds)

        parsed = None
        iso_value = raw.replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(iso_value)
        except ValueError:
            pass
        if parsed is None:
            try:
                parsed = parsedate_to_datetime(raw)
            except (TypeError, ValueError, OverflowError):
                pass
        if parsed is None:
            for fmt in (
                "%Y-%m-%d", "%Y/%m/%d", "%B %d, %Y", "%b %d, %Y",
                "%d %B %Y", "%d %b %Y",
            ):
                try:
                    parsed = datetime.strptime(raw, fmt)
                    break
                except ValueError:
                    continue
        if parsed is None:
            return None

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def filter_recent_results(results: list[SearchResult]) -> list[SearchResult]:
    """Drop explicitly stale results and rank dated results ahead of unknowns."""
    now, cutoff = search_freshness_window()
    fresh: list[tuple[SearchResult, datetime | None]] = []
    for result in results:
        raw_date = result.published or result.extra.get("published_date")
        published_at = parse_published_at(raw_date, now)
        if published_at and published_at < cutoff:
            logger.debug("Dropping stale search result (%s): %s", published_at.date(), result.url)
            continue
        result.extra.setdefault("freshness_window_start", cutoff.date().isoformat())
        result.extra.setdefault("freshness_window_end", now.date().isoformat())
        result.extra["freshness"] = "recent" if published_at else "unknown"
        if published_at:
            result.extra["published_at"] = published_at.isoformat()
        fresh.append((result, published_at))

    # Preserve relevance order among equally fresh results while putting known
    # recent items first. Python's sort is stable.
    fresh.sort(key=lambda item: item[1] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return [result for result, _ in fresh]


class TavilyProvider(SearchProvider):
    name = "tavily"

    def search(self, query: str, max_results: int | None = None) -> list[SearchResult]:
        url = "https://api.tavily.com/search"
        payload = {
            "api_key": settings.tavily_api_key,
            "query": freshness_query(query),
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
        return filter_recent_results(results)


class BraveProvider(SearchProvider):
    name = "brave"

    def search(self, query: str, max_results: int | None = None) -> list[SearchResult]:
        headers = {
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "X-Subscription-Token": settings.brave_api_key,
        }
        now, cutoff = search_freshness_window()
        params = {
            "q": freshness_query(query),
            "count": max_results or settings.search_max_results,
            "freshness": f"{cutoff.date().isoformat()}to{now.date().isoformat()}",
        }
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
        return filter_recent_results(results)


class FallbackSearchProvider(SearchProvider):
    """Try configured hosted providers in order, then curated offline data."""

    name = "search_fallback"

    def __init__(self, providers: list[SearchProvider]) -> None:
        self.providers = providers

    def search(self, query: str, max_results: int | None = None) -> list[SearchResult]:
        for provider in self.providers:
            try:
                results = provider.search(query, max_results)
                if results:
                    return results
            except Exception as exc:  # noqa: BLE001
                logger.warning("Search fallback %s failed: %s", provider.name, exc)
        return []


class AgentSearchProvider(SearchProvider):
    """Self-hosted search via AgentSearch (https://github.com/brcrusoe72/agent-search).

    Free, zero-API-key alternative to Tavily/Exa that bundles SearXNG. Talks
    to the local agent-search API over plain HTTP. If the instance is
    unreachable it automatically falls back to Tavily/Brave/offline so the
    research engine never stops (spec §38).
    """

    name = "agent_search"

    def __init__(self, fallback: SearchProvider | None = None) -> None:
        self.base_url = settings.agent_search_url.rstrip("/")
        self.token = settings.agent_search_token
        self.fallback = fallback or _agent_search_fallback_provider()

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _mark_down(self, exc: Exception) -> None:
        global _agent_search_down_until
        _agent_search_down_until = time.time() + _AGENT_SEARCH_BACKOFF_SECONDS
        logger.warning(
            "agent_search unreachable (%s) — using %s for %ss; will retry",
            exc, self.fallback.name, _AGENT_SEARCH_BACKOFF_SECONDS,
        )

    def search(self, query: str, max_results: int | None = None) -> list[SearchResult]:
        if time.time() < _agent_search_down_until:
            return self.fallback.search(query, max_results)
        try:
            with httpx.Client(timeout=15, headers=self._headers()) as client:
                resp = client.get(
                    f"{self.base_url}/search",
                    params={
                        "q": freshness_query(query),
                        "count": max_results or settings.search_max_results,
                    },
                )
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:  # noqa: BLE001
            self._mark_down(exc)
            return self.fallback.search(query, max_results)
        results = []
        for item in data.get("results", []):
            published = (
                item.get("published")
                or item.get("publishedDate")
                or item.get("published_date")
                or item.get("date")
                or item.get("age")
            )
            results.append(SearchResult(
                title=item.get("title", ""),
                url=item.get("url", ""),
                snippet=item.get("snippet", ""),
                source=self.name,
                published=published,
                extra={"score": item.get("score"), "engines": item.get("engines", [])},
            ))
        recent_results = filter_recent_results(results)
        if recent_results:
            return recent_results
        # A healthy agent-search engine can still return only explicitly old
        # pages. Return those real (dated) results rather than falling through
        # to the offline seed sources — demo data must never leak into
        # production research when a real search backend is healthy (spec §2).
        return results if results else self.fallback.search(query, max_results)

    def read(self, url: str, max_chars: int = 6000) -> dict[str, Any] | None:
        """Extract page content via agent-search /read (escalating extraction:
        direct -> readability -> UA rotation -> Wayback ...)."""
        if time.time() < _agent_search_down_until:
            return None
        try:
            with httpx.Client(timeout=40, headers=self._headers()) as client:
                resp = client.get(f"{self.base_url}/read", params={"url": url})
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:  # noqa: BLE001
            self._mark_down(exc)
            return None
        # success is a required field on ReadResponse, but be defensive: treat
        # a non-empty content payload as success even if the flag were absent.
        if data.get("success") is False or not data.get("content"):
            return None
        return {
            "url": url,
            "title": "",
            "text": (data.get("content") or "")[:max_chars],
            "status": 200,
            "strategy": data.get("strategy"),
            "chars": data.get("chars", 0),
        }

    # ------------------------------------------------------------------
    # Native AgentSearch capabilities (spec §4/§60-63): deep/strategy/
    # news/jobs/sources/read_batch. Each follows the same resilience
    # pattern: skip a known-down instance, fall back, never crash.
    # ------------------------------------------------------------------
    def _get_json(self, path: str, params: dict) -> dict | None:
        if time.time() < _agent_search_down_until:
            return None
        try:
            with httpx.Client(timeout=30, headers=self._headers()) as client:
                resp = client.get(f"{self.base_url}{path}", params=params)
                resp.raise_for_status()
                return resp.json()
        except Exception as exc:  # noqa: BLE001
            self._mark_down(exc)
            return None

    @staticmethod
    def _map_results(data: dict | None, max_results: int | None = None) -> list[SearchResult]:
        """Map an agent-search results payload into SearchResult objects."""
        if not data:
            return []
        results: list[SearchResult] = []
        for item in data.get("results", []):
            published = (
                item.get("published") or item.get("publishedDate")
                or item.get("published_date") or item.get("date") or item.get("age")
            )
            results.append(SearchResult(
                title=item.get("title", ""),
                url=item.get("url", ""),
                snippet=item.get("snippet", ""),
                source="agent_search",
                published=published,
                extra={"score": item.get("score"), "engines": item.get("engines", []),
                       "mode": item.get("mode"), "language": item.get("language")},
            ))
            if max_results and len(results) >= max_results:
                break
        return filter_recent_results(results)

    def deep_search(self, query: str, count: int = 10,
                    mode: str | None = None, engines: str | None = None) -> list[SearchResult]:
        """AgentSearch /search/deep — multi-round synthesis search (spec §60).
        Used for obscure entities, high-value opportunities, weak or
        conflicting initial results. Expensive: do not call for every lead."""
        data = self._get_json("/search/deep", {"q": freshness_query(query), "count": count,
                                                "mode": mode or "general",
                                                "engines": engines or ""})
        return self._map_results(data, count)

    def search_strategy(self, query: str, mode: str = "general", count: int = 10,
                        engines: str | None = None) -> list[SearchResult]:
        """AgentSearch /search/strategy — map a research task to a named
        strategy: general | code | academic | news | reference | community
        (spec §61)."""
        data = self._get_json("/search/strategy", {"q": freshness_query(query), "mode": mode,
                                                    "count": count, "engines": engines or ""})
        return self._map_results(data, count)

    def search_news(self, query: str, count: int = 10) -> list[SearchResult]:
        """AgentSearch /news — structured news search (spec §63)."""
        data = self._get_json("/news", {"q": query, "count": count})
        return self._map_results(data, count)

    def search_extract(self, query: str, count: int = 5, mode: str | None = None) -> list[dict]:
        """AgentSearch /search/extract — search + inline content extraction in
        one call (kill-chain extraction on top results). Returns list of dicts
        with title/url/snippet plus extracted content. Falls back to the plain
        search mapping if the endpoint is unavailable."""
        if time.time() < _agent_search_down_until:
            return []
        try:
            with httpx.Client(timeout=60, headers=self._headers()) as client:
                params = {"q": freshness_query(query), "count": count}
                if mode:
                    params["mode"] = mode
                resp = client.get(f"{self.base_url}/search/extract", params=params)
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:  # noqa: BLE001
            self._mark_down(exc)
            return []
        out: list[dict] = []
        for item in data.get("results", []):
            content = item.get("content") or ""
            if not content:
                # some payloads nest extraction under "extracted"/"text"
                content = (item.get("extracted") or item.get("text") or "")[:6000]
            out.append({
                "title": item.get("title", ""),
                "url": item.get("url", ""),
                "snippet": item.get("snippet", ""),
                "published": (item.get("published") or item.get("publishedDate")
                               or item.get("published_date") or item.get("date") or item.get("age")),
                "extracted": content[:6000],
                "strategy": item.get("strategy"),
            })
            if len(out) >= count:
                break
        return out

    def report_fetch_failure(self, url: str, strategies_tried: list[str] | None = None,
                             error: str | None = None) -> bool:
        """AgentSearch /adapt/report — feed a fetch failure into the evolver
        so it can tune extraction strategies (spec §30 learning loop).
        Best-effort: never raises, never blocks research."""
        if time.time() < _agent_search_down_until:
            return False
        try:
            with httpx.Client(timeout=10, headers=self._headers()) as client:
                resp = client.post(f"{self.base_url}/adapt/report", json={
                    "url": url,
                    "strategies_tried": strategies_tried or [],
                    "error": (error or "")[:1000],
                })
                return resp.status_code < 400
        except Exception as exc:  # noqa: BLE001
            self._mark_down(exc)
            return False

    def search_jobs(self, query: str, count: int = 10) -> list[SearchResult]:
        """AgentSearch /search/jobs — dedicated job search (spec §62)."""
        data = self._get_json("/search/jobs", {"q": query, "count": count})
        return self._map_results(data, count)

    def search_sources(self, topic: str, count: int = 15) -> list[SearchResult]:
        """AgentSearch /search/sources — primary-source discovery (spec §55)."""
        data = self._get_json("/search/sources", {"q": topic, "count": count})
        return self._map_results(data, count)

    def read_batch(self, urls: list[str], max_chars: int = 4000) -> list[dict]:
        """AgentSearch POST /read/batch — batch URL extraction (spec §59)."""
        if not urls or time.time() < _agent_search_down_until:
            return []
        try:
            with httpx.Client(timeout=60, headers=self._headers()) as client:
                resp = client.post(f"{self.base_url}/read/batch",
                                   json={"urls": urls, "max_chars": max_chars})
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:  # noqa: BLE001
            self._mark_down(exc)
            return []
        results = data.get("results") if isinstance(data, dict) else data
        if not isinstance(results, list):
            return []
        out: list[dict] = []
        for item in results:
            if not isinstance(item, dict):
                continue
            out.append({
                "url": item.get("url", ""),
                "text": (item.get("content") or item.get("text") or "")[:max_chars],
                "success": item.get("success", False),
                "strategy": item.get("strategy"),
            })
        return out

    def health(self) -> dict | None:
        """Probe agent-search /health (spec §84). Returns dict or None."""
        if time.time() < _agent_search_down_until:
            return {"reachable": False, "backoff": True}
        data = self._get_json("/health", {})
        if data is None:
            return {"reachable": False}
        data["reachable"] = True
        return data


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
        return filter_recent_results(results)


def _keyed_or_offline_provider() -> SearchProvider:
    """A keyed provider (Tavily or Brave) if configured, else offline seed."""
    if settings.tavily_api_key:
        return TavilyProvider()
    if settings.brave_api_key:
        return BraveProvider()
    return OfflineProvider()


def _agent_search_fallback_provider() -> SearchProvider:
    """Build the complete fallback chain used when AgentSearch is unavailable."""
    providers: list[SearchProvider] = []
    if settings.tavily_api_key:
        providers.append(TavilyProvider())
    if settings.brave_api_key:
        providers.append(BraveProvider())
    providers.append(OfflineProvider())
    return FallbackSearchProvider(providers)


def get_search_provider() -> SearchProvider:
    """Resolve the active search provider from configuration (spec §2/§87).

    Paid providers (Tavily/Brave) are OPTIONAL and only selected when the
    user EXPLICITLY sets SEARCH_PROVIDER to them AND provides a key. In
    particular SEARCH_PROVIDER=offline always means offline seed sources — a
    Tavily/Brave key sitting in .env must NEVER hijack an explicit offline or
    agent_search selection. agent_search is the primary default and needs no
    key.
    """
    provider = settings.search_provider.strip().lower()
    if provider == "agent_search":
        if settings.agent_search_url:
            return AgentSearchProvider()
        logger.warning("SEARCH_PROVIDER=agent_search but AGENT_SEARCH_URL is empty — using offline")
        return OfflineProvider()
    if provider == "tavily":
        if settings.tavily_api_key:
            return TavilyProvider()
        logger.warning("SEARCH_PROVIDER=tavily but TAVILY_API_KEY is empty — using offline")
        return OfflineProvider()
    if provider == "brave":
        if settings.brave_api_key:
            return BraveProvider()
        logger.warning("SEARCH_PROVIDER=brave but BRAVE_API_KEY is empty — using offline")
        return OfflineProvider()
    if provider == "offline":
        return OfflineProvider()
    logger.warning("Unknown SEARCH_PROVIDER=%r — using offline", provider)
    return OfflineProvider()


def fetch_page(url: str, max_chars: int = 6000) -> dict[str, Any]:
    """Fetch a public page and extract readable-ish text. When the active
    provider is the self-hosted AgentSearch, use its layered /read extraction
    (direct -> readability -> UA rotation -> Wayback Machine ...) first and
    fall back to a direct fetch below on failure. Returns {url, title, text,
    status} (plus strategy when agent-search handled it).

    Fetch failures are reported to AgentSearch's /adapt/report evolver
    (best-effort) so its extraction strategy keeps improving (spec §30).
    """
    provider = get_search_provider()
    if isinstance(provider, AgentSearchProvider):
        extracted = provider.read(url, max_chars)
        if extracted and extracted.get("text"):
            return extracted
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
        if isinstance(provider, AgentSearchProvider):
            provider.report_fetch_failure(url, error=str(exc))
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


# ---------------------------------------------------------------------------
# ResearchSearchService (spec §4/§5/§56-63): the intelligent research facade.
# ---------------------------------------------------------------------------
class ResearchSearchService:
    """High-level research interface built on the agent-search provider.

    Provides search(), deep_search(), search_and_extract(), read_url(),
    read_batch(), search_jobs(), search_news(), search_sources(),
    search_strategy() with query expansion, source diversity, caching and
    evidence extraction. AgentSearch is the primary backend (spec §2/§87);
    Tavily/Brave remain optional fallbacks only (disabled by default, never
    part of the normal path).
    """

    def __init__(self, provider: SearchProvider | None = None) -> None:
        self.provider = provider or get_search_provider()

    # --- query expansion (spec §5) -------------------------------------
    @staticmethod
    def expand_query(query: str) -> list[str]:
        """Generate research-dimension query variants for an entity.

        Example: "ABC Rwanda" ->
          ["ABC Rwanda", "ABC Rwanda projects", "ABC Rwanda technology",
           "ABC Rwanda digital transformation", "ABC Rwanda jobs", ...]
        """
        base = query.strip()
        if not base:
            return []
        dimensions = [
            "projects", "technology", "digital transformation", "jobs", "hiring",
            "ICT", "procurement", "tender", "training", "partnership", "funding",
            "RFP", "annual report", "recent news",
        ]
        variants = [base]
        for dim in dimensions:
            variants.append(f"{base} {dim}")
        return variants

    # --- core search ---------------------------------------------------
    def search(self, query: str, max_results: int | None = None,
               use_cache: bool = True, kind: str = "query") -> list[SearchResult]:
        """Search with app-level caching (spec §56). The cache key includes
        the kind and result-count so different queries/limits never collide."""
        cache_key = _cache_key(f"{kind}:{max_results or ''}:{query}")
        if use_cache:
            cached = cache_lookup(kind, cache_key)
            if cached is not None:
                return [SearchResult(**item) for item in cached]
        results = self.provider.search(query, max_results)
        if use_cache and results:
            cache_store(kind, cache_key, [r.to_dict() for r in results])
        return results

    def deep_search(self, query: str, count: int = 10, mode: str | None = None,
                    use_cache: bool = True) -> list[SearchResult]:
        """Deep search (spec §60) with cache; falls back to plain search when
        the provider has no deep capability (offline/keyed providers)."""
        cache_key = _cache_key(f"deep:{mode or 'general'}:{query}")
        if use_cache:
            cached = cache_lookup("query", cache_key)
            if cached is not None:
                return [SearchResult(**item) for item in cached]
        deep = getattr(self.provider, "deep_search", None)
        results = deep(query, count=count, mode=mode) if callable(deep) \
            else self.provider.search(query, count)
        if use_cache and results:
            cache_store("query", cache_key, [r.to_dict() for r in results])
        return results

    def search_strategy(self, query: str, mode: str = "general", count: int = 10,
                        use_cache: bool = True) -> list[SearchResult]:
        """Strategy search (spec §61); maps to plain search for non-agent-search."""
        cache_key = _cache_key(f"strategy:{mode}:{query}")
        if use_cache:
            cached = cache_lookup("query", cache_key)
            if cached is not None:
                return [SearchResult(**item) for item in cached]
        fn = getattr(self.provider, "search_strategy", None)
        results = fn(query, mode=mode, count=count) if callable(fn) \
            else self.provider.search(query, count)
        if use_cache and results:
            cache_store("query", cache_key, [r.to_dict() for r in results])
        return results

    def search_news(self, query: str, count: int = 10, use_cache: bool = True) -> list[SearchResult]:
        """News search (spec §63) with short TTL."""
        cache_key = _cache_key(f"news:{query}")
        if use_cache:
            cached = cache_lookup("news", cache_key)
            if cached is not None:
                return [SearchResult(**item) for item in cached]
        fn = getattr(self.provider, "search_news", None)
        results = fn(query, count=count) if callable(fn) else self.provider.search(query, count)
        if use_cache and results:
            cache_store("news", cache_key, [r.to_dict() for r in results])
        return results

    def search_jobs(self, query: str, count: int = 10, use_cache: bool = True) -> list[SearchResult]:
        """Job search (spec §62) with short TTL."""
        cache_key = _cache_key(f"jobs:{query}")
        if use_cache:
            cached = cache_lookup("jobs", cache_key)
            if cached is not None:
                return [SearchResult(**item) for item in cached]
        fn = getattr(self.provider, "search_jobs", None)
        results = fn(query, count=count) if callable(fn) else self.provider.search(query, count)
        if use_cache and results:
            cache_store("jobs", cache_key, [r.to_dict() for r in results])
        return results

    def search_sources(self, topic: str, count: int = 15, use_cache: bool = True) -> list[SearchResult]:
        """Primary-source discovery (spec §55) with long TTL."""
        cache_key = _cache_key(f"sources:{topic}")
        if use_cache:
            cached = cache_lookup("sources", cache_key)
            if cached is not None:
                return [SearchResult(**item) for item in cached]
        fn = getattr(self.provider, "search_sources", None)
        results = fn(topic, count=count) if callable(fn) else self.provider.search(topic, count)
        if use_cache and results:
            cache_store("sources", cache_key, [r.to_dict() for r in results])
        return results

    # --- URL reading ---------------------------------------------------
    def read_url(self, url: str, max_chars: int = 6000, use_cache: bool = True) -> dict[str, Any]:
        """Read a single URL (via agent-search /read when available), cached."""
        cache_key = _cache_key(f"read:{url}")
        if use_cache:
            cached = cache_lookup("read", cache_key)
            if cached:
                return cached[0]
        result = fetch_page(url, max_chars=max_chars)
        if use_cache and result.get("text"):
            cache_store("read", cache_key, [result])
        return result

    def read_batch(self, urls: list[str], max_chars: int = 4000) -> list[dict]:
        """Batch URL extraction (spec §59) via agent-search /read/batch."""
        fn = getattr(self.provider, "read_batch", None)
        if callable(fn):
            return fn(urls, max_chars=max_chars)
        return [fetch_page(url, max_chars=max_chars) for url in urls]

    # --- combined research helpers -------------------------------------
    def search_and_extract(self, query: str, max_results: int = 6,
                           max_chars: int = 3000, mode: str | None = None) -> list[dict]:
        """Search then extract the top results into readable text (spec §7).
        Uses AgentSearch's native /search/extract (search + kill-chain content
        extraction in one call) when the provider supports it, falling back to
        a two-step search -> batch-read otherwise. `mode` maps to AgentSearch
        strategy modes (general/news/reference/...) when supported."""
        extract = getattr(self.provider, "search_extract", None)
        if callable(extract):
            try:
                items = extract(query, count=max_results, mode=mode)
            except Exception as exc:  # noqa: BLE001
                logger.debug("search_extract failed, falling back: %s", exc)
                items = []
            if items:
                return [{
                    "title": i.get("title", ""), "url": i.get("url", ""),
                    "snippet": i.get("snippet", ""), "source": "agent_search",
                    "published": i.get("published"), "extra": {},
                    "extracted": (i.get("extracted") or "")[:max_chars],
                    "published_at": i.get("published"),
                    "freshness": "recent" if i.get("published") else "unknown",
                } for i in items]
        results = self.search(query, max_results=max_results)
        urls = [r.url for r in results if is_public_source(r.url)][:4]
        extracted = self.read_batch(urls, max_chars=max_chars) if urls else []
        text_by_url = {e["url"]: e.get("text", "") for e in extracted}
        out = []
        for r in results:
            out.append({
                **r.to_dict(),
                "extracted": text_by_url.get(r.url, ""),
                "published_at": r.extra.get("published_at"),
                "freshness": r.extra.get("freshness"),
            })
        return out

    def research_entity(self, entity: str, *, country: str | None = None,
                        languages: list[str] | None = None) -> dict:
        """Multi-dimension research plan for an organization (spec §5/§14).

        Returns {entity, queries, results, evidence} where evidence items carry
        language + quality metadata for the evidence engine.
        """
        from services.evidence import Evidence, source_quality

        langs = languages or ["en"]
        variants = self.expand_query(entity)[:8]
        queries: list[dict] = []
        results: list[SearchResult] = []
        for variant in variants:
            for lang in langs:
                q = variant if lang == "en" else _translate_query(variant, lang)
                queries.append({"query": q, "language": lang})
        for q in queries:
            try:
                hits = self.search(q["query"], max_results=4, use_cache=True)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Entity research query failed %r: %s", q["query"], exc)
                continue
            for h in hits:
                if not is_public_source(h.url) and h.source != "offline-seed":
                    continue
                h.extra["language"] = q["language"]
                results.append(h)
        evidence = []
        for h in results[:14]:
            evidence.append(Evidence(
                claim=h.snippet or h.title,
                url=h.url, source=h.source, published=h.published,
                claim_type="FACT", confidence=0.6,
                language=h.extra.get("language", "en"),
            ).to_dict())
        return {"entity": entity, "queries": queries, "results":
                [r.to_dict() for r in results], "evidence": evidence}


# ---------------------------------------------------------------------------
# Multilingual query generation (spec §14)
# ---------------------------------------------------------------------------
# Lightweight translation tables for research keywords — enough to generate
# searchable queries in French / Kinyarwanda / Swahili for the core signals.
_TRANSLATIONS: dict[str, dict[str, str]] = {
    "projects": {"fr": "projets", "rw": "imishinga", "sw": "miradi"},
    "technology": {"fr": "technologie", "rw": "ikoranabuhanga", "sw": "teknolojia"},
    "digital transformation": {"fr": "transformation numérique", "rw": "imihindukire ya digitale", "sw": "mageuzi ya kidijitali"},
    "jobs": {"fr": "emplois", "rw": "akazi", "sw": "ajira"},
    "hiring": {"fr": "recrutement", "rw": "gushakisha akazi", "sw": "kuajiri"},
    "ICT": {"fr": "TIC", "rw": "TIC", "sw": "TEHAMA"},
    "procurement": {"fr": "marchés publics", "rw": "imihigo y'ubuguzi", "sw": "manunuzi"},
    "tender": {"fr": "appel d'offres", "rw": "irushanwa ryo gutanga serivisi", "sw": "zabuni"},
    "training": {"fr": "formation", "rw": "amahugurwa", "sw": "mafunzo"},
    "partnership": {"fr": "partenariat", "rw": "ubufatanye", "sw": "ushirikiano"},
    "funding": {"fr": "financement", "rw": "inkunga", "sw": "ufadhili"},
    "RFP": {"fr": "appel à propositions", "rw": "icyifuzo cy'umushinga", "sw": "ombi la mapendekezo"},
    "annual report": {"fr": "rapport annuel", "rw": "raporo y'umwaka", "sw": "ripoti ya mwaka"},
    "recent news": {"fr": "actualités récentes", "rw": "amakuru mashya", "sw": "habari za hivi karibuni"},
    "digital skills": {"fr": "compétences numériques", "rw": "ubumenyi bwa digitale", "sw": "ujuzi wa kidijitali"},
    "digital literacy": {"fr": "alphabétisation numérique", "rw": "kumenya gukoresha ikoranabuhanga", "sw": "kujua kusoma na kuandika kidijitali"},
    "youth employment": {"fr": "emploi des jeunes", "rw": "akazi ku rubyiruko", "sw": "ajira kwa vijana"},
}


def _translate_query(query: str, language: str) -> str:
    """Translate the research keywords in a query; unknown parts stay English."""
    translated = query
    for english, per_lang in _TRANSLATIONS.items():
        replacement = per_lang.get(language)
        if not replacement:
            continue
        translated = re.sub(
            rf"\b{re.escape(english)}\b", replacement, translated, flags=re.IGNORECASE,
        )
    return translated


def multilingual_queries(entity: str, languages: list[str]) -> list[dict]:
    """Generate query variants across languages for an entity (spec §14)."""
    out: list[dict] = []
    for variant in ResearchSearchService.expand_query(entity)[:8]:
        for lang in languages:
            q = variant if lang == "en" else _translate_query(variant, lang)
            out.append({"query": q, "language": lang, "original": variant})
    return out


def _cache_key(value: str) -> str:
    import hashlib
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
