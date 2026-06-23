"""
Tests for app.services.quality_scorer.base module.

Covers LLMClientConfig, ScoringResult, LLMClient abstract class,
LLMError and its subclasses, and _prepare_article_prompt.
"""

from typing import Any
from unittest.mock import AsyncMock

import pytest

from app.services.quality_scorer.base import (
    AuthenticationError,
    InvalidRequestError,
    LLMClient,
    LLMClientConfig,
    LLMError,
    RateLimitError,
    ScoringResult,
)


# Concrete implementation of the abstract LLMClient for testing
class MockLLMClient(LLMClient):
    """Concrete LLMClient for testing purposes."""

    async def score_article(
        self,
        title: str,
        content: str,
        domain_context: str,
        metadata: dict[str, Any] | None = None,
    ) -> ScoringResult:
        return ScoringResult(
            relevance_score=0.8,
            relevance_confidence=0.9,
            timeliness_score=0.7,
            timeliness_confidence=0.8,
            importance_score=0.6,
            importance_confidence=0.7,
            raw_score=0.7,
            raw_confidence=0.8,
            reasoning="Test reasoning",
            model_used=self.model,
            tokens_used=100,
        )

    async def batch_score(
        self,
        articles: list[dict[str, Any]],
        domain_context: str,
    ) -> list[ScoringResult]:
        return [
            ScoringResult(
                relevance_score=0.5,
                relevance_confidence=0.6,
                timeliness_score=0.5,
                timeliness_confidence=0.6,
                importance_score=0.5,
                importance_confidence=0.6,
                raw_score=0.5,
                raw_confidence=0.6,
                reasoning="Batch reasoning",
                model_used=self.model,
                tokens_used=50,
            )
            for _ in articles
        ]


@pytest.mark.unit
class TestLLMClientConfig:
    """Tests for LLMClientConfig dataclass."""

    def test_default_values(self) -> None:
        """Test default configuration values."""
        config = LLMClientConfig(model="gpt-4")

        assert config.model == "gpt-4"
        assert config.temperature == 0.7
        assert config.max_tokens == 4096
        assert config.timeout == 30
        assert config.max_retries == 3
        assert config.api_key == ""
        assert config.api_base == ""

    def test_custom_values(self) -> None:
        """Test custom configuration values."""
        config = LLMClientConfig(
            model="claude-3-opus",
            temperature=0.3,
            max_tokens=2048,
            timeout=60,
            max_retries=5,
            api_key="sk-test",
            api_base="https://api.example.com",
        )

        assert config.model == "claude-3-opus"
        assert config.temperature == 0.3
        assert config.max_tokens == 2048
        assert config.timeout == 60
        assert config.max_retries == 5
        assert config.api_key == "sk-test"
        assert config.api_base == "https://api.example.com"

    def test_frozen_dataclass(self) -> None:
        """Test LLMClientConfig is immutable."""
        import dataclasses

        config = LLMClientConfig(model="gpt-4")
        with pytest.raises(dataclasses.FrozenInstanceError):
            config.model = "other"

    def test_with_overrides_single_field(self) -> None:
        """Test withOverrides creates new config with one field changed."""
        config = LLMClientConfig(model="gpt-4", temperature=0.7)
        new_config = config.withOverrides(temperature=0.2)

        assert new_config.temperature == 0.2
        assert new_config.model == "gpt-4"
        # Original unchanged
        assert config.temperature == 0.7

    def test_with_overrides_multiple_fields(self) -> None:
        """Test withOverrides creates new config with multiple fields changed."""
        config = LLMClientConfig(model="gpt-4")
        new_config = config.withOverrides(
            temperature=0.1,
            max_tokens=1024,
            api_key="new-key",
        )

        assert new_config.temperature == 0.1
        assert new_config.max_tokens == 1024
        assert new_config.api_key == "new-key"
        assert new_config.model == "gpt-4"

    def test_with_overrides_returns_new_instance(self) -> None:
        """Test withOverrides returns a new object, not the same one."""
        config = LLMClientConfig(model="gpt-4")
        new_config = config.withOverrides(temperature=0.5)

        assert new_config is not config


