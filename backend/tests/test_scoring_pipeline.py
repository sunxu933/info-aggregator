"""
Tests for Scoring Pipeline - End-to-end article scoring workflow.

Covers the complete two-stage scoring process including stage 1 heuristic
scoring, candidate selection, stage 2 LLM analysis, score aggregation,
and ranking. All external dependencies are mocked.
"""

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.scoring.pipeline import ScoringPipeline, create_scoring_pipeline


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_redis() -> AsyncMock:
    """Mock Redis client."""
    redis = AsyncMock()
    redis.get = AsyncMock(return_value=None)
    redis.setex = AsyncMock()
    redis.delete = AsyncMock()
    redis.scan_iter = MagicMock(return_value=iter([]))
    return redis


@pytest.fixture
def mock_embedding_service() -> AsyncMock:
    """Mock embedding service."""
    service = AsyncMock()
    return service


@pytest.fixture
def sample_articles() -> list[dict[str, Any]]:
    """Sample articles for testing."""
    return [
        {
            "id": 1,
            "title": "AI Breakthrough in 2024",
            "content_summary": "Major AI advancement announced",
            "full_content": "Detailed content about AI breakthrough",
            "published_at": "2024-06-15T10:00:00Z",
        },
        {
            "id": 2,
            "title": "Machine Learning Trends",
            "content_summary": "ML trends analysis",
            "full_content": "Content about ML trends",
            "published_at": "2024-06-14T10:00:00Z",
        },
        {
            "id": 3,
            "title": "Old News Article",
            "content_summary": "Outdated article",
            "full_content": "Old content",
            "published_at": "2023-01-01T10:00:00Z",
        },
    ]


@pytest.fixture
def sample_domain() -> dict[str, Any]:
    """Sample domain configuration."""
    return {
        "id": 1,
        "name": "AI",
        "keywords": ["AI", "machine learning", "deep learning"],
    }


@pytest.fixture
def pipeline(mock_redis: AsyncMock, mock_embedding_service: AsyncMock) -> ScoringPipeline:
    """ScoringPipeline with mocked dependencies."""
    with patch(
        "app.services.scoring.pipeline.RelevanceScorer"
    ) as MockRelevance, patch(
        "app.services.scoring.pipeline.TimelinessScorer"
    ), patch(
        "app.services.scoring.pipeline.HeuristicScorer"
    ), patch(
        "app.services.scoring.pipeline.Stage2Scorer"
    ) as MockStage2, patch(
        "app.services.scoring.pipeline.ScoreAggregator"
    ), patch(
        "app.services.scoring.pipeline.Ranker"
    ), patch(
        "app.services.scoring.pipeline.ScoreCache"
    ):
        p = ScoringPipeline(
            redis_client=mock_redis,
            embedding_service=mock_embedding_service,
            llm_provider="deepseek",
            llm_api_key="test-key",
            candidate_count=10,
            top_n=5,
            min_stage1_score=0.3,
            batch_size=5,
        )
    return p


# ---------------------------------------------------------------------------
# Initialization Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestScoringPipelineInit:
    """Test ScoringPipeline initialization."""

    def test_default_config(self, mock_redis: AsyncMock) -> None:
        """Test pipeline with default configuration."""
        with patch("app.services.scoring.pipeline.RelevanceScorer"), patch(
            "app.services.scoring.pipeline.TimelinessScorer"
        ), patch("app.services.scoring.pipeline.HeuristicScorer"), patch(
            "app.services.scoring.pipeline.Stage2Scorer"
        ), patch("app.services.scoring.pipeline.ScoreAggregator"), patch(
            "app.services.scoring.pipeline.Ranker"
        ), patch("app.services.scoring.pipeline.ScoreCache"):
            p = ScoringPipeline(redis_client=mock_redis)

        assert p.candidate_count == ScoringPipeline.DEFAULT_CANDIDATE_COUNT
        assert p.top_n == ScoringPipeline.DEFAULT_TOP_N
        assert p.min_stage1_score == ScoringPipeline.DEFAULT_MIN_STAGE1_SCORE
        assert p.batch_size == ScoringPipeline.DEFAULT_BATCH_SIZE

    def test_custom_config(self, mock_redis: AsyncMock) -> None:
        """Test pipeline with custom configuration."""
        with patch("app.services.scoring.pipeline.RelevanceScorer"), patch(
            "app.services.scoring.pipeline.TimelinessScorer"
        ), patch("app.services.scoring.pipeline.HeuristicScorer"), patch(
            "app.services.scoring.pipeline.Stage2Scorer"
        ), patch("app.services.scoring.pipeline.ScoreAggregator"), patch(
            "app.services.scoring.pipeline.Ranker"
        ), patch("app.services.scoring.pipeline.ScoreCache"):
            p = ScoringPipeline(
                redis_client=mock_redis,
                candidate_count=50,
                top_n=10,
                min_stage1_score=0.6,
                batch_size=20,
            )

        assert p.candidate_count == 50
        assert p.top_n == 10
        assert p.min_stage1_score == 0.6
        assert p.batch_size == 20

    def test_components_initialized(self, pipeline: ScoringPipeline) -> None:
        """Test that all scoring components are initialized."""
        assert pipeline.relevance_scorer is not None
        assert pipeline.timeliness_scorer is not None
        assert pipeline.heuristic_scorer is not None
        assert pipeline.stage2_scorer is not None
        assert pipeline.aggregator is not None
        assert pipeline.ranker is not None
        assert pipeline.cache is not None


