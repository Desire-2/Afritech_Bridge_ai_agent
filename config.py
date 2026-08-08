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
    search_provider: str = "offline"  # tavily | brave | offline
    tavily_api_key: str = ""
    brave_api_key: str = ""
    search_max_results: int = 10
    search_top_k: int = 8

    # AI / LLM
    ai_provider: str = "offline"  # openrouter | deepseek | openai | gemini | offline
    openrouter_api_key: str = ""
    # NOTE: these must be OpenRouter slugs, not Anthropic API model IDs.
    # OpenRouter rejects IDs like "anthropic/claude-sonnet-4-20250514" (400).
    openrouter_model: str = "anthropic/claude-sonnet-4"
    openrouter_cheap_model: str = "anthropic/claude-haiku-4.5"
    deepseek_api_key: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""
    ai_base_url: str = ""
    ai_max_tokens: int = 1600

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
        return bool(
            self.openrouter_api_key or self.deepseek_api_key
            or self.openai_api_key or self.gemini_api_key
        )

    @property
    def search_configured(self) -> bool:
        return bool(self.tavily_api_key or self.brave_api_key)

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
