"""AI client tests: credit-aware 402 recovery + model fallbacks (§38/§40)."""
from __future__ import annotations

import httpx

from config import settings
from services.ai_client import AIClient, _affordable_tokens


def _client() -> AIClient:
    c = AIClient()
    c.api_key = "test-key"
    c.provider = "openrouter"
    c.strong_model = "anthropic/claude-sonnet-4"
    c.cheap_model = "anthropic/claude-haiku-4.5"
    c.max_tokens = 1600
    return c


def test_nvidia_nim_provider_defaults(monkeypatch):
    monkeypatch.setattr(settings, "ai_provider", "nvidia_nim")
    monkeypatch.setattr(settings, "nvidia_api_key", "nvidia-key")
    monkeypatch.setattr(settings, "openrouter_api_key", "openrouter-key")
    monkeypatch.setattr(settings, "nvidia_base_url", "https://integrate.api.nvidia.com/v1")
    monkeypatch.setattr(settings, "nvidia_model", "meta/llama-3.3-70b-instruct")

    client = AIClient()

    assert client.provider == "nvidia_nim"
    assert client.api_key == "nvidia-key"
    assert client.base_url == "https://integrate.api.nvidia.com/v1"
    assert client.strong_model == "meta/llama-3.3-70b-instruct"
    assert client.cheap_model == "meta/llama-3.3-70b-instruct"


def test_nvidia_nim_request_shape(monkeypatch):
    monkeypatch.setattr(settings, "ai_provider", "nvidia_nim")
    monkeypatch.setattr(settings, "nvidia_api_key", "nvidia-key")
    monkeypatch.setattr(settings, "nvidia_model", "meta/llama-3.3-70b-instruct")
    monkeypatch.setattr(settings, "ai_top_p", 0.7)
    client = AIClient()
    calls = []

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, **kwargs):
            calls.append((url, kwargs))
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "hello"}}]},
                request=httpx.Request("POST", url),
            )

    monkeypatch.setattr(httpx, "Client", FakeClient)
    assert client._call_api("system", "user", client.strong_model, 0.2, 1024, False) == "hello"

    url, kwargs = calls[0]
    assert url == "https://integrate.api.nvidia.com/v1/chat/completions"
    assert kwargs["headers"]["Authorization"] == "Bearer nvidia-key"
    assert kwargs["json"]["model"] == "meta/llama-3.3-70b-instruct"
    assert kwargs["json"]["top_p"] == 0.7
    assert kwargs["json"]["max_tokens"] == 1024


def _err_402() -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "http://openrouter.test/chat/completions")
    resp = httpx.Response(
        402, request=req,
        text='{"error":{"message":"This request requires more credits, or fewer '
             'max_tokens. You requested up to 1600 tokens, but can only afford 1157."}}',
    )
    return httpx.HTTPStatusError("402 Payment Required", request=req, response=resp)


def test_affordable_tokens_parser():
    assert _affordable_tokens("can only afford 1157 tokens") == 1157
    assert _affordable_tokens("can only afford 64") == 64
    assert _affordable_tokens("no hint here") is None
    assert _affordable_tokens("") is None


def test_402_reduces_max_tokens_and_retries_same_model(monkeypatch):
    c = _client()
    calls: list[tuple[str, int | None]] = []

    def fake_call(system, user, model, temperature, max_tokens, json_mode):
        calls.append((model, max_tokens))
        if len(calls) == 1:
            raise _err_402()
        return '{"lead_score": 80}'

    monkeypatch.setattr(c, "_call_api", fake_call)
    out = c.complete("sys", "user", json_mode=True, max_tokens=1600)
    assert out == '{"lead_score": 80}'
    # First attempt uses the full budget; the 402 hint (1157) minus margin (16)
    # is used for the credit-aware retry on the SAME model.
    assert calls[0] == ("anthropic/claude-sonnet-4", 1600)
    assert calls[1] == ("anthropic/claude-sonnet-4", 1141)


