"""
Application configuration using Pydantic Settings.

Environment variables are loaded from .env file and override default values.
"""

import logging
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    """Application settings."""

    # Application
    app_name: str = Field(default="info-aggregator", description="Application name")
    app_env: Literal["development", "testing", "production"] = Field(
        default="development", description="Application environment"
    )
    debug: bool = Field(default=False, description="Debug mode")
    api_host: str = Field(default="0.0.0.0", description="API host")
    api_port: int = Field(default=8000, description="API port")

    # Database
    database_url: str = Field(
        default="postgresql+asyncpg://user:password@localhost:5432/info_aggregator",
        description="Database connection URL",
    )
    database_echo: bool = Field(default=False, description="Echo SQL queries")

    # Redis
    redis_url: str = Field(
        default="redis://localhost:6379/0", description="Redis connection URL"
    )

    # Celery
    celery_broker_url: str = Field(
        default="redis://localhost:6379/1", description="Celery broker URL"
    )
    celery_result_backend: str = Field(
        default="redis://localhost:6379/2", description="Celery result backend URL"
    )

    # Security
    secret_key: str = Field(
        default="change-this-secret-key-in-production", description="Secret key for JWT"
    )
    algorithm: str = Field(default="HS256", description="JWT algorithm")
    access_token_expire_minutes: int = Field(
        default=30, description="Access token expiration time in minutes"
    )
    api_key: str = Field(
        default="change-this-api-key-in-production", description="API key for admin endpoints"
    )

    # Rate limiting (slowapi)
    rate_limit_enabled: bool = Field(
        default=True,
        description="Master switch for rate limiting (also disabled when debug=True)",
    )
    rate_limit_default: str = Field(
        default="300/minute",
        description="Default rate limit applied to every route",
    )
    rate_limit_storage_url: str = Field(
        default="",
        description="Redis URL for rate-limit counters (empty = in-memory storage)",
    )

    # Outbound HTTP (SSRF guard)
    outbound_allow_private: bool = Field(
        default=False,
        description=(
            "Allow server-side fetches to private/loopback addresses. "
            "Enable ONLY for trusted corporate-proxy networks."
        ),
    )

    # OpenAI
    openai_api_key: str = Field(default="", description="OpenAI API key")
    openai_model: str = Field(default="gpt-4-turbo-preview", description="OpenAI model")
    openai_embedding_model: str = Field(
        default="text-embedding-3-small", description="OpenAI embedding model"
    )

    # Scoring (LLM quality scoring provider)
    scoring_provider: str = Field(
        default="deepseek",
        description="LLM provider for quality scoring (deepseek, glm, kimi)",
    )

    # Content Fetching
    user_agent: str = Field(
        default="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        description="User agent for HTTP requests",
    )
    request_timeout: int = Field(default=30, description="Request timeout in seconds")
    max_content_length: int = Field(
        default=1048576, description="Maximum content length in bytes"
    )

    # Celery Beat Schedule
    celery_beat_schedule_enabled: bool = Field(
        default=True, description="Enable Celery beat schedule"
    )

    # Celery execution mode
    # - True (default): tasks run synchronously in-process (single-process dev mode).
    #   Good for unit tests and one-off triggers; no worker/beat needed.
    # - False: tasks go through Redis broker and are consumed by Celery worker.
    #   Required for auto-discovery / auto-fetch / beat-scheduled workflows.
    celery_always_eager: bool = Field(
        default=True,
        description="Run Celery tasks synchronously in-process (dev) vs via worker (prod)",
    )
    celery_eager_propagates: bool = Field(
        default=True,
        description="Re-raise task exceptions to caller when in eager mode",
    )
    source_discovery_interval_hours: int = Field(
        default=6, description="Source discovery interval in hours"
    )
    content_fetch_interval_minutes: int = Field(
        default=15, description="Content fetch interval in minutes"
    )
    quality_score_interval_minutes: int = Field(
        default=30, description="Quality score interval in minutes"
    )

    # Logging
    log_level: str = Field(default="INFO", description="Log level")
    log_format: Literal["json", "text"] = Field(
        default="json", description="Log format"
    )

    # LLM cost control
    scoring_daily_limit: int = Field(
        default=200,
        description="Max LLM scoring calls per UTC day (set 0 to disable)",
    )
    scoring_alert_threshold: float = Field(
        default=0.8,
        ge=0.0, le=1.0,
        description="Fraction of daily_limit at which to emit a warning (0-1)",
    )

    # CORS
    cors_origins: list[str] = Field(
        default=["http://localhost:3000", "http://localhost:8000"],
        description="CORS allowed origins",
    )
    cors_allow_credentials: bool = Field(default=True, description="CORS allow credentials")

    # Embedding Service
    embedding_provider: str = Field(
        default="openai",
        description="Embedding provider (jina, zhipu, openai)",
    )
    embedding_api_key: str = Field(default="", description="Embedding API key")
    embedding_api_base: str = Field(
        default="https://api.openai.com/v1",
        description="Embedding API base URL (for OpenAI-compatible APIs)",
    )

    # Provider-specific API keys (can override embedding_api_key)
    jina_api_key: str = Field(default="", description="Jina AI API key")
    zhipu_api_key: str = Field(default="", description="ZhipuAI API key")

    # HTTP proxy for outbound HTTP requests (e.g., source discovery).
    # Set to e.g. "http://127.0.0.1:7892" when corporate firewall blocks direct access.
    # Leave empty to use system / environment variables.
    http_proxy: str = Field(
        default="",
        description="HTTP proxy URL (e.g. http://127.0.0.1:7892)",
    )
    https_proxy: str = Field(
        default="",
        description="HTTPS proxy URL (e.g. http://127.0.0.1:7892)",
    )
    # Disable SSL verification for outbound HTTPS requests (corporate proxy scenario
    # where the proxy re-signs certificates). Set to true ONLY for trusted networks.
    discovery_insecure_ssl: bool = Field(
        default=False,
        description="Disable SSL verification for source discovery HTTP requests",
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, v: str | list[str]) -> list[str]:
        """Parse CORS origins from string or list."""
        if isinstance(v, str):
            # Handle JSON array string format
            if v.startswith("[") and v.endswith("]"):
                import json

                return json.loads(v)
            return [origin.strip() for origin in v.split(",")]
        return v

    @model_validator(mode="after")
    def _validate_security_settings(self) -> "Settings":
        """
        Validate security-critical settings at startup.

        Raises ValueError if:
        - secret_key or api_key is still the default placeholder in non-dev modes
        - CORS allows wildcard origin in production mode
        """
        default_secret = "change-this-secret-key-in-production"
        default_api_key = "change-this-api-key-in-production"
        is_dev = self.app_env == "development" or self.debug

        # ── Secret keys must not be defaults outside development ──
        if not is_dev:
            if self.secret_key == default_secret:
                raise ValueError(
                    "SECRET_KEY must be changed from the default value in "
                    "non-development environments. Set SECRET_KEY in .env or "
                    "environment variables."
                )
            if self.api_key == default_api_key:
                raise ValueError(
                    "API_KEY must be changed from the default value in "
                    "non-development environments. Set API_KEY in .env or "
                    "environment variables."
                )

        # ── CORS wildcard is never safe ──
        if "*" in self.cors_origins and not is_dev:
            raise ValueError(
                "CORS allow_origins=['*'] is not allowed in production. "
                "Explicitly list the allowed origins."
            )

        if "*" in self.cors_origins:
            logger.warning(
                "CORS allow_origins=['*'] is insecure. "
                "Use explicit origins in production."
            )

        return self


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()


# Global settings instance
settings = get_settings()
