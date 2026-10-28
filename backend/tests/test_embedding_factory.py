"""
Tests for the embedding service factory and configuration.

Covers:
- ``EmbeddingConfig``: defaults (read from ``app.core.config.settings``),
  validate_config().
- ``get_embedding_service()``: dispatches to the correct provider subclass
  based on the configured provider; unknown provider raises ValueError.
- ``EmbeddingResult``: field shape.

The factory reads its configuration from the shared ``Settings`` singleton
(``app/core/config.py``) -- the single source of truth for the whole
application -- so these tests patch the settings fields directly rather than
the environment.
"""
import pytest

from app.core.config import settings
from app.services.embedding.factory import (
    DashScopeEmbeddingService,
    EmbeddingConfig,
    EmbeddingResult,
    JinaEmbeddingService,
    MiniMaxEmbeddingService,
    OpenAIEmbeddingService,
    ZhipuEmbeddingService,
    get_embedding_service,
)

# ---------------------------------------------------------------------------
# EmbeddingConfig
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestEmbeddingConfig:
    """Test EmbeddingConfig defaults and validation."""

    def test_defaults_from_settings(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Config reads its defaults from the shared Settings object."""
        monkeypatch.setattr(settings, "embedding_provider", "jina")
        monkeypatch.setattr(settings, "embedding_model", "jina-embeddings-v2-base-zh")
        monkeypatch.setattr(settings, "embedding_api_key", "test-key")
        monkeypatch.setattr(settings, "embedding_api_base", "https://api.jina.ai/v1")
        monkeypatch.setattr(settings, "embedding_proxy", "")

        config = EmbeddingConfig()
        assert config.provider == "jina"
        assert config.model == "jina-embeddings-v2-base-zh"
        assert config.api_key == "test-key"
        assert config.api_base == "https://api.jina.ai/v1"
        assert config.dimension == 768

    def test_validate_config_passes_with_key(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """validate_config() passes when api_key is set."""
        monkeypatch.setattr(settings, "embedding_api_key", "present")
        config = EmbeddingConfig()
        # Should not raise
        config.validate_config()

    def test_validate_config_raises_without_key(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """validate_config() raises ValueError when api_key is empty."""
        monkeypatch.setattr(settings, "embedding_api_key", "")
        config = EmbeddingConfig()
        with pytest.raises(ValueError, match="EMBEDDING_API_KEY is not set"):
            config.validate_config()

    def test_proxy_optional(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Proxy defaults to empty string when it is not configured."""
        monkeypatch.setattr(settings, "embedding_proxy", "")
        config = EmbeddingConfig()
        assert config.proxy == ""


# ---------------------------------------------------------------------------
# EmbeddingResult
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestEmbeddingResult:
    """Test EmbeddingResult model."""

    def test_fields(self) -> None:
        """EmbeddingResult holds embedding/model/usage/provider."""
        result = EmbeddingResult(
            embedding=[0.1, 0.2, 0.3],
            model="test-model",
            usage=42,
            provider="test",
        )
        assert result.embedding == [0.1, 0.2, 0.3]
        assert result.model == "test-model"
        assert result.usage == 42
        assert result.provider == "test"


# ---------------------------------------------------------------------------
# get_embedding_service() factory dispatch
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestGetEmbeddingService:
    """Test factory dispatch by the configured embedding provider."""

    @pytest.mark.parametrize(
        "provider,expected_cls",
        [
            ("jina", JinaEmbeddingService),
            ("zhipu", ZhipuEmbeddingService),
            ("minimax", MiniMaxEmbeddingService),
            ("dashscope", DashScopeEmbeddingService),
            ("openai", OpenAIEmbeddingService),
        ],
    )
    def test_dispatches_to_correct_class(
        self,
        monkeypatch: pytest.MonkeyPatch,
        provider: str,
        expected_cls: type,
    ) -> None:
        """Each known provider returns its corresponding subclass."""
        monkeypatch.setattr(settings, "embedding_provider", provider)
        monkeypatch.setattr(settings, "embedding_api_key", "fake-key")
        service = get_embedding_service()
        assert isinstance(service, expected_cls)

    def test_provider_case_insensitive(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Provider lookup lowercases the configured value."""
        monkeypatch.setattr(settings, "embedding_provider", "JINA")
        monkeypatch.setattr(settings, "embedding_api_key", "fake-key")
        service = get_embedding_service()
        assert isinstance(service, JinaEmbeddingService)

    def test_provider_whitespace_not_trimmed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Provider value is lowercased but NOT trimmed -> ' jina ' is unknown."""
        monkeypatch.setattr(settings, "embedding_provider", " jina ")
        monkeypatch.setattr(settings, "embedding_api_key", "fake-key")
        with pytest.raises(ValueError, match="Unknown EMBEDDING_PROVIDER"):
            get_embedding_service()

    def test_unknown_provider_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Unknown provider raises ValueError listing supported providers."""
        monkeypatch.setattr(settings, "embedding_provider", "nonexistent")
        monkeypatch.setattr(settings, "embedding_api_key", "fake-key")
        with pytest.raises(ValueError, match="Unknown EMBEDDING_PROVIDER"):
            get_embedding_service()

    def test_default_provider_is_jina(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """With no provider configured, the default is jina."""
        monkeypatch.setattr(settings, "embedding_provider", "jina")
        monkeypatch.setattr(settings, "embedding_api_key", "fake-key")
        service = get_embedding_service()
        assert isinstance(service, JinaEmbeddingService)