def test_402_falls_back_to_next_model_when_balance_too_low(monkeypatch):
    c = _client()
    calls: list[tuple[str, int | None]] = []

    def fake_call(system, user, model, temperature, max_tokens, json_mode):
        calls.append((model, max_tokens))
        # The premium model rejects both the full and the reduced budget.
        if model == "anthropic/claude-sonnet-4":
            raise _err_402()
        return '{"lead_score": 70}'

    monkeypatch.setattr(c, "_call_api", fake_call)
    out = c.complete("sys", "user", json_mode=True)
    assert out == '{"lead_score": 70}'
    # The cheaper fallback in the chain eventually answered.
    assert calls[-1][0] != "anthropic/claude-sonnet-4"
    assert calls[-1][0] in ("anthropic/claude-sonnet-4.5", "anthropic/claude-sonnet-5",
                            "deepseek/deepseek-chat", "meta-llama/llama-3.3-70b-instruct",
                            "google/gemma-4-26b-a4b-it:free",
                            "nvidia/nemotron-3-super-120b-a12b:free")


def test_non_402_errors_do_not_trigger_credit_retry(monkeypatch):
    c = _client()
    calls: list[tuple[str, int | None]] = []

    def fake_call(system, user, model, temperature, max_tokens, json_mode):
        calls.append((model, max_tokens))
        if len(calls) == 1:
            req = httpx.Request("POST", "http://openrouter.test/chat/completions")
            resp = httpx.Response(400, request=req, text='{"error":{"message":"bad request"}}')
            raise httpx.HTTPStatusError("400 Bad Request", request=req, response=resp)
        return '{"ok": true}'

    monkeypatch.setattr(c, "_call_api", fake_call)
    out = c.complete("sys", "user", json_mode=True)
    assert out == '{"ok": true}'
    # A 400 is permanent for that model: no credit retry, straight to next model.
    assert calls[0][0] == "anthropic/claude-sonnet-4"
    assert calls[1][0] == "anthropic/claude-sonnet-4.5"


def test_429_with_long_retry_after_raises_rate_limit_error(monkeypatch):
    from services.ai_client import RateLimitError
    c = _client()

    def fake_call(system, user, model, temperature, max_tokens, json_mode):
        req = httpx.Request("POST", "http://openrouter.test/chat/completions")
        resp = httpx.Response(429, request=req,
                              headers={"Retry-After": "600"},
                              text='{"error":{"message":"Rate limit exceeded"}}')
        raise httpx.HTTPStatusError("429 Too Many Requests", request=req, response=resp)

    monkeypatch.setattr(c, "_call_api", fake_call)
    try:
        c.complete("sys", "user")
        raise AssertionError("expected RateLimitError")
    except RateLimitError as exc:
        assert exc.retry_after == 600
        assert "429" not in str(exc)  # intentional, friendly message


def test_429_with_short_retry_after_waits_inline(monkeypatch):
    c = _client()
    calls: list[int] = []

    def fake_call(system, user, model, temperature, max_tokens, json_mode):
        calls.append(1)
        if len(calls) == 1:
            req = httpx.Request("POST", "http://openrouter.test/chat/completions")
            resp = httpx.Response(429, request=req,
                                  headers={"Retry-After": "1"},
                                  text='{"error":{"message":"Rate limit exceeded"}}')
            raise httpx.HTTPStatusError("429 Too Many Requests", request=req, response=resp)
        return '{"ok": true}'

    monkeypatch.setattr(c, "_call_api", fake_call)
    out = c.complete("sys", "user")
    assert out == '{"ok": true}'
    assert len(calls) == 2  # one 429 + one successful retry after the short wait


def test_free_fallback_chain_includes_stable_free_models():
    from services.ai_client import FREE_MODEL_FALLBACKS
    assert "openrouter/free" in FREE_MODEL_FALLBACKS
    for slug in FREE_MODEL_FALLBACKS:
        assert slug.endswith(":free") or slug == "openrouter/free"
    # Free models are appended to both chains.
    from services.ai_client import CHEAP_MODEL_FALLBACKS, STRONG_MODEL_FALLBACKS
    assert set(FREE_MODEL_FALLBACKS) <= set(STRONG_MODEL_FALLBACKS)
    assert set(FREE_MODEL_FALLBACKS) <= set(CHEAP_MODEL_FALLBACKS)
