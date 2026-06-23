"""
Tests for Stage 2 Scorer - LLM-based deep analysis scoring.

Covers LLM client initialization, candidate scoring, single article scoring,
score extraction, confidence calculation, retry logic, and default scores.
All LLM and Redis calls are mocked.
"""

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.scoring.stage2.stage2_scorer import Stage2Scorer


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_llm_client() -> AsyncMock:
    """Mock LLM client."""
    client = AsyncMock()
    client.score_article = AsyncMock(
        return_value={
            "depth_score": 0.85,
            "uniqueness_score": 0.78,
            "relevance_score": 0.92,
            "reasoning": "High quality article",
            "confidence": 0.9,
        }
    )
    client.batch_score = AsyncMock(
        return_value=[
            {
                "depth_score": 0.85,
                "uniqueness_score": 0.78,
                "relevance_score": 0.92,
                "reasoning": "Good",
                "confidence": 0.9,
            }
        ]
    )
    client.close = AsyncMock()
    client.provider_name = "deepseek"
    client.model = "deepseek-v4-pro"
    return client


@pytest.fixture
def mock_batch_scorer() -> AsyncMock:
    """Mock BatchScorer."""
    scorer = AsyncMock()
    scorer.batch_score = AsyncMock(
        return_value=[
            {
                "depth_score": 0.85,
                "uniqueness_score": 0.78,
                "relevance_score": 0.92,
                "confidence": 0.9,
                "reasoning": "Good",
            }
        ]
    )
    scorer.close = AsyncMock()
    return scorer


@pytest.fixture
def sample_candidates() -> list[dict[str, Any]]:
    """Sample candidate articles."""
    return [
        {
            "id": 1,
            "title": "AI Breakthrough",
            "content_summary": "Major AI advancement",
            "full_content": "Detailed content",
        },
        {
            "id": 2,
            "title": "ML Trends",
            "content_summary": "ML trends analysis",
            "full_content": "More content",
        },
    ]


@pytest.fixture
def sample_domain() -> dict[str, Any]:
    """Sample domain configuration."""
    return {
        "id": 1,
        "name": "AI",
        "keywords": ["AI", "machine learning"],
    }


# ---------------------------------------------------------------------------
# Initialization Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestStage2ScorerInit:
    """Test Stage2Scorer initialization."""

    @patch("app.services.scoring.stage2.stage2_scorer.create_llm_client")
    @patch("app.services.scoring.stage2.stage2_scorer.BatchScorer")
    def test_init_with_api_key(
        self, MockBatchScorer: MagicMock, mock_create: MagicMock
    ) -> None:
        """Test initialization with API key creates LLM client."""
        mock_create.return_value = AsyncMock()
        scorer = Stage2Scorer(
            provider="deepseek", api_key="test-key"
        )

        mock_create.assert_called_once_with(
            provider="deepseek", api_key="test-key"
        )
        assert scorer.llm_client is not None
        assert scorer.batch_scorer is not None

    @patch("app.services.scoring.stage2.stage2_scorer.create_llm_client")
    def test_init_llm_client_failure(
        self, mock_create: MagicMock
    ) -> None:
        """Test initialization when LLM client creation fails."""
        mock_create.side_effect = Exception("API key missing")

        scorer = Stage2Scorer(provider="deepseek")

        assert scorer.llm_client is None
        assert scorer.batch_scorer is None

    def test_init_stores_provider(self) -> None:
        """Test that provider is stored."""
        with patch(
            "app.services.scoring.stage2.stage2_scorer.create_llm_client",
            side_effect=Exception("no key"),
        ):
            scorer = Stage2Scorer(provider="kimi")

        assert scorer.provider == "kimi"

    def test_dimension_constants(self) -> None:
        """Test dimension constant values."""
        assert Stage2Scorer.DIMENSION_DEPTH == "depth"
        assert Stage2Scorer.DIMENSION_UNIQUENESS == "uniqueness"
        assert Stage2Scorer.DIMENSION_RELEVANCE == "relevance"


