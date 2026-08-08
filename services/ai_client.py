"""AI client with cost-aware model routing (spec §40).

Provider support (all OpenAI-compatible chat-completions):
  - openrouter (primary, matches existing LMS setup)
  - deepseek
  - openai
  - gemini (via OpenAI-compatible endpoint)

When no API key is configured the client falls back to deterministic
heuristic responses so the whole system remains testable and demoable.
Strong model  -> deep research, personalized outreach, proposals, strategy
Cheap model   -> classification, dedup, extraction, scoring
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

import httpx

from config import settings

logger = logging.getLogger("agent.ai")

# NOTE: these must be valid OpenRouter slugs (see https://openrouter.ai/api/v1/models).
# Anthropic API IDs such as "anthropic/claude-sonnet-4-20250514" are NOT accepted.
DEFAULT_STRONG_MODEL = "anthropic/claude-sonnet-4"
DEFAULT_CHEAP_MODEL = "anthropic/claude-haiku-4.5"

# Fallback chain tried when OpenRouter rejects the configured model ID
# (deprecated/renamed slug, unsupported params) — spec §38 failure recovery.
# Keep these to verified OpenRouter slugs.
STRONG_MODEL_FALLBACKS = [
    "anthropic/claude-sonnet-4",
    "anthropic/claude-sonnet-4.5",
    "anthropic/claude-sonnet-5",
]
CHEAP_MODEL_FALLBACKS = [
    "anthropic/claude-haiku-4.5",
    "anthropic/claude-3-haiku",
]

# HTTP statuses treated as transient: retried with exponential backoff.
TRANSIENT_STATUSES = frozenset({429, 500, 502, 503, 504})


class AIClient:
    def __init__(self) -> None:
        self.provider = settings.ai_provider
        self.api_key = (
            settings.openrouter_api_key or settings.deepseek_api_key
            or settings.openai_api_key or settings.gemini_api_key
        )
        self.base_url = settings.ai_base_url or self._default_base_url()
        self.strong_model = settings.openrouter_model or DEFAULT_STRONG_MODEL
        self.cheap_model = settings.openrouter_cheap_model or DEFAULT_CHEAP_MODEL
        self.max_tokens = settings.ai_max_tokens

    # ------------------------------------------------------------------
    def _default_base_url(self) -> str:
        if self.provider == "deepseek":
            return "https://api.deepseek.com"
        if self.provider == "openai":
            return "https://api.openai.com/v1"
        if self.provider == "gemini":
            return "https://generativelanguage.googleapis.com/v1beta/openai"
        # openrouter default
        return "https://openrouter.ai/api/v1"

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    # ------------------------------------------------------------------
    def complete(
        self,
        system: str,
        user: str,
        *,
        cheap: bool = False,
        temperature: float = 0.4,
        max_tokens: int | None = None,
        json_mode: bool = False,
    ) -> str:
        """Run a completion. Returns text; raises on repeated failure.

        Resilience (spec §38): transient provider errors (429/5xx) are retried
        with exponential backoff, and if the provider rejects the configured
        model (deprecated/renamed slug etc.) the next candidate in the fallback
        chain is tried, so a single bad model ID never kills an agent run.
        """
        model = self.cheap_model if cheap else self.strong_model
        if not self.configured:
            return self._heuristic_response(system, user)
        errors: list[str] = []
        for candidate in self._model_candidates(model, cheap):
            for retry in range(3):
                try:
                    return self._call_api(system, user, candidate, temperature, max_tokens, json_mode)
                except httpx.HTTPStatusError as exc:
                    status = exc.response.status_code
                    errors.append(f"{candidate}: HTTP {status} {exc.response.text[:200]}")
                    if status not in TRANSIENT_STATUSES:
                        break  # permanent error (e.g. invalid model ID) -> next candidate
                    logger.warning(
                        "AI model %s transient HTTP %s — retrying in %ss",
                        candidate, status, 2 ** retry,
                    )
                except httpx.TransportError as exc:
                    # Network timeouts / connection errors are transient too (§38).
                    errors.append(f"{candidate}: transport error {exc}")
                    logger.warning(
                        "AI model %s transport error — retrying in %ss",
                        candidate, 2 ** retry,
                    )
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{candidate}: {exc}")
                    break
                if retry < 2:
                    time.sleep(2 ** retry)
        raise RuntimeError("AI provider failed: " + " | ".join(errors))

    def complete_json(
        self,
        system: str,
        user: str,
        *,
        cheap: bool = False,
        temperature: float = 0.2,
    ) -> dict:
        """Completion that must return a JSON object."""
        raw = self.complete(system, user, cheap=cheap, temperature=temperature, json_mode=True)
        return self._parse_json(raw)

    # ------------------------------------------------------------------
    def _model_candidates(self, model: str, cheap: bool) -> list[str]:
        """Ordered model list to try: configured model first, then fallbacks.

        Fallbacks only apply to OpenRouter (its slugs are provider-specific);
        for other providers the configured model ID is authoritative.
        """
        if self.provider != "openrouter":
            return [model]
        fallbacks = CHEAP_MODEL_FALLBACKS if cheap else STRONG_MODEL_FALLBACKS
        return [model] + [f for f in fallbacks if f != model]

    def _call_api(self, system: str, user: str, model: str, temperature: float,
                  max_tokens: int | None, json_mode: bool) -> str:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if self.provider == "openrouter":
            headers["HTTP-Referer"] = "https://jobs.afritechbridge.online"
            headers["X-Title"] = "AfriTech Bridge Autonomous Agent"
        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens or self.max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        url = f"{self.base_url.rstrip('/')}/chat/completions"
        with httpx.Client(timeout=90) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"]

    @staticmethod
    def _parse_json(raw: str) -> dict:
        raw = raw.strip()
        if raw.startswith("```"):
            raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.MULTILINE).strip()
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            # Try to extract the first {...} block
            match = re.search(r"\{.*\}", raw, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group(0))
                except json.JSONDecodeError:
                    pass
            # Some models answer in prose ("**Category:** X", "Confidence: 0.9")
            # instead of strict JSON. Parse key: value lines so the
            # classification/scoring data is not silently lost.
            parsed = AIClient._parse_key_values(raw)
            if parsed:
                return parsed
            logger.warning("AI returned unparseable JSON: %.200s", raw)
            return {}

    @staticmethod
    def _parse_key_values(raw: str) -> dict:
        """Extract `Key: value` pairs from prose/markdown model output."""
        out: dict[str, Any] = {}
        for line in raw.splitlines():
            line = line.strip().lstrip("-*").strip()
            m = re.match(r"(?:\*\*)?([A-Za-z_][A-Za-z0-9_ ]*?)(?:\*\*)?\s*[:：]\s*(.+)", line)
            if not m:
                continue
            key = re.sub(r"\s+", "_", m.group(1).strip().lower())
            if key in {"http", "https"}:
                continue  # don't treat URLs as key/value pairs
            value = m.group(2).strip().strip("`").strip("*").strip()
            if value.startswith("//"):
                continue  # URL remnant (e.g. "Check https://...")
            if not key or not value or key in out:
                continue
            out[key] = AIClient._coerce_scalar(value)
        return out

    @staticmethod
    def _coerce_scalar(value: str) -> Any:
        low = value.lower()
        if low == "true":
            return True
        if low == "false":
            return False
        try:
            return int(value)
        except ValueError:
            pass
        try:
            return float(value)
        except ValueError:
            pass
        return value

    # ------------------------------------------------------------------
    def _heuristic_response(self, system: str, user: str) -> str:
        """Deterministic offline fallback so the agent runs with zero keys."""
        lower_system = system.lower()
        lower_user = user.lower()
        # Order matters: reply/response classification FIRST (its prompt also
        # contains the word "classify"), then lead-category classification.
        if "reply" in lower_system or "response" in lower_system:
            return json.dumps(self._heuristic_response_class(lower_user))
        if "classify" in lower_system or "classification" in lower_system:
            return json.dumps(self._heuristic_classify(lower_user))
        if "follow-up" in lower_system or "followup" in lower_system:
            return json.dumps({"body": self._heuristic_followup(lower_user)})
        if "score" in lower_system:
            return json.dumps(self._heuristic_score(lower_user))
        if "profile" in lower_system and "organization" in lower_system:
            return json.dumps(self._heuristic_profile(lower_user))
        if "outreach" in lower_system or "email" in lower_system:
            org = self._extract_prospect(lower_user)
            subject = f"Opportunity to support {org.title()}" if org else "AfriTech Bridge — opportunity"
            return json.dumps({"subject": subject, "body": self._heuristic_outreach(lower_user)})
        return ""

    # ------------------------------------------------------------------
    @staticmethod
    def _heuristic_classify(text: str) -> dict:
        cats = []
        for cat, words in {
            "SOFTWARE_CLIENT": ["software", "website", "web app", "system", "digital platform", "lms", "automation", "dashboard"],
            "TRAINING_CLIENT": ["training", "skills", "capacity", "excel", "coding", "workshop"],
            "EMPLOYER": ["hiring", "vacancy", "jobs", "recruit", "internship", "careers"],
            "JOB_PLACEMENT_PARTNER": ["recruit", "talent", "graduate", "workforce"],
            "RURAL_DIGITAL_SKILLS_PARTNER": ["rural", "digital inclusion", "digital literacy", "community ict"],
            "NGO_PARTNER": ["ngo", "non-profit", "development organization", "community"],
            "GOVERNMENT_PARTNER": ["government", "ministry", "public", "municipal"],
            "DONOR": ["grant", "donor", "foundation", "funding"],
            "GRANT_OPPORTUNITY": ["grant", "call for proposals", "request for proposals"],
            "TENDER": ["tender", "rfp", "rfq", "procurement", "bidding"],
            "EDUCATION_PARTNER": ["school", "university", "college", "education", "academy"],
            "STARTUP": ["startup", "founder", "incubator"],
            "ADVERTISING_CLIENT": ["advertise", "marketing", "visibility", "promotion"],
        }.items():
            if any(w in text for w in words):
                cats.append(cat)
        return {"categories": cats or ["OTHER"], "reason": "keyword match"}

    @staticmethod
    def _heuristic_score(text: str) -> dict:
        score = 50
        score += 15 if any(w in text for w in ["rfp", "tender", "grant", "deadline", "urgent", "hiring"]) else 0
        score += 10 if any(w in text for w in ["rwanda", "kigali"]) else 0
        score += 8 if any(w in text for w in ["kenya", "uganda", "tanzania", "burundi", "ethiopia"]) else 0
        score += 7 if any(w in text for w in ["budget", "funding", "project", "program"]) else 0
        score = min(95, max(5, score))
        return {"lead_score": score, "confidence": 55}

    @staticmethod
    def _heuristic_profile(text: str) -> dict:
        return {
            "organization": "",
            "industry": "unknown",
            "organization_type": "unknown",
            "technology_needs": [],
            "training_needs": [],
            "employment_needs": [],
            "digital_inclusion_needs": [],
            "funding_signals": [],
            "pain_points": [],
            "possible_afritech_solution": [],
            "evidence": [],
        }

    @staticmethod
    def _extract_prospect(text: str) -> str:
        """Best-effort org name from a personalization prompt ('Prospect: X')."""
        m = re.search(r"prospect:\s*(.+)", text)
        return m.group(1).strip().splitlines()[0].strip() if m else ""

    @staticmethod
    def _heuristic_outreach(text: str) -> str:
        org = AIClient._extract_prospect(text)
        mention = f" at {org.title()}" if org else ""
        return (
            "Hello,\n\n"
            f"I'm reaching out from AfriTech Bridge{mention}, a technology and "
            "skills-development company in Rwanda working across tech education, "
            "job placement, software development, and digital skills for communities.\n\n"
            "We noticed your organization may benefit from our services and would "
            "welcome a short conversation. Our portfolio includes the AfriTech Bridge "
            "LMS (study.afritechbridge.online), a job portal (jobs.afritechbridge.online), "
            "and custom software development.\n\n"
            "Would a brief call in the coming days be convenient? You can simply reply "
            "to this email to stop future messages.\n\nBest regards,\nAfriTech Bridge"
        )

    @staticmethod
    def _heuristic_followup(text: str) -> str:
        return (
            "I wanted to follow up on our earlier message about how AfriTech Bridge "
            "could support your work — whether through tech training, talent, or "
            "software. A short call would let us share a few concrete ideas. If now "
            "isn't a good time, just reply 'unsubscribe' and we'll stop contacting you."
        )

    @staticmethod
    def _heuristic_response_class(text: str) -> dict:
        low = text.lower()
        if any(w in low for w in ["unsubscribe", "stop email", "do not contact", "remove me"]):
            return {"classification": "UNSUBSCRIBE", "confidence": 0.9}
        if any(w in low for w in ["out of office", "annual leave", "on vacation", "away from"]):
            return {"classification": "OUT_OF_OFFICE", "confidence": 0.9}
        if any(w in low for w in ["not interested", "no thanks", "not needed", "please don't"]):
            return {"classification": "NOT_INTERESTED", "confidence": 0.85}
        if any(w in low for w in ["wrong person", "wrong contact", "not the right person",
                                  "not responsible", "not the correct person", "incorrect person"]):
            return {"classification": "WRONG_CONTACT", "confidence": 0.7}
        if any(w in low for w in ["meeting", "call", "schedule", "available", "calendar"]):
            return {"classification": "MEETING_REQUEST", "confidence": 0.8}
        if any(w in low for w in ["proposal", "quotation", "quote"]):
            return {"classification": "REQUEST_FOR_PROPOSAL", "confidence": 0.8}
        if any(w in low for w in ["price", "cost", "budget", "how much"]):
            return {"classification": "PRICE_REQUEST", "confidence": 0.8}
        if any(w in low for w in ["interested", "tell me more", "sounds good", "please send", "more information"]):
            return {"classification": "INTERESTED", "confidence": 0.75}
        if any(w in low for w in ["yes", "great", "thank you", "looks good", "go ahead"]):
            return {"classification": "POSITIVE", "confidence": 0.7}
        if any(w in low for w in ["later", "not now", "busy", "next month"]):
            return {"classification": "NOT_NOW", "confidence": 0.7}
        return {"classification": "OTHER", "confidence": 0.4}


ai_client = AIClient()