@pytest.mark.unit
class TestScoringResult:
    """Tests for ScoringResult dataclass."""

    def _make_result(self, **kwargs) -> ScoringResult:
        """Create a ScoringResult with defaults overridden by kwargs."""
        defaults = {
            "relevance_score": 0.8,
            "relevance_confidence": 0.9,
            "timeliness_score": 0.7,
            "timeliness_confidence": 0.8,
            "importance_score": 0.6,
            "importance_confidence": 0.7,
            "raw_score": 0.7,
            "raw_confidence": 0.8,
            "reasoning": "Test reasoning",
            "model_used": "gpt-4",
        }
        defaults.update(kwargs)
        return ScoringResult(**defaults)

    def test_construction_with_all_fields(self) -> None:
        """Test construction with all required fields."""
        result = self._make_result()

        assert result.relevance_score == 0.8
        assert result.relevance_confidence == 0.9
        assert result.timeliness_score == 0.7
        assert result.timeliness_confidence == 0.8
        assert result.importance_score == 0.6
        assert result.importance_confidence == 0.7
        assert result.raw_score == 0.7
        assert result.raw_confidence == 0.8
        assert result.reasoning == "Test reasoning"
        assert result.model_used == "gpt-4"
        assert result.tokens_used == 0

    def test_default_tokens_used(self) -> None:
        """Test default tokens_used is 0."""
        result = self._make_result()

        assert result.tokens_used == 0

    def test_custom_tokens_used(self) -> None:
        """Test custom tokens_used value."""
        result = self._make_result(tokens_used=500)

        assert result.tokens_used == 500

    def test_frozen_dataclass(self) -> None:
        """Test ScoringResult is immutable."""
        import dataclasses

        result = self._make_result()
        with pytest.raises(dataclasses.FrozenInstanceError):
            result.relevance_score = 0.5


@pytest.mark.unit
class TestLLMClient:
    """Tests for LLMClient abstract class and concrete mock implementation."""

    def test_init_stores_config(self) -> None:
        """Test __init__ stores configuration properly."""
        config = LLMClientConfig(model="test-model", temperature=0.5, max_tokens=1024, timeout=60, max_retries=2)
        client = MockLLMClient(config)

        assert client.config is config
        assert client.model == "test-model"
        assert client.temperature == 0.5
        assert client.max_tokens == 1024

    def test_config_property(self) -> None:
        """Test config property returns the stored config."""
        config = LLMClientConfig(model="gpt-4")
        client = MockLLMClient(config)

        assert client.config is config

    def test_model_property(self) -> None:
        """Test model property returns model name."""
        config = LLMClientConfig(model="claude-3")
        client = MockLLMClient(config)

        assert client.model == "claude-3"

    def test_temperature_property(self) -> None:
        """Test temperature property returns temperature."""
        config = LLMClientConfig(model="gpt-4", temperature=0.3)
        client = MockLLMClient(config)

        assert client.temperature == 0.3

    def test_max_tokens_property(self) -> None:
        """Test max_tokens property returns max_tokens."""
        config = LLMClientConfig(model="gpt-4", max_tokens=8192)
        client = MockLLMClient(config)

        assert client.max_tokens == 8192

    @pytest.mark.asyncio
    async def test_score_article(self) -> None:
        """Test score_article returns ScoringResult."""
        config = LLMClientConfig(model="test-model")
        client = MockLLMClient(config)

        result = await client.score_article(
            title="Test Article",
            content="Article content here",
            domain_context="Technology",
        )

        assert isinstance(result, ScoringResult)
        assert result.model_used == "test-model"
        assert result.relevance_score == 0.8
        assert result.tokens_used == 100

    @pytest.mark.asyncio
    async def test_score_article_with_metadata(self) -> None:
        """Test score_article with optional metadata."""
        config = LLMClientConfig(model="test-model")
        client = MockLLMClient(config)

        result = await client.score_article(
            title="Test",
            content="Content",
            domain_context="Tech",
            metadata={"author": "Jane"},
        )

        assert isinstance(result, ScoringResult)

    @pytest.mark.asyncio
    async def test_batch_score(self) -> None:
        """Test batch_score returns list of ScoringResults."""
        config = LLMClientConfig(model="test-model")
        client = MockLLMClient(config)

        articles = [
            {"title": "Article 1", "content": "Content 1"},
            {"title": "Article 2", "content": "Content 2"},
            {"title": "Article 3", "content": "Content 3"},
        ]

        results = await client.batch_score(articles, domain_context="Tech")

        assert len(results) == 3
        assert all(isinstance(r, ScoringResult) for r in results)
        assert all(r.model_used == "test-model" for r in results)

    @pytest.mark.asyncio
    async def test_batch_score_empty_list(self) -> None:
        """Test batch_score with empty list returns empty list."""
        config = LLMClientConfig(model="test-model")
        client = MockLLMClient(config)

        results = await client.batch_score([], domain_context="Tech")

        assert results == []

    @pytest.mark.asyncio
    async def test_health_check_default_returns_true(self) -> None:
        """Test default health_check returns True."""
        config = LLMClientConfig(model="test-model")
        client = MockLLMClient(config)

        result = await client.health_check()

        assert result is True

    def test_prepare_article_prompt(self) -> None:
        """Test _prepare_article_prompt formats prompt correctly."""
        config = LLMClientConfig(model="test-model")
        client = MockLLMClient(config)

        prompt = client._prepare_article_prompt(
            title="Test Article",
            content="Article body text",
            domain_context="Artificial Intelligence",
        )

        assert "Artificial Intelligence" in prompt
        assert "Test Article" in prompt
        assert "Article body text" in prompt
        assert "Relevance" in prompt
        assert "Timeliness" in prompt
        assert "Importance" in prompt

    def test_prepare_article_prompt_contains_domain_context(self) -> None:
        """Test prompt contains the domain context section."""
        config = LLMClientConfig(model="test-model")
        client = MockLLMClient(config)

        prompt = client._prepare_article_prompt(
            title="Title",
            content="Content",
            domain_context="My Domain",
        )

        assert "Domain Context:" in prompt
        assert "My Domain" in prompt

    def test_prepare_article_prompt_contains_article_section(self) -> None:
        """Test prompt contains article title and content sections."""
        config = LLMClientConfig(model="test-model")
        client = MockLLMClient(config)

        prompt = client._prepare_article_prompt(
            title="My Title",
            content="My Content",
            domain_context="Domain",
        )

        assert "Title: My Title" in prompt
        assert "My Content" in prompt

    def test_cannot_instantiate_abstract_class(self) -> None:
        """Test LLMClient cannot be directly instantiated."""
        config = LLMClientConfig(model="test-model")

        with pytest.raises(TypeError):
            LLMClient(config)  # type: ignore