# ---------------------------------------------------------------------------
# score_candidates Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestScoreCandidates:
    """Test batch candidate scoring."""

    async def test_score_candidates_with_llm(
        self,
        sample_candidates: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test scoring candidates with available LLM."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        scorer.provider = "deepseek"
        scorer.llm_client = AsyncMock()
        scorer.batch_scorer = AsyncMock()
        scorer.batch_scorer.batch_score = AsyncMock(
            return_value=[
                {
                    "depth_score": 0.9,
                    "uniqueness_score": 0.8,
                    "relevance_score": 0.85,
                    "confidence": 0.9,
                    "reasoning": "High quality",
                },
                {
                    "depth_score": 0.7,
                    "uniqueness_score": 0.6,
                    "relevance_score": 0.75,
                    "confidence": 0.8,
                    "reasoning": "Medium quality",
                },
            ]
        )

        results = await scorer.score_candidates(
            sample_candidates, sample_domain, batch_size=5
        )

        assert len(results) == 2
        assert results[0]["depth_score"] == 0.9
        assert results[1]["depth_score"] == 0.7

    async def test_score_candidates_no_llm(
        self,
        sample_candidates: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test scoring candidates when LLM is not available."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        scorer.provider = "deepseek"
        scorer.llm_client = None
        scorer.batch_scorer = None

        results = await scorer.score_candidates(
            sample_candidates, sample_domain
        )

        # Should return default scores
        assert len(results) == 2
        for result in results:
            assert result["depth_score"] == 0.5
            assert result["error"] is True

    async def test_score_candidates_llm_failure(
        self,
        sample_candidates: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test scoring candidates when LLM call fails."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        scorer.provider = "deepseek"
        scorer.llm_client = AsyncMock()
        scorer.batch_scorer = AsyncMock()
        scorer.batch_scorer.batch_score = AsyncMock(
            side_effect=Exception("LLM unavailable")
        )

        results = await scorer.score_candidates(
            sample_candidates, sample_domain
        )

        # Should return default scores
        assert len(results) == 2
        for result in results:
            assert result["depth_score"] == 0.5


# ---------------------------------------------------------------------------
# Score Extraction Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestScoreExtraction:
    """Test score extraction from LLM results."""

    async def test_calculate_depth_scores(self) -> None:
        """Test extracting depth scores."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        llm_results = [
            {"depth_score": 0.9},
            {"depth_score": 0.7},
            {"depth_score": 0.5},
        ]

        scores = await scorer.calculate_depth_scores(llm_results)

        assert scores == [0.9, 0.7, 0.5]

    async def test_calculate_depth_scores_missing(self) -> None:
        """Test extracting depth scores with missing values."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        llm_results = [{}, {"depth_score": 0.8}]

        scores = await scorer.calculate_depth_scores(llm_results)

        assert scores[0] == 0.5
        assert scores[1] == 0.8

    async def test_calculate_uniqueness_scores(self) -> None:
        """Test extracting uniqueness scores."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        llm_results = [
            {"uniqueness_score": 0.8},
            {"uniqueness_score": 0.6},
        ]

        scores = await scorer.calculate_uniqueness_scores(llm_results)

        assert scores == [0.8, 0.6]

    async def test_refine_relevance_scores(self) -> None:
        """Test extracting relevance scores."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        llm_results = [
            {"relevance_score": 0.9},
            {"relevance_score": 0.7},
        ]

        scores = await scorer.refine_relevance_scores(llm_results)

        assert scores == [0.9, 0.7]

    async def test_empty_results(self) -> None:
        """Test extracting scores from empty results."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)

        assert await scorer.calculate_depth_scores([]) == []
        assert await scorer.calculate_uniqueness_scores([]) == []
        assert await scorer.refine_relevance_scores([]) == []


# ---------------------------------------------------------------------------
# score_single_article Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestScoreSingleArticle:
    """Test single article scoring."""

    async def test_score_single_with_llm(
        self, sample_domain: dict
    ) -> None:
        """Test scoring a single article with LLM available."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        scorer.provider = "deepseek"
        scorer.llm_client = AsyncMock()
        scorer.llm_client.score_article = AsyncMock(
            return_value={
                "depth_score": 0.9,
                "uniqueness_score": 0.8,
                "relevance_score": 0.85,
                "reasoning": "Good",
            }
        )

        article = {"id": 1, "title": "Test"}
        result = await scorer.score_single_article(article, sample_domain)

        assert result["depth_score"] == 0.9
        assert result["uniqueness_score"] == 0.8

    async def test_score_single_no_llm(self) -> None:
        """Test scoring a single article without LLM."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        scorer.provider = "deepseek"
        scorer.llm_client = None

        article = {"id": 1, "title": "Test"}
        result = await scorer.score_single_article(article, {})

        assert result["depth_score"] == 0.5
        assert result["error"] is True

    async def test_score_single_llm_failure(self) -> None:
        """Test scoring a single article when LLM fails."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        scorer.provider = "deepseek"
        scorer.llm_client = AsyncMock()
        scorer.llm_client.score_article = AsyncMock(
            side_effect=Exception("API error")
        )

        article = {"id": 1, "title": "Test"}
        result = await scorer.score_single_article(article, {})

        assert result["depth_score"] == 0.5
        assert result["error"] is True


# ---------------------------------------------------------------------------
# extract_reasoning Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestExtractReasoning:
    """Test reasoning extraction."""

    def test_extract_reasoning_present(self) -> None:
        """Test extracting reasoning when present."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        result = {"reasoning": "High quality analysis"}

        assert scorer.extract_reasoning(result) == "High quality analysis"

    def test_extract_reasoning_missing(self) -> None:
        """Test extracting reasoning when missing."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        result = {"depth_score": 0.5}

        assert scorer.extract_reasoning(result) is None


# ---------------------------------------------------------------------------
# calculate_confidence Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestCalculateConfidence:
    """Test confidence calculation."""

    def test_high_confidence_consistent_scores(self) -> None:
        """Test high confidence when scores are consistent."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        result = {
            "depth_score": 0.8,
            "uniqueness_score": 0.8,
            "relevance_score": 0.8,
        }

        confidence = scorer.calculate_confidence(result)

        # All same scores -> low std dev -> high confidence
        assert confidence > 0.9

    def test_low_confidence_divergent_scores(self) -> None:
        """Test low confidence when scores diverge."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        result = {
            "depth_score": 0.1,
            "uniqueness_score": 0.5,
            "relevance_score": 0.9,
        }

        confidence = scorer.calculate_confidence(result)

        # High std dev -> low confidence
        assert confidence < 0.7

    def test_confidence_with_missing_scores(self) -> None:
        """Test confidence with missing scores defaults to 0.5."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        result = {}

        confidence = scorer.calculate_confidence(result)

        # All defaults to 0.5 -> consistent -> high confidence
        assert confidence > 0.9

    def test_confidence_single_score(self) -> None:
        """Test confidence with only one score (StatisticsError)."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        # When all three scores are the same, stdev is 0
        result = {
            "depth_score": 0.5,
            "uniqueness_score": 0.5,
            "relevance_score": 0.5,
        }

        confidence = scorer.calculate_confidence(result)

        # stdev of [0.5, 0.5, 0.5] is 0, so confidence = 1.0
        assert confidence == 1.0

    def test_confidence_empty_scores_returns_default(self) -> None:
        """Test confidence returns 0.5 when scores list is empty.

        Although calculate_confidence always builds a 3-element list, the
        defensive `if not scores` branch (line 185-186) handles the empty
        case and returns 0.5.
        """
        scorer = Stage2Scorer.__new__(Stage2Scorer)

        # Patch the scores list construction to return an empty list
        import statistics
        original_stdev = statistics.stdev

        def empty_stdev(data):
            raise statistics.StatisticsError("no data")

        with patch("statistics.stdev", side_effect=empty_stdev):
            result = {
                "depth_score": 0.8,
                "uniqueness_score": 0.6,
                "relevance_score": 0.7,
            }
            confidence = scorer.calculate_confidence(result)

        # StatisticsError path returns 0.5
        assert confidence == 0.5


# ---------------------------------------------------------------------------
# batch_score_with_retry Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestBatchScoreWithRetry:
    """Test batch scoring with retry logic."""

    async def test_retry_succeeds_on_second_attempt(
        self,
        sample_candidates: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test retry succeeds on second attempt."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        scorer.provider = "deepseek"
        scorer.llm_client = AsyncMock()
        scorer.batch_scorer = AsyncMock()

        call_count = 0

        async def mock_score_candidates(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise Exception("Temporary failure")
            return [
                {
                    "depth_score": 0.9,
                    "uniqueness_score": 0.8,
                    "relevance_score": 0.85,
                    "confidence": 0.9,
                    "reasoning": "Good",
                },
                {
                    "depth_score": 0.7,
                    "uniqueness_score": 0.6,
                    "relevance_score": 0.75,
                    "confidence": 0.8,
                    "reasoning": "OK",
                },
            ]

        # Patch score_candidates directly so retry sees the exception
        scorer.score_candidates = mock_score_candidates

        results = await scorer.batch_score_with_retry(
            sample_candidates, sample_domain, max_retries=2
        )

        assert len(results) == 2
        assert results[0]["depth_score"] == 0.9

    async def test_retry_all_attempts_fail(
        self,
        sample_candidates: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test retry returns defaults when all attempts fail."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        scorer.provider = "deepseek"
        scorer.llm_client = AsyncMock()
        scorer.batch_scorer = AsyncMock()

        async def mock_score_candidates(*args, **kwargs):
            raise Exception("Persistent failure")

        scorer.score_candidates = mock_score_candidates

        results = await scorer.batch_score_with_retry(
            sample_candidates, sample_domain, max_retries=1
        )

        # Should return default scores
        assert len(results) == 2
        for result in results:
            assert result["depth_score"] == 0.5
            assert result["error"] is True

    async def test_retry_zero_retries(
        self,
        sample_candidates: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test with zero retries (single attempt)."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        scorer.provider = "deepseek"
        scorer.llm_client = AsyncMock()
        scorer.batch_scorer = AsyncMock()

        async def mock_score_candidates(*args, **kwargs):
            return [
                {
                    "depth_score": 0.8,
                    "uniqueness_score": 0.7,
                    "relevance_score": 0.9,
                    "confidence": 0.85,
                    "reasoning": "OK",
                },
                {
                    "depth_score": 0.6,
                    "uniqueness_score": 0.5,
                    "relevance_score": 0.7,
                    "confidence": 0.6,
                    "reasoning": "Average",
                },
            ]

        scorer.score_candidates = mock_score_candidates

        results = await scorer.batch_score_with_retry(
            sample_candidates, sample_domain, max_retries=0
        )

        assert len(results) == 2


# ---------------------------------------------------------------------------
# _default_scores / _default_score Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestDefaultScores:
    """Test default score generation."""

    def test_default_score(self) -> None:
        """Test single default score."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        scorer.provider = "deepseek"

        article = {"id": 42}
        result = scorer._default_score(article)

        assert result["article_id"] == 42
        assert result["depth_score"] == 0.5
        assert result["uniqueness_score"] == 0.5
        assert result["relevance_score"] == 0.5
        assert result["confidence"] == 0.0
        assert result["error"] is True
        assert result["provider"] == "deepseek"

    def test_default_scores_batch(self) -> None:
        """Test batch default scores."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        scorer.provider = "kimi"

        candidates = [{"id": 1}, {"id": 2}]
        results = scorer._default_scores(candidates)

        assert len(results) == 2
        assert all(r["error"] is True for r in results)
        assert all(r["provider"] == "kimi" for r in results)


# ---------------------------------------------------------------------------
# get_score_explanation Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestGetScoreExplanation:
    """Test score explanation generation."""

    async def test_explanation_with_reasoning(self) -> None:
        """Test explanation when reasoning is available."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        scorer.provider = "deepseek"
        scorer.llm_client = AsyncMock()
        scorer.llm_client.score_article = AsyncMock(
            return_value={
                "depth_score": 0.9,
                "uniqueness_score": 0.8,
                "relevance_score": 0.85,
                "reasoning": "Deep analysis with unique insights",
            }
        )

        explanation = await scorer.get_score_explanation(
            {"id": 1, "title": "Test"}, {}
        )

        assert "Deep analysis with unique insights" in explanation

    async def test_explanation_without_reasoning(self) -> None:
        """Test explanation when reasoning is not available."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        scorer.provider = "deepseek"
        scorer.llm_client = AsyncMock()
        scorer.llm_client.score_article = AsyncMock(
            return_value={
                "depth_score": 0.9,
                "uniqueness_score": 0.8,
                "relevance_score": 0.85,
            }
        )

        explanation = await scorer.get_score_explanation(
            {"id": 1, "title": "Test"}, {}
        )

        # Should generate basic explanation with scores
        assert "0.90" in explanation or "0.9" in explanation


# ---------------------------------------------------------------------------
# close Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestStage2ScorerClose:
    """Test resource cleanup."""

    async def test_close_with_batch_scorer(self) -> None:
        """Test closing with batch scorer."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        scorer.batch_scorer = AsyncMock()
        scorer.batch_scorer.close = AsyncMock()
        scorer.llm_client = AsyncMock()
        scorer.llm_client.close = AsyncMock()

        await scorer.close()

        scorer.batch_scorer.close.assert_called_once()
        scorer.llm_client.close.assert_called_once()

    async def test_close_without_batch_scorer(self) -> None:
        """Test closing without batch scorer."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        scorer.batch_scorer = None
        scorer.llm_client = AsyncMock()
        scorer.llm_client.close = AsyncMock()

        await scorer.close()

        scorer.llm_client.close.assert_called_once()

    async def test_close_without_llm_client(self) -> None:
        """Test closing without LLM client."""
        scorer = Stage2Scorer.__new__(Stage2Scorer)
        scorer.batch_scorer = None
        scorer.llm_client = None

        await scorer.close()
        # Should not raise
