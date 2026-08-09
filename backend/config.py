"""Central configuration for the AfriTech Bridge Autonomous AI Agent.

All values are read from environment variables / .env (see .env.example).
The system is designed to degrade gracefully: with no external API keys it
runs in a safe offline mode (heuristic AI, seed sources, log-only email).
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Core
    app_name: str = "AfriTech Bridge Autonomous AI Agent"
    environment: str = "development"
    debug: bool = False
    database_url: str = f"sqlite:///{BASE_DIR / 'data' / 'agent.db'}"
    timezone: str = "Africa/Kigali"

    # Admin authentication (username/password login, spec §35)
    admin_username: str = "admin"
    admin_password: str = "change-me-admin-password"
    auth_session_hours: int = 12
    # Legacy bearer token (still accepted as a fallback for scripts/tests)
    admin_token: str = "change-me-to-a-long-random-token"

    # Web search
    search_provider: str = "agent_search"  # agent_search | tavily | brave | offline
    tavily_api_key: str = ""
    brave_api_key: str = ""
    # Self-hosted AgentSearch (https://github.com/brcrusoe72/agent-search):
    # a free, zero-API-key alternative to Tavily/Exa that bundles SearXNG.
    # No keys needed — just run `docker compose up -d` in the agent-search
    # checkout and point AGENT_SEARCH_URL at it. If it is unreachable the
    # system automatically falls back to Tavily/Brave (if keys are set) or
    # the offline seed sources.
    agent_search_url: str = "http://localhost:3939"
    agent_search_token: str = ""  # optional bearer token (AGENT_SEARCH_TOKEN)
    search_max_results: int = 10
    search_top_k: int = 8
    search_recency_months: int = 3  # rolling freshness window for web research

    # AI / LLM
    ai_provider: str = "nvidia_nim"  # nvidia_nim | openrouter | deepseek | openai | gemini | offline
    nvidia_api_key: str = ""
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    nvidia_model: str = "meta/llama-3.3-70b-instruct"
    openrouter_api_key: str = ""
    # NOTE: these must be OpenRouter slugs, not Anthropic API model IDs.
    # OpenRouter rejects IDs like "anthropic/claude-sonnet-4-20250514" (400).
    openrouter_model: str = "anthropic/claude-sonnet-4"
    openrouter_cheap_model: str = "anthropic/claude-haiku-4.5"
    deepseek_api_key: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""
    ai_base_url: str = ""
    ai_max_tokens: int = 1024
    ai_top_p: float = 0.7
    # Free-model rate-limit resilience (§40): free OpenRouter models share an
    # account-wide pool (~20 req/min; 50/day free or 1,000/day after a one-time
    # $10 lifetime credit top-up). These knobs keep the agent under those
    # limits and schedule a retry instead of failing when a limit is hit.
    ai_min_interval_seconds: float = 1.0      # min gap between paid AI calls
    ai_free_min_interval_seconds: float = 4.0 # min gap between free-model calls (20/min pool)
    ai_max_inline_wait_seconds: int = 30      # wait inline for 429 retry-after up to this; beyond -> schedule
    ai_rate_limit_base_delay_seconds: int = 300  # default retry delay when 429 lacks Retry-After
    ai_max_retry_attempts: int = 3            # cap on scheduled rate-limit retries before giving up
    retry_due_interval_minutes: int = 15      # scheduler cadence for re-running rate-limited steps

    # Email / outreach
    email_mode: str = "log"  # log | brevo | smtp
    outreach_dry_run: bool = True
    email_from_name: str = "AfriTech Bridge"
    email_from_email: str = "afritech.bridge@yahoo.com"
    brevo_api_key: str = ""
    brevo_sender_email: str = "afritech.bridge@yahoo.com"
    brevo_sender_name: str = "AfriTech Bridge"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    max_contacts_per_day: int = 30
    max_per_domain_per_day: int = 3
    max_followups: int = 3
    followup_1_days: int = 3
    followup_2_days: int = 7
    followup_3_days: int = 14

    # Lead scoring thresholds
    lead_score_high_min: int = 75
    lead_score_medium_min: int = 60
    lead_score_low_min: int = 40

    # Scheduling
    check_inbox_interval_minutes: int = 60
    urgent_search_interval_hours: int = 3
    research_interval_hours: int = 6
    daily_run_hour: int = 6
    weekly_run_day: str = "fri"
    weekly_run_hour: int = 7
    monthly_run_day: int = 1

    # Geographic strategy
    tier1_countries: str = "Rwanda"
    tier2_countries: str = "Kenya,Uganda,Tanzania,Burundi,Ethiopia"

    # Webhook
    inbound_webhook_token: str = "change-me-too"

    # CORS (Vite dev server + any hosted frontend)
    # Comma-separated allowed browser origins: the Vite dev server plus the
    # hosted Vercel frontend (direct cross-origin API calls from the browser).
    cors_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,"
        "https://afritech-bridge-ai-agent.vercel.app"
    )

    # Observability
    log_level: str = "INFO"

    # ------------------------------------------------------------------
    @property
    def cors_origins_list(self) -> list[str]:
        return _split(self.cors_origins)

    @property
    def tier1_list(self) -> list[str]:
        return _split(self.tier1_countries)

    @property
    def tier2_list(self) -> list[str]:
        return _split(self.tier2_countries)

    @property
    def followup_days(self) -> list[int]:
        return [self.followup_1_days, self.followup_2_days, self.followup_3_days][: self.max_followups]

    @property
    def ai_configured(self) -> bool:
        provider = self.ai_provider.strip().lower()
        if provider in {"nvidia", "nvidia_nim", "nim"}:
            return bool(self.nvidia_api_key)
        if provider == "openrouter":
            return bool(self.openrouter_api_key)
        if provider == "deepseek":
            return bool(self.deepseek_api_key)
        if provider == "openai":
            return bool(self.openai_api_key)
        if provider == "gemini":
            return bool(self.gemini_api_key)
        return False

    @property
    def agent_search_configured(self) -> bool:
        return bool(self.agent_search_url)

    @property
    def search_configured(self) -> bool:
        """True when any real web-search provider is configured (self-hosted
        agent-search counts — it needs no API key)."""
        return bool(
            self.agent_search_url or self.tavily_api_key or self.brave_api_key
        )

    @property
    def email_configured(self) -> bool:
        return bool(self.brevo_api_key or (self.smtp_host and self.smtp_username))

    @property
    def can_send_email(self) -> bool:
        """Real sending only allowed when explicitly enabled + configured."""
        return self.email_mode != "log" and not self.outreach_dry_run and self.email_configured


def _split(value: str) -> list[str]:
    return [c.strip() for c in value.split(",") if c.strip()]


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    return s


settings = get_settings()
