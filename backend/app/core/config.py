"""
Application configuration using Pydantic Settings.

Environment variables are loaded from .env file and override default values.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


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

    # OpenAI
    openai_api_key: str = Field(default="", description="OpenAI API key")
    openai_model: str = Field(default="gpt-4-turbo-preview", description="OpenAI model")
    openai_embedding_model: str = Field(
        default="text-embedding-3-small", description="OpenAI embedding model"
    )

    # Content Fetching
    user_agent: str = Field(
        default="Info-Aggregator/1.0 (+https://example.com/bot)",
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


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()


# Global settings instance
settings = get_settings()