# ---------------------------------------------------------------------------
# score_articles Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestScoreArticles:
    """Test the full two-stage scoring pipeline."""

    async def test_score_articles_full_flow(
        self,
        pipeline: ScoringPipeline,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test complete scoring flow with mocked components."""
        # Mock stage 1 scoring
        pipeline.relevance_scorer.calculate_for_article = AsyncMock(
            side_effect=[0.8, 0.7, 0.3]
        )
        pipeline.timeliness_scorer.calculate_for_article = AsyncMock(
            side_effect=[0.9, 0.8, 0.2]
        )
        pipeline.heuristic_scorer.calculate_heuristic = MagicMock(
            side_effect=[0.7, 0.6, 0.4]
        )

        # Mock cache
        pipeline.cache.get_stage1_score = AsyncMock(return_value=None)
        pipeline.cache.set_stage1_score = AsyncMock()
        pipeline.cache.get_stage2_score = AsyncMock(return_value=None)
        pipeline.cache.set_stage2_score = AsyncMock()

        # Mock aggregator
        pipeline.aggregator.aggregate_stage1 = MagicMock(
            side_effect=[0.8, 0.7, 0.3]
        )
        pipeline.aggregator.aggregate_articles = AsyncMock(
            side_effect=lambda articles: [
                {**a, "final_score": a.get("stage1_score", 0.5)} for a in articles
            ]
        )

        # Mock ranker
        pipeline.ranker.select_candidates = MagicMock(
            return_value=sample_articles[:2]
        )
        pipeline.ranker.select_top_n = MagicMock(
            return_value=sample_articles[:2]
        )

        # Mock stage 2
        pipeline.stage2_scorer.score_candidates = AsyncMock(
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

        results = await pipeline.score_articles(
            sample_articles, sample_domain, use_cache=False
        )

        assert isinstance(results, list)
        assert len(results) <= len(sample_articles)

    async def test_score_articles_empty_list(
        self,
        pipeline: ScoringPipeline,
        sample_domain: dict,
    ) -> None:
        """Test scoring with empty article list."""
        pipeline.ranker.select_candidates = MagicMock(return_value=[])
        pipeline.ranker.select_top_n = MagicMock(return_value=[])
        pipeline.aggregator.aggregate_articles = AsyncMock(return_value=[])

        results = await pipeline.score_articles([], sample_domain)

        assert results == []

    async def test_score_articles_no_candidates(
        self,
        pipeline: ScoringPipeline,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test scoring when no candidates pass stage 1 threshold."""
        pipeline.relevance_scorer.calculate_for_article = AsyncMock(return_value=0.1)
        pipeline.timeliness_scorer.calculate_for_article = AsyncMock(return_value=0.1)
        pipeline.heuristic_scorer.calculate_heuristic = MagicMock(return_value=0.1)
        pipeline.cache.get_stage1_score = AsyncMock(return_value=None)
        pipeline.cache.set_stage1_score = AsyncMock()
        pipeline.aggregator.aggregate_stage1 = MagicMock(return_value=0.1)
        pipeline.aggregator.aggregate_articles = AsyncMock(
            side_effect=lambda articles: [
                {**a, "final_score": 0.1} for a in articles
            ]
        )
        pipeline.ranker.select_candidates = MagicMock(return_value=[])
        pipeline.ranker.select_top_n = MagicMock(return_value=[])

        results = await pipeline.score_articles(
            sample_articles, sample_domain, use_cache=False
        )

        # Stage 2 should not be called
        pipeline.stage2_scorer.score_candidates.assert_not_called()

    async def test_score_articles_with_cache(
        self,
        pipeline: ScoringPipeline,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test scoring with cached stage 1 results."""
        pipeline.cache.get_stage1_score = AsyncMock(
            side_effect=[0.8, None, 0.3]
        )
        pipeline.cache.set_stage1_score = AsyncMock()
        pipeline.relevance_scorer.calculate_for_article = AsyncMock(return_value=0.7)
        pipeline.timeliness_scorer.calculate_for_article = AsyncMock(return_value=0.8)
        pipeline.heuristic_scorer.calculate_heuristic = MagicMock(return_value=0.6)
        pipeline.aggregator.aggregate_stage1 = MagicMock(return_value=0.7)
        pipeline.aggregator.aggregate_articles = AsyncMock(
            side_effect=lambda articles: [
                {**a, "final_score": 0.7} for a in articles
            ]
        )
        pipeline.ranker.select_candidates = MagicMock(return_value=[])
        pipeline.ranker.select_top_n = MagicMock(return_value=[])

        results = await pipeline.score_articles(
            sample_articles, sample_domain, use_cache=True
        )

        # Only article 2 should be scored (article 1 and 3 were cached)
        assert pipeline.relevance_scorer.calculate_for_article.call_count == 1

    async def test_score_articles_pipeline_exception(
        self,
        pipeline: ScoringPipeline,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test that pipeline exception is propagated."""
        pipeline.cache.get_stage1_score = AsyncMock(return_value=None)
        # Make aggregator.aggregate_stage1 raise - this is called after
        # scoring and is not caught per-article
        pipeline.relevance_scorer.calculate_for_article = AsyncMock(
            return_value=0.5
        )
        pipeline.timeliness_scorer.calculate_for_article = AsyncMock(
            return_value=0.5
        )
        pipeline.heuristic_scorer.calculate_heuristic = MagicMock(
            return_value=0.5
        )
        pipeline.aggregator.aggregate_stage1 = MagicMock(
            side_effect=RuntimeError("Aggregation failed")
        )

        with pytest.raises(RuntimeError, match="Aggregation failed"):
            await pipeline.score_articles(
                sample_articles, sample_domain, use_cache=False
            )


# ---------------------------------------------------------------------------
# _run_stage1 Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestRunStage1:
    """Test stage 1 scoring execution."""

    async def test_stage1_scoring_all_articles(
        self,
        pipeline: ScoringPipeline,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test stage 1 scores all articles when no cache."""
        pipeline.relevance_scorer.calculate_for_article = AsyncMock(
            side_effect=[0.8, 0.7, 0.3]
        )
        pipeline.timeliness_scorer.calculate_for_article = AsyncMock(
            side_effect=[0.9, 0.8, 0.2]
        )
        pipeline.heuristic_scorer.calculate_heuristic = MagicMock(
            side_effect=[0.7, 0.6, 0.4]
        )
        pipeline.cache.get_stage1_score = AsyncMock(return_value=None)
        pipeline.cache.set_stage1_score = AsyncMock()
        pipeline.aggregator.aggregate_stage1 = MagicMock(
            side_effect=[0.8, 0.7, 0.3]
        )

        results = await pipeline._run_stage1(
            sample_articles, sample_domain, use_cache=False
        )

        assert len(results) == 3
        for article in results:
            assert "p1_relevance_score" in article
            assert "p1_timeliness_score" in article
            assert "p1_importance_score" in article
            assert "heuristic_score" in article
            assert "timeliness_score" in article
            assert "stage1_score" in article

    async def test_stage1_uses_cache(
        self,
        pipeline: ScoringPipeline,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test stage 1 uses cached scores when available."""
        pipeline.cache.get_stage1_score = AsyncMock(
            side_effect=[0.8, None, 0.3]
        )
        pipeline.relevance_scorer.calculate_for_article = AsyncMock(return_value=0.7)
        pipeline.timeliness_scorer.calculate_for_article = AsyncMock(return_value=0.8)
        pipeline.heuristic_scorer.calculate_heuristic = MagicMock(return_value=0.6)
        pipeline.aggregator.aggregate_stage1 = MagicMock(return_value=0.7)
        pipeline.cache.set_stage1_score = AsyncMock()

        results = await pipeline._run_stage1(
            sample_articles, sample_domain, use_cache=True
        )

        # Only article 2 should be computed
        assert pipeline.relevance_scorer.calculate_for_article.call_count == 1
        assert results[0]["stage1_score"] == 0.8
        assert results[2]["stage1_score"] == 0.3

    async def test_stage1_scorer_failure_fallback(
        self,
        pipeline: ScoringPipeline,
        sample_domain: dict,
    ) -> None:
        """Test stage 1 falls back to 0.5 when scorer fails."""
        article = {"id": 99, "title": "Test"}
        pipeline.relevance_scorer.calculate_for_article = AsyncMock(
            side_effect=Exception("Relevance failed")
        )
        pipeline.timeliness_scorer.calculate_for_article = AsyncMock(
            side_effect=Exception("Timeliness failed")
        )
        pipeline.heuristic_scorer.calculate_heuristic = MagicMock(
            side_effect=Exception("Heuristic failed")
        )
        pipeline.cache.get_stage1_score = AsyncMock(return_value=None)
        pipeline.cache.set_stage1_score = AsyncMock()
        pipeline.aggregator.aggregate_stage1 = MagicMock(return_value=0.5)

        results = await pipeline._run_stage1(
            [article], sample_domain, use_cache=False
        )

        assert results[0]["p1_relevance_score"] == 0.5
        assert results[0]["p1_timeliness_score"] == 0.5
        assert results[0]["p1_importance_score"] == 0.5

    async def test_stage1_caches_results(
        self,
        pipeline: ScoringPipeline,
        sample_domain: dict,
    ) -> None:
        """Test stage 1 caches computed results."""
        article = {"id": 42, "title": "Test"}
        pipeline.relevance_scorer.calculate_for_article = AsyncMock(return_value=0.8)
        pipeline.timeliness_scorer.calculate_for_article = AsyncMock(return_value=0.7)
        pipeline.heuristic_scorer.calculate_heuristic = MagicMock(return_value=0.6)
        pipeline.cache.get_stage1_score = AsyncMock(return_value=None)
        pipeline.cache.set_stage1_score = AsyncMock()
        pipeline.aggregator.aggregate_stage1 = MagicMock(return_value=0.7)

        await pipeline._run_stage1([article], sample_domain, use_cache=True)

        pipeline.cache.set_stage1_score.assert_called_once_with(
            42, 0.8, 0.7, 0.6, 0.7
        )


# ---------------------------------------------------------------------------
# _run_stage2 Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestRunStage2:
    """Test stage 2 scoring execution."""

    async def test_stage2_with_no_cache(
        self,
        pipeline: ScoringPipeline,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test stage 2 scores all candidates when no cache."""
        pipeline.cache.get_stage2_score = AsyncMock(return_value=None)
        pipeline.cache.set_stage2_score = AsyncMock()
        pipeline.stage2_scorer.score_candidates = AsyncMock(
            return_value=[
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
        )

        candidates = sample_articles[:2]
        results = await pipeline._run_stage2(
            candidates, sample_domain, use_cache=False
        )

        assert len(results) == 2
        assert results[0]["depth_score"] == 0.9
        assert results[1]["depth_score"] == 0.7

    async def test_stage2_with_cached_results(
        self,
        pipeline: ScoringPipeline,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test stage 2 uses cached results."""
        pipeline.cache.get_stage2_score = AsyncMock(
            side_effect=[
                {"depth": 0.9, "uniqueness": 0.8, "relevance": 0.85, "confidence": 0.9, "reasoning": "Cached"},
                None,
            ]
        )
        pipeline.cache.set_stage2_score = AsyncMock()
        pipeline.stage2_scorer.score_candidates = AsyncMock(
            return_value=[
                {
                    "depth_score": 0.7,
                    "uniqueness_score": 0.6,
                    "relevance_score": 0.75,
                    "confidence": 0.8,
                    "reasoning": "New",
                },
            ]
        )

        candidates = sample_articles[:2]
        results = await pipeline._run_stage2(
            candidates, sample_domain, use_cache=True
        )

        # First article from cache, second from LLM
        assert results[0]["depth_score"] == 0.9
        assert results[1]["depth_score"] == 0.7
        pipeline.stage2_scorer.score_candidates.assert_called_once()

    async def test_stage2_llm_failure_default_scores(
        self,
        pipeline: ScoringPipeline,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test stage 2 sets default scores on LLM failure."""
        pipeline.cache.get_stage2_score = AsyncMock(return_value=None)
        pipeline.stage2_scorer.score_candidates = AsyncMock(
            side_effect=Exception("LLM unavailable")
        )

        candidates = sample_articles[:2]
        results = await pipeline._run_stage2(
            candidates, sample_domain, use_cache=False
        )

        for article in results:
            assert article["depth_score"] == 0.5
            assert article["uniqueness_score"] == 0.5
            assert article["p2_relevance_score"] == 0.5
            assert article["stage2_confidence"] == 0.0

    async def test_stage2_caches_successful_results(
        self,
        pipeline: ScoringPipeline,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test stage 2 caches successful LLM results."""
        pipeline.cache.get_stage2_score = AsyncMock(return_value=None)
        pipeline.cache.set_stage2_score = AsyncMock()
        pipeline.stage2_scorer.score_candidates = AsyncMock(
            return_value=[
                {
                    "depth_score": 0.9,
                    "uniqueness_score": 0.8,
                    "relevance_score": 0.85,
                    "confidence": 0.9,
                    "reasoning": "Good",
                },
            ]
        )

        candidates = [sample_articles[0]]
        await pipeline._run_stage2(candidates, sample_domain, use_cache=True)

        pipeline.cache.set_stage2_score.assert_called_once_with(
            1, 0.9, 0.8, 0.85, 0.9, "Good"
        )

    async def test_stage2_does_not_cache_error_results(
        self,
        pipeline: ScoringPipeline,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test stage 2 does not cache results with errors."""
        pipeline.cache.get_stage2_score = AsyncMock(return_value=None)
        pipeline.cache.set_stage2_score = AsyncMock()
        pipeline.stage2_scorer.score_candidates = AsyncMock(
            return_value=[
                {
                    "depth_score": 0.5,
                    "uniqueness_score": 0.5,
                    "relevance_score": 0.5,
                    "confidence": 0.0,
                    "reasoning": "Failed",
                    "error": True,
                },
            ]
        )

        candidates = [sample_articles[0]]
        await pipeline._run_stage2(candidates, sample_domain, use_cache=True)

        pipeline.cache.set_stage2_score.assert_not_called()


# ---------------------------------------------------------------------------
# _merge_stage2_results Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestMergeStage2Results:
    """Test merging stage 2 results back into the full article list."""

    def test_merge_updates_matching_articles(
        self, pipeline: ScoringPipeline
    ) -> None:
        """Test that stage 2 results are merged into matching articles."""
        all_articles = [
            {"id": 1, "title": "A"},
            {"id": 2, "title": "B"},
            {"id": 3, "title": "C"},
        ]
        candidates = [
            {
                "id": 1,
                "depth_score": 0.9,
                "uniqueness_score": 0.8,
                "p2_relevance_score": 0.85,
                "stage2_confidence": 0.9,
                "stage2_reasoning": "Good",
            },
            {
                "id": 3,
                "depth_score": 0.7,
                "uniqueness_score": 0.6,
                "p2_relevance_score": 0.75,
                "stage2_confidence": 0.8,
                "stage2_reasoning": "OK",
            },
        ]

        results = pipeline._merge_stage2_results(all_articles, candidates)

        assert results[0]["depth_score"] == 0.9
        assert results[1].get("depth_score") is None
        assert results[2]["depth_score"] == 0.7

    def test_merge_with_no_candidates(
        self, pipeline: ScoringPipeline
    ) -> None:
        """Test merge with empty candidates list."""
        all_articles = [{"id": 1, "title": "A"}]
        results = pipeline._merge_stage2_results(all_articles, [])

        assert results[0].get("depth_score") is None

    def test_merge_preserves_original_data(
        self, pipeline: ScoringPipeline
    ) -> None:
        """Test merge preserves original article data."""
        all_articles = [{"id": 1, "title": "A", "stage1_score": 0.8}]
        candidates = [
            {
                "id": 1,
                "depth_score": 0.9,
                "uniqueness_score": 0.8,
                "p2_relevance_score": 0.85,
                "stage2_confidence": 0.9,
                "stage2_reasoning": "Good",
            },
        ]

        results = pipeline._merge_stage2_results(all_articles, candidates)

        assert results[0]["title"] == "A"
        assert results[0]["stage1_score"] == 0.8
        assert results[0]["depth_score"] == 0.9


# ---------------------------------------------------------------------------
# score_single_article Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestScoreSingleArticle:
    """Test single article scoring."""

    async def test_score_single_with_stage2(
        self,
        pipeline: ScoringPipeline,
        sample_domain: dict,
    ) -> None:
        """Test scoring a single article with stage 2."""
        article = {"id": 1, "title": "Test"}
        pipeline.cache.get_stage1_score = AsyncMock(return_value=None)
        pipeline.cache.get_stage2_score = AsyncMock(return_value=None)
        pipeline.cache.set_stage1_score = AsyncMock()
        pipeline.relevance_scorer.calculate_for_article = AsyncMock(return_value=0.8)
        pipeline.timeliness_scorer.calculate_for_article = AsyncMock(return_value=0.7)
        pipeline.heuristic_scorer.calculate_heuristic = MagicMock(return_value=0.6)
        pipeline.aggregator.aggregate_stage1 = MagicMock(return_value=0.7)
        pipeline.aggregator.aggregate_stage2 = MagicMock(return_value=0.8)
        pipeline.aggregator.calculate_final = MagicMock(return_value=0.77)
        pipeline.stage2_scorer.score_single_article = AsyncMock(
            return_value={
                "depth_score": 0.9,
                "uniqueness_score": 0.8,
                "relevance_score": 0.85,
                "confidence": 0.9,
                "reasoning": "Good",
            }
        )

        result = await pipeline.score_single_article(
            article, sample_domain, run_stage2=True, use_cache=False
        )

        assert "stage1_score" in result
        assert "stage2_score" in result
        assert "final_score" in result

    async def test_score_single_without_stage2(
        self,
        pipeline: ScoringPipeline,
        sample_domain: dict,
    ) -> None:
        """Test scoring a single article without stage 2."""
        article = {"id": 1, "title": "Test"}
        pipeline.cache.get_stage1_score = AsyncMock(return_value=None)
        pipeline.cache.set_stage1_score = AsyncMock()
        pipeline.relevance_scorer.calculate_for_article = AsyncMock(return_value=0.8)
        pipeline.timeliness_scorer.calculate_for_article = AsyncMock(return_value=0.7)
        pipeline.heuristic_scorer.calculate_heuristic = MagicMock(return_value=0.6)
        pipeline.aggregator.aggregate_stage1 = MagicMock(return_value=0.7)
        pipeline.aggregator.calculate_final = MagicMock(return_value=0.7)

        result = await pipeline.score_single_article(
            article, sample_domain, run_stage2=False, use_cache=False
        )

        pipeline.stage2_scorer.score_single_article.assert_not_called()

    async def test_score_single_with_cached_stage1(
        self,
        pipeline: ScoringPipeline,
        sample_domain: dict,
    ) -> None:
        """Test scoring with cached stage 1 result."""
        article = {"id": 1, "title": "Test"}
        pipeline.cache.get_stage1_score = AsyncMock(return_value=0.8)
        pipeline.cache.get_stage2_score = AsyncMock(return_value=None)
        pipeline.aggregator.aggregate_stage1 = MagicMock(return_value=0.8)
        pipeline.aggregator.aggregate_stage2 = MagicMock(return_value=0.9)
        pipeline.aggregator.calculate_final = MagicMock(return_value=0.87)
        pipeline.stage2_scorer.score_single_article = AsyncMock(
            return_value={
                "depth_score": 0.9,
                "uniqueness_score": 0.8,
                "relevance_score": 0.85,
                "confidence": 0.9,
                "reasoning": "Good",
            }
        )

        result = await pipeline.score_single_article(
            article, sample_domain, run_stage2=True, use_cache=True
        )

        # Stage 1 should not be recomputed
        pipeline.relevance_scorer.calculate_for_article.assert_not_called()

    async def test_score_single_with_cached_stage2(
        self,
        pipeline: ScoringPipeline,
        sample_domain: dict,
    ) -> None:
        """Test scoring with cached stage 2 result."""
        article = {"id": 1, "title": "Test"}
        pipeline.cache.get_stage1_score = AsyncMock(return_value=0.8)
        pipeline.cache.get_stage2_score = AsyncMock(
            return_value={
                "depth": 0.9,
                "uniqueness": 0.8,
                "relevance": 0.85,
                "confidence": 0.9,
                "reasoning": "Cached",
            }
        )
        pipeline.aggregator.aggregate_stage1 = MagicMock(return_value=0.8)
        pipeline.aggregator.aggregate_stage2 = MagicMock(return_value=0.9)
        pipeline.aggregator.calculate_final = MagicMock(return_value=0.87)

        result = await pipeline.score_single_article(
            article, sample_domain, run_stage2=True, use_cache=True
        )

        assert result["depth_score"] == 0.9
        pipeline.stage2_scorer.score_single_article.assert_not_called()


# ---------------------------------------------------------------------------
# get_pipeline_stats Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestGetPipelineStats:
    """Test pipeline statistics retrieval."""

    async def test_get_stats(
        self, pipeline: ScoringPipeline
    ) -> None:
        """Test getting pipeline statistics."""
        pipeline.cache.get_cache_stats = AsyncMock(
            return_value={"total": 10, "stage1": 5, "stage2": 3, "aggregated": 2}
        )

        stats = await pipeline.get_pipeline_stats()

        assert "cache" in stats
        assert "config" in stats
        assert stats["config"]["candidate_count"] == 10
        assert stats["config"]["top_n"] == 5
        assert stats["config"]["min_stage1_score"] == 0.3
        assert stats["config"]["batch_size"] == 5


# ---------------------------------------------------------------------------
# close Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestPipelineClose:
    """Test pipeline resource cleanup."""

    async def test_close(
        self, pipeline: ScoringPipeline
    ) -> None:
        """Test closing pipeline releases resources."""
        pipeline.stage2_scorer.close = AsyncMock()
        pipeline.relevance_scorer.close = AsyncMock()

        await pipeline.close()

        pipeline.stage2_scorer.close.assert_called_once()
        pipeline.relevance_scorer.close.assert_called_once()


# ---------------------------------------------------------------------------
# create_scoring_pipeline Factory Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestCreateScoringPipeline:
    """Test the factory function for creating pipelines."""

    @patch("app.services.scoring.pipeline.get_redis")
    async def test_create_pipeline(
        self, mock_get_redis: AsyncMock
    ) -> None:
        """Test creating pipeline via factory function."""
        mock_get_redis.return_value = AsyncMock()

        with patch("app.services.scoring.pipeline.RelevanceScorer"), patch(
            "app.services.scoring.pipeline.TimelinessScorer"
        ), patch("app.services.scoring.pipeline.HeuristicScorer"), patch(
            "app.services.scoring.pipeline.Stage2Scorer"
        ), patch("app.services.scoring.pipeline.ScoreAggregator"), patch(
            "app.services.scoring.pipeline.Ranker"
        ), patch("app.services.scoring.pipeline.ScoreCache"):
            pipeline = await create_scoring_pipeline(
                llm_provider="deepseek",
                llm_api_key="test-key",
                candidate_count=50,
                top_n=10,
            )

        assert isinstance(pipeline, ScoringPipeline)
        assert pipeline.candidate_count == 50
        assert pipeline.top_n == 10


# ---------------------------------------------------------------------------
# Additional score_single_article Cache Combination Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestScoreSingleArticleCacheCombinations:
    """Test score_single_article with all cache flag combinations."""

    async def test_no_cache_with_stage2(
        self,
        pipeline: ScoringPipeline,
        sample_domain: dict,
    ) -> None:
        """Test use_cache=False, run_stage2=True hits the else branch at line 370."""
        article = {"id": 1, "title": "Test"}
        pipeline.relevance_scorer.calculate_for_article = AsyncMock(return_value=0.8)
        pipeline.timeliness_scorer.calculate_for_article = AsyncMock(return_value=0.7)
        pipeline.heuristic_scorer.calculate_heuristic = MagicMock(return_value=0.6)
        pipeline.aggregator.aggregate_stage1 = MagicMock(return_value=0.7)
        pipeline.aggregator.aggregate_stage2 = MagicMock(return_value=0.85)
        pipeline.aggregator.calculate_final = MagicMock(return_value=0.8)
        pipeline.stage2_scorer.score_single_article = AsyncMock(
            return_value={
                "depth_score": 0.9,
                "uniqueness_score": 0.8,
                "relevance_score": 0.85,
                "confidence": 0.9,
                "reasoning": "No cache path",
            }
        )

        result = await pipeline.score_single_article(
            article, sample_domain, run_stage2=True, use_cache=False
        )

        # Stage 1 should be computed (not cached)
        pipeline.relevance_scorer.calculate_for_article.assert_called_once()
        # Stage 2 should be computed via the else branch (line 370)
        pipeline.stage2_scorer.score_single_article.assert_called_once()
        assert result["depth_score"] == 0.9
        assert result["uniqueness_score"] == 0.8
        assert result["p2_relevance_score"] == 0.85
        assert result["stage2_confidence"] == 0.9
        assert result["stage2_reasoning"] == "No cache path"

    async def test_stage1_not_cached_stage2_cached(
        self,
        pipeline: ScoringPipeline,
        sample_domain: dict,
    ) -> None:
        """Test when stage 1 is not cached but stage 2 is cached."""
        article = {"id": 1, "title": "Test"}
        pipeline.cache.get_stage1_score = AsyncMock(return_value=None)
        pipeline.cache.get_stage2_score = AsyncMock(
            return_value={
                "depth": 0.88,
                "uniqueness": 0.77,
                "relevance": 0.82,
                "confidence": 0.85,
                "reasoning": "Cached stage2",
            }
        )
        pipeline.cache.set_stage1_score = AsyncMock()
        pipeline.relevance_scorer.calculate_for_article = AsyncMock(return_value=0.8)
        pipeline.timeliness_scorer.calculate_for_article = AsyncMock(return_value=0.7)
        pipeline.heuristic_scorer.calculate_heuristic = MagicMock(return_value=0.6)
        pipeline.aggregator.aggregate_stage1 = MagicMock(return_value=0.7)
        pipeline.aggregator.aggregate_stage2 = MagicMock(return_value=0.85)
        pipeline.aggregator.calculate_final = MagicMock(return_value=0.8)

        result = await pipeline.score_single_article(
            article, sample_domain, run_stage2=True, use_cache=True
        )

        # Stage 1 should be computed (not cached)
        pipeline.relevance_scorer.calculate_for_article.assert_called_once()
        # Stage 2 should come from cache, not computed
        pipeline.stage2_scorer.score_single_article.assert_not_called()
        assert result["depth_score"] == 0.88
        assert result["uniqueness_score"] == 0.77
        assert result["p2_relevance_score"] == 0.82
        assert result["stage2_confidence"] == 0.85
        assert result["stage2_reasoning"] == "Cached stage2"

    async def test_both_stages_cached(
        self,
        pipeline: ScoringPipeline,
        sample_domain: dict,
    ) -> None:
        """Test when both stage 1 and stage 2 are cached."""
        article = {"id": 1, "title": "Test"}
        pipeline.cache.get_stage1_score = AsyncMock(return_value=0.75)
        pipeline.cache.get_stage2_score = AsyncMock(
            return_value={
                "depth": 0.91,
                "uniqueness": 0.82,
                "relevance": 0.88,
                "confidence": 0.92,
                "reasoning": "Both cached",
            }
        )
        pipeline.aggregator.aggregate_stage1 = MagicMock(return_value=0.75)
        pipeline.aggregator.aggregate_stage2 = MagicMock(return_value=0.88)
        pipeline.aggregator.calculate_final = MagicMock(return_value=0.83)

        result = await pipeline.score_single_article(
            article, sample_domain, run_stage2=True, use_cache=True
        )

        # Neither stage should be computed
        pipeline.relevance_scorer.calculate_for_article.assert_not_called()
        pipeline.stage2_scorer.score_single_article.assert_not_called()
        assert result["stage1_score"] == 0.75
        assert result["depth_score"] == 0.91
        assert result["uniqueness_score"] == 0.82
        assert result["p2_relevance_score"] == 0.88
        assert result["stage2_confidence"] == 0.92
        assert result["stage2_reasoning"] == "Both cached"


# ---------------------------------------------------------------------------
# Additional _run_stage2 Scenarios
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestRunStage2Additional:
    """Additional stage 2 scenarios for edge cases."""

    async def test_all_cached_scorer_not_called(
        self,
        pipeline: ScoringPipeline,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test that stage2_scorer is not called when all candidates are cached."""
        pipeline.cache.get_stage2_score = AsyncMock(
            side_effect=[
                {"depth": 0.9, "uniqueness": 0.8, "relevance": 0.85, "confidence": 0.9, "reasoning": "Cached1"},
                {"depth": 0.7, "uniqueness": 0.6, "relevance": 0.75, "confidence": 0.8, "reasoning": "Cached2"},
            ]
        )
        pipeline.stage2_scorer.score_candidates = AsyncMock()

        candidates = sample_articles[:2]
        results = await pipeline._run_stage2(
            candidates, sample_domain, use_cache=True
        )

        # All articles should have cached stage2 data
        assert len(results) == 2
        assert results[0]["depth_score"] == 0.9
        assert results[1]["depth_score"] == 0.7
        # LLM scorer should never be invoked
        pipeline.stage2_scorer.score_candidates.assert_not_called()

    async def test_error_result_not_cached(
        self,
        pipeline: ScoringPipeline,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test that stage2 results with error=True are not cached."""
        pipeline.cache.get_stage2_score = AsyncMock(return_value=None)
        pipeline.cache.set_stage2_score = AsyncMock()
        pipeline.stage2_scorer.score_candidates = AsyncMock(
            return_value=[
                {
                    "depth_score": 0.5,
                    "uniqueness_score": 0.5,
                    "relevance_score": 0.5,
                    "confidence": 0.0,
                    "reasoning": "Error occurred",
                    "error": True,
                },
                {
                    "depth_score": 0.9,
                    "uniqueness_score": 0.8,
                    "relevance_score": 0.85,
                    "confidence": 0.9,
                    "reasoning": "Good result",
                },
            ]
        )

        candidates = sample_articles[:2]
        results = await pipeline._run_stage2(
            candidates, sample_domain, use_cache=True
        )

        # Only the non-error result should be cached
        assert pipeline.cache.set_stage2_score.call_count == 1
        pipeline.cache.set_stage2_score.assert_called_once_with(
            2, 0.9, 0.8, 0.85, 0.9, "Good result"
        )
        # Error result should still have its scores assigned
        assert results[0]["depth_score"] == 0.5
        assert results[1]["depth_score"] == 0.9

    async def test_mixed_cached_and_error_results(
        self,
        pipeline: ScoringPipeline,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test mix of cached results and error LLM results."""
        pipeline.cache.get_stage2_score = AsyncMock(
            side_effect=[
                {"depth": 0.9, "uniqueness": 0.8, "relevance": 0.85, "confidence": 0.9, "reasoning": "Cached"},
                None,
                None,
            ]
        )
        pipeline.cache.set_stage2_score = AsyncMock()
        pipeline.stage2_scorer.score_candidates = AsyncMock(
            return_value=[
                {
                    "depth_score": 0.5,
                    "uniqueness_score": 0.5,
                    "relevance_score": 0.5,
                    "confidence": 0.0,
                    "reasoning": "Failed",
                    "error": True,
                },
                {
                    "depth_score": 0.8,
                    "uniqueness_score": 0.7,
                    "relevance_score": 0.78,
                    "confidence": 0.85,
                    "reasoning": "OK",
                },
            ]
        )

        candidates = sample_articles[:3]
        results = await pipeline._run_stage2(
            candidates, sample_domain, use_cache=True
        )

        # First article from cache, second and third from LLM
        assert results[0]["depth_score"] == 0.9
        assert results[1]["depth_score"] == 0.5
        assert results[2]["depth_score"] == 0.8
        # Only the non-error LLM result should be cached
        assert pipeline.cache.set_stage2_score.call_count == 1


# ---------------------------------------------------------------------------
# Additional _merge_stage2_results Edge Cases
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestMergeStage2ResultsEdgeCases:
    """Test edge cases in merging stage 2 results."""

    def test_candidate_no_matching_article(
        self, pipeline: ScoringPipeline
    ) -> None:
        """Test merge when a candidate has no matching article in all_articles."""
        all_articles = [
            {"id": 1, "title": "A"},
            {"id": 2, "title": "B"},
        ]
        candidates = [
            {
                "id": 99,
                "depth_score": 0.9,
                "uniqueness_score": 0.8,
                "p2_relevance_score": 0.85,
                "stage2_confidence": 0.9,
                "stage2_reasoning": "Orphan",
            },
        ]

        results = pipeline._merge_stage2_results(all_articles, candidates)

        # No article should be updated since id=99 does not exist
        assert results[0].get("depth_score") is None
        assert results[1].get("depth_score") is None

    def test_multiple_candidates_match_different_articles(
        self, pipeline: ScoringPipeline
    ) -> None:
        """Test merge when multiple candidates match different articles."""
        all_articles = [
            {"id": 1, "title": "A", "stage1_score": 0.8},
            {"id": 2, "title": "B", "stage1_score": 0.7},
            {"id": 3, "title": "C", "stage1_score": 0.6},
            {"id": 4, "title": "D", "stage1_score": 0.5},
        ]
        candidates = [
            {
                "id": 1,
                "depth_score": 0.9,
                "uniqueness_score": 0.8,
                "p2_relevance_score": 0.85,
                "stage2_confidence": 0.9,
                "stage2_reasoning": "Best",
            },
            {
                "id": 3,
                "depth_score": 0.7,
                "uniqueness_score": 0.6,
                "p2_relevance_score": 0.75,
                "stage2_confidence": 0.8,
                "stage2_reasoning": "OK",
            },
            {
                "id": 4,
                "depth_score": 0.5,
                "uniqueness_score": 0.4,
                "p2_relevance_score": 0.55,
                "stage2_confidence": 0.6,
                "stage2_reasoning": "Low",
            },
        ]

        results = pipeline._merge_stage2_results(all_articles, candidates)

        # Articles 1, 3, 4 should be updated; article 2 should not
        assert results[0]["depth_score"] == 0.9
        assert results[0]["stage1_score"] == 0.8
        assert results[1].get("depth_score") is None
        assert results[1]["stage1_score"] == 0.7
        assert results[2]["depth_score"] == 0.7
        assert results[3]["depth_score"] == 0.5
        assert results[3]["stage2_reasoning"] == "Low"

    def test_all_candidates_orphans(
        self, pipeline: ScoringPipeline
    ) -> None:
        """Test merge when no candidates match any article in all_articles."""
        all_articles = [
            {"id": 1, "title": "A"},
            {"id": 2, "title": "B"},
        ]
        candidates = [
            {
                "id": 10,
                "depth_score": 0.9,
                "uniqueness_score": 0.8,
                "p2_relevance_score": 0.85,
                "stage2_confidence": 0.9,
                "stage2_reasoning": "Ghost1",
            },
            {
                "id": 20,
                "depth_score": 0.7,
                "uniqueness_score": 0.6,
                "p2_relevance_score": 0.75,
                "stage2_confidence": 0.8,
                "stage2_reasoning": "Ghost2",
            },
        ]

        results = pipeline._merge_stage2_results(all_articles, candidates)

        # No articles should have stage2 data
        for article in results:
            assert article.get("depth_score") is None
            assert article.get("uniqueness_score") is None
            assert article.get("p2_relevance_score") is None


# ---------------------------------------------------------------------------
# close with None scorers
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestPipelineCloseWithNoneScorers:
    """Test close when stage2_scorer or relevance_scorer is None."""

    async def test_close_with_none_stage2_scorer(
        self, pipeline: ScoringPipeline
    ) -> None:
        """Test close does not crash when stage2_scorer is None."""
        pipeline.stage2_scorer = None
        pipeline.relevance_scorer.close = AsyncMock()

        # Should not raise
        await pipeline.close()

        pipeline.relevance_scorer.close.assert_called_once()

    async def test_close_with_none_relevance_scorer(
        self, pipeline: ScoringPipeline
    ) -> None:
        """Test close does not crash when relevance_scorer is None."""
        pipeline.relevance_scorer = None
        pipeline.stage2_scorer.close = AsyncMock()

        # Should not raise
        await pipeline.close()

        pipeline.stage2_scorer.close.assert_called_once()

    async def test_close_with_both_scorers_none(
        self, pipeline: ScoringPipeline
    ) -> None:
        """Test close does not crash when both scorers are None."""
        pipeline.stage2_scorer = None
        pipeline.relevance_scorer = None

        # Should not raise
        await pipeline.close()


# ---------------------------------------------------------------------------
# get_pipeline_stats Structure Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestGetPipelineStatsStructure:
    """Test get_pipeline_stats returns correct structure."""

    async def test_stats_contains_all_expected_keys(
        self, pipeline: ScoringPipeline
    ) -> None:
        """Test that stats dict has cache and config with all sub-keys."""
        pipeline.cache.get_cache_stats = AsyncMock(
            return_value={"total": 15, "stage1": 8, "stage2": 5, "aggregated": 2}
        )

        stats = await pipeline.get_pipeline_stats()

        assert "cache" in stats
        assert "config" in stats
        # Verify cache structure
        assert stats["cache"]["total"] == 15
        assert stats["cache"]["stage1"] == 8
        assert stats["cache"]["stage2"] == 5
        assert stats["cache"]["aggregated"] == 2
        # Verify config structure
        assert "candidate_count" in stats["config"]
        assert "top_n" in stats["config"]
        assert "min_stage1_score" in stats["config"]
        assert "batch_size" in stats["config"]

    async def test_stats_reflects_custom_config(
        self, pipeline: ScoringPipeline
    ) -> None:
        """Test that stats config section reflects the pipeline's custom config."""
        pipeline.cache.get_cache_stats = AsyncMock(return_value={})

        stats = await pipeline.get_pipeline_stats()

        assert stats["config"]["candidate_count"] == 10
        assert stats["config"]["top_n"] == 5
        assert stats["config"]["min_stage1_score"] == 0.3
        assert stats["config"]["batch_size"] == 5

    async def test_stats_with_empty_cache(
        self, pipeline: ScoringPipeline
    ) -> None:
        """Test stats when cache returns empty dict."""
        pipeline.cache.get_cache_stats = AsyncMock(return_value={})

        stats = await pipeline.get_pipeline_stats()

        assert stats["cache"] == {}
        assert "config" in stats


# ---------------------------------------------------------------------------
# create_scoring_pipeline with custom kwargs
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestCreateScoringPipelineKwargs:
    """Test create_scoring_pipeline with custom kwargs."""

    @patch("app.services.scoring.pipeline.get_redis")
    async def test_create_with_min_stage1_score_kwarg(
        self, mock_get_redis: AsyncMock
    ) -> None:
        """Test factory passes min_stage1_score via kwargs."""
        mock_get_redis.return_value = AsyncMock()

        with patch("app.services.scoring.pipeline.RelevanceScorer"), patch(
            "app.services.scoring.pipeline.TimelinessScorer"
        ), patch("app.services.scoring.pipeline.HeuristicScorer"), patch(
            "app.services.scoring.pipeline.Stage2Scorer"
        ), patch("app.services.scoring.pipeline.ScoreAggregator"), patch(
            "app.services.scoring.pipeline.Ranker"
        ), patch("app.services.scoring.pipeline.ScoreCache"):
            pipeline = await create_scoring_pipeline(
                llm_provider="deepseek",
                llm_api_key="test-key",
                candidate_count=30,
                top_n=8,
                min_stage1_score=0.6,
            )

        assert pipeline.min_stage1_score == 0.6
        assert pipeline.candidate_count == 30
        assert pipeline.top_n == 8

    @patch("app.services.scoring.pipeline.get_redis")
    async def test_create_with_batch_size_kwarg(
        self, mock_get_redis: AsyncMock
    ) -> None:
        """Test factory passes batch_size via kwargs."""
        mock_get_redis.return_value = AsyncMock()

        with patch("app.services.scoring.pipeline.RelevanceScorer"), patch(
            "app.services.scoring.pipeline.TimelinessScorer"
        ), patch("app.services.scoring.pipeline.HeuristicScorer"), patch(
            "app.services.scoring.pipeline.Stage2Scorer"
        ), patch("app.services.scoring.pipeline.ScoreAggregator"), patch(
            "app.services.scoring.pipeline.Ranker"
        ), patch("app.services.scoring.pipeline.ScoreCache"):
            pipeline = await create_scoring_pipeline(
                llm_provider="kimi",
                llm_api_key="kimi-key",
                batch_size=25,
            )

        assert pipeline.batch_size == 25

    @patch("app.services.scoring.pipeline.get_redis")
    async def test_create_with_all_custom_kwargs(
        self, mock_get_redis: AsyncMock
    ) -> None:
        """Test factory with all custom parameters via kwargs."""
        mock_get_redis.return_value = AsyncMock()

        with patch("app.services.scoring.pipeline.RelevanceScorer"), patch(
            "app.services.scoring.pipeline.TimelinessScorer"
        ), patch("app.services.scoring.pipeline.HeuristicScorer"), patch(
            "app.services.scoring.pipeline.Stage2Scorer"
        ), patch("app.services.scoring.pipeline.ScoreAggregator"), patch(
            "app.services.scoring.pipeline.Ranker"
        ), patch("app.services.scoring.pipeline.ScoreCache"):
            pipeline = await create_scoring_pipeline(
                llm_provider="openai",
                llm_api_key="openai-key",
                candidate_count=40,
                top_n=15,
                min_stage1_score=0.4,
                batch_size=20,
            )

        assert pipeline.candidate_count == 40
        assert pipeline.top_n == 15
        assert pipeline.min_stage1_score == 0.4
        assert pipeline.batch_size == 20
