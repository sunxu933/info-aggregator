"""
Tests for the embedding service factory and configuration.

Covers:
- ``EmbeddingConfig``: defaults (read from env), validate_config().
- ``get_embedding_service()``: dispatches to the correct provider subclass
  based on ``EMBEDDING_PROVIDER`` env var; unknown provider raises ValueError.
- ``EmbeddingResult``: field shape.

The factory reads env vars at construction time, so these tests use
monkeypatch to set ``EMBEDDING_*`` vars deterministically (no real API keys).
"""
import pytest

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

    def test_defaults_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Config reads defaults from EMBEDDING_* env vars."""
        monkeypatch.setenv("EMBEDDING_PROVIDER", "jina")
        monkeypatch.setenv("EMBEDDING_MODEL", "jina-embeddings-v2-base-zh")
        monkeypatch.setenv("EMBEDDING_API_KEY", "test-key")
        monkeypatch.setenv("EMBEDDING_API_BASE", "https://api.jina.ai/v1")
        monkeypatch.setenv("EMBEDDING_PROXY", "")

        config = EmbeddingConfig()
        assert config.provider == "jina"
        assert config.model == "jina-embeddings-v2-base-zh"
        assert config.api_key == "test-key"
        assert config.api_base == "https://api.jina.ai/v1"
        assert config.dimension == 768

    def test_validate_config_passes_with_key(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """validate_config() passes when api_key is set."""
        monkeypatch.setenv("EMBEDDING_API_KEY", "present")
        config = EmbeddingConfig()
        # Should not raise
        config.validate_config()

    def test_validate_config_raises_without_key(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """validate_config() raises ValueError when api_key is empty."""
        monkeypatch.setenv("EMBEDDING_API_KEY", "")
        config = EmbeddingConfig()
        with pytest.raises(ValueError, match="EMBEDDING_API_KEY is not set"):
            config.validate_config()

    def test_proxy_optional(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Proxy defaults to empty string when EMBEDDING_PROXY unset."""
        monkeypatch.delenv("EMBEDDING_PROXY", raising=False)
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
    """Test factory dispatch by EMBEDDING_PROVIDER."""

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
        monkeypatch.setenv("EMBEDDING_PROVIDER", provider)
        monkeypatch.setenv("EMBEDDING_API_KEY", "fake-key")
        service = get_embedding_service()
        assert isinstance(service, expected_cls)

    def test_provider_case_insensitive(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Provider lookup lowercases the env value."""
        monkeypatch.setenv("EMBEDDING_PROVIDER", "JINA")
        monkeypatch.setenv("EMBEDDING_API_KEY", "fake-key")
        service = get_embedding_service()
        assert isinstance(service, JinaEmbeddingService)

    def test_provider_whitespace_not_trimmed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Provider value is lowercased but NOT trimmed -> ' jina ' is unknown."""
        monkeypatch.setenv("EMBEDDING_PROVIDER", " jina ")
        monkeypatch.setenv("EMBEDDING_API_KEY", "fake-key")
        with pytest.raises(ValueError, match="Unknown EMBEDDING_PROVIDER"):
            get_embedding_service()

    def test_unknown_provider_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Unknown provider raises ValueError listing supported providers."""
        monkeypatch.setenv("EMBEDDING_PROVIDER", "nonexistent")
        monkeypatch.setenv("EMBEDDING_API_KEY", "fake-key")
        with pytest.raises(ValueError, match="Unknown EMBEDDING_PROVIDER"):
            get_embedding_service()

    def test_default_provider_is_jina(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """When EMBEDDING_PROVIDER unset, defaults to jina."""
        monkeypatch.delenv("EMBEDDING_PROVIDER", raising=False)
        monkeypatch.setenv("EMBEDDING_API_KEY", "fake-key")
        service = get_embedding_service()
        assert isinstance(service, JinaEmbeddingService)
