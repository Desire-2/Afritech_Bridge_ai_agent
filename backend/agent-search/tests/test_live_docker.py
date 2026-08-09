"""Optional live Docker smoke tests for a running AgentSearch stack.

These tests are skipped by default. Enable them with:

    AGENTSEARCH_DOCKER_INTEGRATION=1 pytest tests/test_live_docker.py -q

The tests are *adaptive* to the deployed stack:

- If the API enforces bearer auth (AGENT_SEARCH_TOKEN set on the container),
  set AGENT_SEARCH_TOKEN or AGENTSEARCH_TOKEN here too, or the auth-required
  checks will skip with a clear message.
- If the API runs without auth (the default), the checks run without a token.
- The private/Tor stack (:3940) is optional — those checks skip cleanly when
  the stack is not running. Start it with:

    docker compose -f docker-compose.yml -f examples/compose.private.yml up -d

Live engine defaults are reliable general web engines (bing first — most
reliable from datacenter IPs); override with AGENTSEARCH_LIVE_ENGINES (e.g.
"github" to exercise the code strategy).
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest
import requests


pytestmark = pytest.mark.skipif(
    os.getenv("AGENTSEARCH_DOCKER_INTEGRATION") != "1",
    reason="Set AGENTSEARCH_DOCKER_INTEGRATION=1 for live Docker smoke tests",
)


PUBLIC_BASE_URL = os.getenv("AGENTSEARCH_PUBLIC_URL", "http://127.0.0.1:3939")
PRIVATE_BASE_URL = os.getenv("AGENTSEARCH_PRIVATE_URL", "http://127.0.0.1:3940")
TIMEOUT = float(os.getenv("AGENTSEARCH_DOCKER_TIMEOUT", "60"))
# Reliable general engines by default, most reliable first — a single flaky
# engine (e.g. github on a datacenter IP) must not make the whole smoke run
# fail. Override per-stack.
LIVE_QUERY = os.getenv("AGENTSEARCH_LIVE_QUERY", "python programming language")
LIVE_ENGINES = os.getenv("AGENTSEARCH_LIVE_ENGINES", "bing,brave,duckduckgo")

# Cache of whether each base URL actually enforces bearer auth (probed once).
_AUTH_ENFORCED: dict[str, bool] = {}


def _load_token() -> str | None:
    env_token = os.getenv("AGENT_SEARCH_TOKEN") or os.getenv("AGENTSEARCH_TOKEN")
    if env_token:
        return env_token.strip()

    candidates = [
        Path.cwd() / "credentials" / "agent-search-token.txt",
        Path.home() / ".openclaw" / "workspace" / "credentials" / "agent-search-token.txt",
        Path.home() / ".config" / "agent-search" / "token",
    ]
    for path in candidates:
        try:
            if path.exists():
                token = path.read_text(encoding="utf-8").strip()
                if token:
                    return token
        except OSError:
            continue
    return None


def _auth_enforced(base_url: str) -> bool:
    """Probe whether the stack actually requires a bearer token.

    Only definitive outcomes (200/401 responses) are cached. A transient probe
    failure is reported as "not enforced" but NOT cached, so the next call
    re-probes instead of poisoning the cache for the whole session.
    """
    cached = _AUTH_ENFORCED.get(base_url)
    if cached is not None:
        return cached
    try:
        resp = requests.get(f"{base_url.rstrip('/')}/engines", timeout=TIMEOUT)
        # 401 = auth enforced; anything else (200/403/404) means open or broken.
        _AUTH_ENFORCED[base_url] = resp.status_code == 401
    except requests.RequestException:
        # Unreachable — the per-test _require_stack check reports it properly.
        return False
    return _AUTH_ENFORCED[base_url]


def _require_stack(base_url: str, label: str) -> None:
    """Skip with a helpful reason when a stack on base_url is not reachable."""
    try:
        requests.get(f"{base_url.rstrip('/')}/health", timeout=TIMEOUT)
    except requests.RequestException:
        pytest.skip(
            f"{label} stack ({base_url}) is not reachable — start it first "
            f"(public: `docker compose up -d`; private/Tor: "
            f"`docker compose -f docker-compose.yml -f examples/compose.private.yml up -d`)"
        )


def _headers(base_url: str, required: bool = False) -> dict[str, str]:
    """Build auth headers adaptively.

    - Token configured → always send it.
    - No token + server enforces auth + required → skip with a clear message.
    - No token + server does not enforce auth → proceed without a header.
    """
    token = _load_token()
    if token:
        return {"Authorization": f"Bearer {token}"}
    if required and _auth_enforced(base_url):
        pytest.skip("Set AGENT_SEARCH_TOKEN or AGENTSEARCH_TOKEN for authenticated live checks")
    return {}


def _get_json(base_url: str, path: str, *, headers: dict[str, str] | None = None, **params) -> dict | list:
    response = requests.get(
        f"{base_url.rstrip('/')}{path}",
        params=params or None,
        headers=headers or {},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    return response.json()


def _get_response(base_url: str, path: str, *, headers: dict[str, str] | None = None, **params) -> requests.Response:
    return requests.get(
        f"{base_url.rstrip('/')}{path}",
        params=params or None,
        headers=headers or {},
        timeout=TIMEOUT,
    )


# ---- Public stack ------------------------------------------------------------

def test_public_health() -> None:
    _require_stack(PUBLIC_BASE_URL, "public")
    data = _get_json(PUBLIC_BASE_URL, "/health")
    assert data["status"] in {"healthy", "degraded"}, data
    assert data["searxng_available"] is True
    assert data["search_available"] is True
    assert data.get("upstream_status") in {"ok", "degraded"}
    if data["status"] == "degraded":
        assert data.get("upstream_errors") or data.get("unresponsive_engines")


def test_public_engines_authenticated() -> None:
    _require_stack(PUBLIC_BASE_URL, "public")
    data = _get_json(PUBLIC_BASE_URL, "/engines", headers=_headers(PUBLIC_BASE_URL, required=True))
    assert isinstance(data, list)
    assert data
    assert any(engine.get("enabled") for engine in data)


def test_public_search_authenticated() -> None:
    _require_stack(PUBLIC_BASE_URL, "public")
    data = _get_json(
        PUBLIC_BASE_URL,
        "/search",
        headers=_headers(PUBLIC_BASE_URL, required=True),
        q=LIVE_QUERY,
        count=3,
        engines=LIVE_ENGINES,
    )
    assert data.get("meta", {}).get("upstream_status") in {"ok", "degraded"}, data.get("meta")
    assert data.get("results"), data
    assert data["meta"]["total"] >= 1
    assert data["meta"]["engines_used"]


def test_public_strategy_code_authenticated() -> None:
    _require_stack(PUBLIC_BASE_URL, "public")
    data = _get_json(
        PUBLIC_BASE_URL,
        "/search/strategy",
        headers=_headers(PUBLIC_BASE_URL, required=True),
        q=LIVE_QUERY,
        count=3,
        mode="code",
    )
    meta = data.get("meta", {})
    assert meta.get("mode") == "code", meta
    assert meta.get("upstream_status") in {"ok", "degraded", "error"}, meta
    assert data.get("results"), data
    assert meta["total"] >= 1
    attempt_engines = [engine for attempt in meta.get("engine_attempts", []) for engine in attempt.get("engines", [])]
    assert {"github", "mdn", "docker hub"}.issubset(set(attempt_engines)), meta
    assert "bing" not in attempt_engines
    assert "bing" not in meta.get("engines_used", [])


def test_public_invalid_engine_does_not_fallback_authenticated() -> None:
    _require_stack(PUBLIC_BASE_URL, "public")
    response = _get_response(
        PUBLIC_BASE_URL,
        "/search",
        headers=_headers(PUBLIC_BASE_URL, required=True),
        q=LIVE_QUERY,
        count=3,
        engines="notarealengine",
    )

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["message"] == "Unknown or disabled search engine(s)"
    assert detail["invalid_engines"] == ["notarealengine"]


# ---- Private / Tor stack (optional overlay) ------------------------------------

def test_private_health() -> None:
    _require_stack(PRIVATE_BASE_URL, "private/Tor")
    data = _get_json(PRIVATE_BASE_URL, "/health")
    assert data["status"] in {"healthy", "degraded"}, data
    assert data["searxng_available"] is True
    assert data["search_available"] is True
    assert data.get("upstream_status") in {"ok", "degraded"}
    if data["status"] == "degraded":
        assert data.get("upstream_errors") or data.get("unresponsive_engines")


def test_private_search_authenticated() -> None:
    _require_stack(PRIVATE_BASE_URL, "private/Tor")
    data = _get_json(
        PRIVATE_BASE_URL,
        "/search",
        headers=_headers(PRIVATE_BASE_URL, required=True),
        q=LIVE_QUERY,
        count=3,
        engines=LIVE_ENGINES,
    )
    assert data.get("meta", {}).get("upstream_status") in {"ok", "degraded"}, data.get("meta")
    assert data.get("results"), data
    assert data["meta"]["total"] >= 1
    assert data["meta"]["engines_used"]


def test_private_strategy_private_authenticated() -> None:
    _require_stack(PRIVATE_BASE_URL, "private/Tor")
    data = _get_json(
        PRIVATE_BASE_URL,
        "/search/strategy",
        headers=_headers(PRIVATE_BASE_URL, required=True),
        q=LIVE_QUERY,
        count=3,
        mode="private",
    )
    meta = data.get("meta", {})
    assert meta.get("mode") == "private", meta
    assert meta.get("upstream_status") in {"ok", "degraded", "error"}, meta
    assert data.get("results"), data
    assert meta["total"] >= 1
    attempt_engines = [engine for attempt in meta.get("engine_attempts", []) for engine in attempt.get("engines", [])]
    assert "github" in attempt_engines
    assert "docker hub" in attempt_engines
    assert "bing" not in attempt_engines
    assert "bing" not in meta.get("engines_used", [])


def test_private_invalid_engine_does_not_fallback_authenticated() -> None:
    _require_stack(PRIVATE_BASE_URL, "private/Tor")
    response = _get_response(
        PRIVATE_BASE_URL,
        "/search",
        headers=_headers(PRIVATE_BASE_URL, required=True),
        q=LIVE_QUERY,
        count=3,
        engines="notarealengine",
    )

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["message"] == "Unknown or disabled search engine(s)"
    assert detail["invalid_engines"] == ["notarealengine"]