@pytest.mark.unit
class TestLLMError:
    """Tests for LLMError exception class."""

    def test_error_without_provider(self) -> None:
        """Test error message without provider."""
        error = LLMError("Something went wrong")

        assert str(error) == "Something went wrong"
        assert error.provider is None

    def test_error_with_provider(self) -> None:
        """Test error message with provider is prefixed."""
        error = LLMError("Something went wrong", provider="OpenAI")

        assert "OpenAI" in str(error)
        assert "Something went wrong" in str(error)
        assert error.provider == "OpenAI"

    def test_error_is_exception(self) -> None:
        """Test LLMError is an Exception subclass."""
        error = LLMError("test")
        assert isinstance(error, Exception)

    def test_can_be_raised_and_caught(self) -> None:
        """Test LLMError can be raised and caught."""
        with pytest.raises(LLMError, match="test error"):
            raise LLMError("test error")

    def test_can_be_caught_as_exception(self) -> None:
        """Test LLMError can be caught as generic Exception."""
        with pytest.raises(Exception):
            raise LLMError("test")


@pytest.mark.unit
class TestRateLimitError:
    """Tests for RateLimitError exception class."""

    def test_is_llm_error_subclass(self) -> None:
        """Test RateLimitError is an LLMError subclass."""
        error = RateLimitError("Rate limited")
        assert isinstance(error, LLMError)

    def test_message_propagation(self) -> None:
        """Test message propagates to parent."""
        error = RateLimitError("Too many requests", provider="OpenAI")
        assert "Too many requests" in str(error)
        assert "OpenAI" in str(error)

    def test_can_be_caught_as_llm_error(self) -> None:
        """Test RateLimitError can be caught as LLMError."""
        with pytest.raises(LLMError):
            raise RateLimitError("rate limited")


@pytest.mark.unit
class TestAuthenticationError:
    """Tests for AuthenticationError exception class."""

    def test_is_llm_error_subclass(self) -> None:
        """Test AuthenticationError is an LLMError subclass."""
        error = AuthenticationError("Invalid API key")
        assert isinstance(error, LLMError)

    def test_message_with_provider(self) -> None:
        """Test error message includes provider."""
        error = AuthenticationError("Invalid key", provider="DeepSeek")
        assert "DeepSeek" in str(error)
        assert "Invalid key" in str(error)

    def test_can_be_caught_as_llm_error(self) -> None:
        """Test AuthenticationError can be caught as LLMError."""
        with pytest.raises(LLMError):
            raise AuthenticationError("auth failed")


@pytest.mark.unit
class TestInvalidRequestError:
    """Tests for InvalidRequestError exception class."""

    def test_is_llm_error_subclass(self) -> None:
        """Test InvalidRequestError is an LLMError subclass."""
        error = InvalidRequestError("Bad request")
        assert isinstance(error, LLMError)

    def test_message_with_provider(self) -> None:
        """Test error message includes provider."""
        error = InvalidRequestError("Bad format", provider="Kimi")
        assert "Kimi" in str(error)
        assert "Bad format" in str(error)

    def test_can_be_caught_as_llm_error(self) -> None:
        """Test InvalidRequestError can be caught as LLMError."""
        with pytest.raises(LLMError):
            raise InvalidRequestError("invalid")

    def test_error_hierarchy_distinct_types(self) -> None:
        """Test that error subclasses are distinct types."""
        rate_limit = RateLimitError("r")
        auth_error = AuthenticationError("a")
        invalid_req = InvalidRequestError("i")

        assert type(rate_limit) is not type(auth_error)
        assert type(auth_error) is not type(invalid_req)
        assert type(rate_limit) is not type(invalid_req)
