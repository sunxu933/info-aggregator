"""
Configuration tests.
"""

import pytest

from app.core.config import Settings, get_settings


@pytest.mark.unit
class TestSettings:
    """Test Settings configuration."""

    def test_default_settings(self) -> None:
        """Test default settings values."""
        settings = Settings()
        assert settings.app_name == "info-aggregator"
        assert settings.api_host == "0.0.0.0"
        assert settings.api_port == 8000
        assert settings.app_env in ("development", "testing", "production")

    def test_get_settings_cached(self) -> None:
        """Test get_settings returns cached instance."""
        settings1 = get_settings()
        settings2 = get_settings()
        assert settings1 is settings2

    def test_database_url_validation(self) -> None:
        """Test database URL is properly formatted."""
        settings = Settings()
        assert "postgresql" in settings.database_url or "sqlite" in settings.database_url

    def test_redis_url_validation(self) -> None:
        """Test Redis URL is properly formatted."""
        settings = Settings()
        assert "redis" in settings.redis_url

    def test_cors_origins_parsing(self) -> None:
        """Test CORS origins can be parsed from string."""
        settings = Settings(cors_origins='["http://localhost:3000"]')
        assert isinstance(settings.cors_origins, list)
        assert "http://localhost:3000" in settings.cors_origins
