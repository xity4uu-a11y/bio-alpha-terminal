"""Centralized Pydantic Settings configuration for Bio-Alpha Terminal."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Database
    database_url: str = Field(
        default="sqlite+aiosqlite:///./data/bio_alpha.db",
        description="SQLAlchemy async URL (PostgreSQL+asyncpg in prod, SQLite+aiosqlite locally).",
    )

    # Federal APIs
    sec_user_agent: str = Field(
        default="BioAlphaTerminal research@bioalpha.io",
        description="Required SEC EDGAR Fair Access User-Agent string.",
    )
    uspto_api_key: str = Field(
        default="",
        description="Optional USPTO Open Data Portal API key (falls back to Google Patents XHR).",
    )
    openfda_api_key: str = Field(
        default="",
        description="Optional OpenFDA API key (raises daily limit from 1,000 to 120,000).",
    )

    # LLM Reasoning
    llm_provider: Literal["auto", "openai", "anthropic", "gemini", "offline"] = "auto"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o"
    openai_base_url: str = "https://api.openai.com/v1"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-3-7-sonnet-20250219"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-pro"

    # Embeddings
    embedding_provider: Literal["auto", "openai", "local_hash"] = "auto"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536

    # Dispatch (Resend / SendGrid / Dry-Run)
    email_provider: Literal["dry_run", "resend", "sendgrid"] = "dry_run"
    resend_api_key: str = ""
    sendgrid_api_key: str = ""
    email_from: str = "Bio-Alpha Terminal <briefing@bioalpha.io>"
    email_recipients: str = "analyst@fund.example"

    # Ingestion & Schedule
    ingestion_lookback_hours: int = 24
    schedule_hour_est: int = 6
    schedule_minute_est: int = 0
    output_dir: Path = Path("./out")
    data_dir: Path = Path("./data")
    log_level: str = "INFO"

    # API Security (protect POST /runs/daily & POST /subscribers in production)
    admin_api_key: str = Field(
        default="",
        description="API key required in X-API-Key header for mutating FastAPI endpoints.",
    )
    cors_allowed_origins: str = Field(
        default="http://localhost:3000,https://xity4uu-a11y.github.io",
        description="Comma-separated CORS allowlist for the FastAPI server.",
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgresql")

    @property
    def recipient_list(self) -> list[str]:
        return [addr.strip() for addr in self.email_recipients.split(",") if addr.strip()]

    def resolve_llm_provider(self) -> tuple[str, str]:
        """Select active LLM provider + model, defaulting to deterministic offline if no keys exist."""
        if self.llm_provider == "offline":
            return ("offline", "bio-alpha-deterministic-v1")
        if self.llm_provider == "openai" and self.openai_api_key:
            return ("openai", self.openai_model)
        if self.llm_provider == "anthropic" and self.anthropic_api_key:
            return ("anthropic", self.anthropic_model)
        if self.llm_provider == "gemini" and self.gemini_api_key:
            return ("gemini", self.gemini_model)
        if self.llm_provider == "auto":
            if self.openai_api_key:
                return ("openai", self.openai_model)
            if self.anthropic_api_key:
                return ("anthropic", self.anthropic_model)
            if self.gemini_api_key:
                return ("gemini", self.gemini_model)
        return ("offline", "bio-alpha-deterministic-v1")

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        (self.output_dir / "briefs").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "snapshots").mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    return settings
