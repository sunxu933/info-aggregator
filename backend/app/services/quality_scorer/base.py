"""
Base LLM client for quality scoring.

Defines the abstract interface that all LLM clients must implement.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class LLMClientConfig:
    """
    Configuration for LLM clients.

    Attributes:
        model: Model identifier (e.g., "gpt-4", "claude-3-opus")
        temperature: Sampling temperature (0.0 - 2.0)
        max_tokens: Maximum tokens in response
        timeout: Request timeout in seconds
        max_retries: Maximum number of retry attempts
        api_key: API key for the service
        api_base: Base URL for API requests
    """

    model: str
    temperature: float = 0.7
    max_tokens: int = 4096
    timeout: int = 30
    max_retries: int = 3
    api_key: str = ""
    api_base: str = ""

    def withOverrides(self, **kwargs: Any) -> "LLMClientConfig":
        """Create a new config with overridden values."""
        return dataclasses.replace(self, **kwargs)


# Import dataclasses at module level for withOverrides
import dataclasses


@dataclass(frozen=True)
class ScoringResult:
    """
    Result of scoring an article.

    Attributes:
        relevance_score: Relevance to domain (0-1)
        relevance_confidence: Confidence in relevance score (0-1)
        timeliness_score: Timeliness/freshness score (0-1)
        timeliness_confidence: Confidence in timeliness score (0-1)
        importance_score: Importance/significance score (0-1)
        importance_confidence: Confidence in importance score (0-1)
        raw_score: Aggregated raw score (0-1)
        raw_confidence: Overall confidence (0-1)
        reasoning: Explanation for the scores
        model_used: Which model produced this result
        tokens_used: Tokens consumed for scoring
    """

    relevance_score: float
    relevance_confidence: float
    timeliness_score: float
    timeliness_confidence: float
    importance_score: float
    importance_confidence: float
    raw_score: float
    raw_confidence: float
    reasoning: str
    model_used: str
    tokens_used: int = 0


class LLMClient(ABC):
    """
    Abstract base class for LLM clients used in quality scoring.

    All clients must implement methods for scoring individual articles
    and batch scoring multiple articles.
    """

    def __init__(self, config: LLMClientConfig) -> None:
        """
        Initialize the LLM client.

        Args:
            config: Client configuration
        """
        self._config = config
        self._model = config.model
        self._temperature = config.temperature
        self._max_tokens = config.max_tokens
        self._timeout = config.timeout
        self._max_retries = config.max_retries

    @property
    def config(self) -> LLMClientConfig:
        """Get client configuration."""
        return self._config

    @property
    def model(self) -> str:
        """Get model identifier."""
        return self._model

    @property
    def temperature(self) -> float:
        """Get sampling temperature."""
        return self._temperature

    @property
    def max_tokens(self) -> int:
        """Get maximum tokens."""
        return self._max_tokens

    @abstractmethod
    async def score_article(
        self,
        title: str,
        content: str,
        domain_context: str,
        metadata: dict[str, Any] | None = None,
    ) -> ScoringResult:
        """
        Score a single article for quality.

        Args:
            title: Article title
            content: Article content
            domain_context: Context about the domain/topic
            metadata: Optional additional metadata

        Returns:
            ScoringResult with scores and confidence values

        Raises:
            LLMError: If scoring fails
        """
        pass

    @abstractmethod
    async def batch_score(
        self,
        articles: list[dict[str, Any]],
        domain_context: str,
    ) -> list[ScoringResult]:
        """
        Score multiple articles in batch.

        Args:
            articles: List of article dictionaries with keys:
                - title: Article title
                - content: Article content
                - metadata: Optional metadata per article
            domain_context: Context about the domain/topic

        Returns:
            List of ScoringResult objects, one per article

        Raises:
            LLMError: If batch scoring fails
        """
        pass

    async def health_check(self) -> bool:
        """
        Check if the LLM service is accessible.

        Returns:
            True if service is healthy
        """
        try:
            # Minimal health check - implementation can override
            return True
        except Exception:  # pragma: no cover - body only returns True, never raises
            return False

    def _prepare_article_prompt(
        self,
        title: str,
        content: str,
        domain_context: str,
    ) -> str:
        """
        Prepare the prompt for article scoring.

        Args:
            title: Article title
            content: Article content
            domain_context: Domain context

        Returns:
            Formatted prompt string
        """
        return f"""Domain Context:
{domain_context}

Article:
Title: {title}

Content:
{content}

Please score this article for:
1. Relevance to the domain (0-1)
2. Timeliness/freshness (0-1)
3. Importance/significance (0-1)

Provide scores with confidence levels and reasoning."""


class LLMError(Exception):
    """Base exception for LLM client errors."""

    def __init__(self, message: str, provider: str | None = None) -> None:
        """
        Initialize LLM error.

        Args:
            message: Error message
            provider: Optional provider name
        """
        self.provider = provider
        super().__init__(f"{provider}: {message}" if provider else message)


class RateLimitError(LLMError):
    """Exception raised when rate limit is exceeded."""

    pass


class AuthenticationError(LLMError):
    """Exception raised when authentication fails."""

    pass


class InvalidRequestError(LLMError):
    """Exception raised for invalid requests."""

    pass
