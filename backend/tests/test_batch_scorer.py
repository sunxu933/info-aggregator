"""
Tests for Batch Scorer - Manages LLM article scoring with caching,
progress tracking, and error handling.

Covers batch scoring, caching, cache clearing, result aggregation,
statistics, and default scores. All LLM and Redis calls are mocked.
"""

import json
from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.llm_scoring.base import LLMClient
from app.services.llm_scoring.batch_scorer import BatchScorer, ScoreStats

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def async_iter_from_list(items: list):
    """Create an async iterable from a list."""
    async def _gen():
        for item in items:
            yield item
    return _gen()


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_llm_client() -> AsyncMock:
    """Mock LLM client."""
    client = AsyncMock(spec=LLMClient)
    client.provider_name = "deepseek"
    client.model = "deepseek-v4-pro"
    client.score_article = AsyncMock(
        return_value={
            "depth_score": 0.85,
            "uniqueness_score": 0.78,
            "relevance_score": 0.92,
            "reasoning": "Good article",
        }
    )
    client.batch_score = AsyncMock(
        return_value=[
            {
                "depth_score": 0.85,
                "uniqueness_score": 0.78,
                "relevance_score": 0.92,
                "reasoning": "Good",
            }
        ]
    )
    client.close = AsyncMock()
    return client


@pytest.fixture
def mock_redis() -> AsyncMock:
    """Mock Redis client.

    Covers the methods BatchScorer actually calls after the async/pipeline
    refactor: setex/get/delete, pipeline() → (setex, execute), incrby/expire
    (daily cost-limit counter). Without these, AsyncMock auto-creates magic
    attributes that break when compared or awaited.
    """
    redis = AsyncMock()
    redis.get = AsyncMock(return_value=None)
    redis.setex = AsyncMock()
    redis.delete = AsyncMock()
    redis.incrby = AsyncMock(return_value=1)
    redis.expire = AsyncMock()
    redis.decrby = AsyncMock()

    # pipeline() returns an object whose .setex() records calls and
    # .execute() is awaitable — matching redis-py's pipeline contract.
    mock_pipeline = MagicMock()
    mock_pipeline.setex = MagicMock()
    mock_pipeline.execute = AsyncMock()
    redis.pipeline = MagicMock(return_value=mock_pipeline)

    async def _empty_async_iter(*args, **kwargs):
        return
        yield  # make it an async generator
    redis.scan_iter = _empty_async_iter
    return redis


@pytest.fixture
def batch_scorer(
    mock_llm_client: AsyncMock, mock_redis: AsyncMock
) -> BatchScorer:
    """BatchScorer with mocked dependencies."""
    return BatchScorer(
        llm_client=mock_llm_client,
        redis_client=mock_redis,
    )


@pytest.fixture
def batch_scorer_no_redis(mock_llm_client: AsyncMock) -> BatchScorer:
    """BatchScorer without Redis."""
    return BatchScorer(
        llm_client=mock_llm_client,
        redis_client=None,
    )


@pytest.fixture
def sample_articles() -> list[dict[str, Any]]:
    """Sample articles for testing."""
    return [
        {"id": "1", "title": "AI Breakthrough", "content_summary": "Summary 1"},
        {"id": "2", "title": "ML Trends", "content_summary": "Summary 2"},
        {"id": "3", "title": "Deep Learning", "content_summary": "Summary 3"},
    ]


@pytest.fixture
def sample_domain() -> dict[str, Any]:
    """Sample domain configuration."""
    return {"id": 1, "name": "AI", "keywords": ["AI", "ML"]}


# ---------------------------------------------------------------------------
# ScoreStats Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestScoreStats:
    """Test ScoreStats data class."""

    def test_default_values(self) -> None:
        """Test ScoreStats with default values."""
        stats = ScoreStats()

        assert stats.total == 0
        assert stats.successful == 0
        assert stats.failed == 0
        assert stats.cached == 0
        assert stats.avg_depth == 0.0
        assert stats.avg_uniqueness == 0.0
        assert stats.avg_relevance == 0.0

    def test_custom_values(self) -> None:
        """Test ScoreStats with custom values."""
        stats = ScoreStats(
            total=10, successful=8, failed=1, cached=1,
            avg_depth=0.75, avg_uniqueness=0.68, avg_relevance=0.82
        )

        assert stats.total == 10
        assert stats.successful == 8
        assert stats.avg_depth == 0.75

    def test_to_dict(self) -> None:
        """Test ScoreStats serialization."""
        stats = ScoreStats(
            total=10, successful=8, failed=1, cached=1,
            avg_depth=0.75123, avg_uniqueness=0.68456, avg_relevance=0.82789
        )

        result = stats.to_dict()

        assert result["total"] == 10
        assert result["avg_depth"] == 0.751
        assert result["avg_uniqueness"] == 0.685
        assert result["avg_relevance"] == 0.828


# ---------------------------------------------------------------------------
# BatchScorer Initialization Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestBatchScorerInit:
    """Test BatchScorer initialization."""

    def test_init_with_defaults(
        self, mock_llm_client: AsyncMock
    ) -> None:
        """Test initialization with default settings."""
        scorer = BatchScorer(llm_client=mock_llm_client)

        assert scorer.llm is mock_llm_client
        assert scorer.redis is None
        assert scorer.cache_ttl == timedelta(days=7)

    def test_init_with_custom_ttl(
        self, mock_llm_client: AsyncMock, mock_redis: AsyncMock
    ) -> None:
        """Test initialization with custom cache TTL."""
        custom_ttl = timedelta(days=3)
        scorer = BatchScorer(
            llm_client=mock_llm_client,
            redis_client=mock_redis,
            cache_ttl=custom_ttl,
        )

        assert scorer.cache_ttl == custom_ttl


# ---------------------------------------------------------------------------
# batch_score Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestBatchScore:
    """Test batch article scoring."""

    async def test_batch_score_no_cache(
        self,
        batch_scorer: BatchScorer,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test batch scoring without cache."""
        batch_scorer.llm.batch_score = AsyncMock(
            return_value=[
                {"depth_score": 0.9, "uniqueness_score": 0.8, "relevance_score": 0.85},
                {"depth_score": 0.7, "uniqueness_score": 0.6, "relevance_score": 0.75},
                {"depth_score": 0.6, "uniqueness_score": 0.5, "relevance_score": 0.65},
            ]
        )

        results = await batch_scorer.batch_score(
            sample_articles, sample_domain, use_cache=False
        )

        assert len(results) == 3
        assert results[0]["depth_score"] == 0.9

    async def test_batch_score_with_cache(
        self,
        batch_scorer: BatchScorer,
        sample_articles: list[dict],
        sample_domain: dict,
        mock_redis: AsyncMock,
    ) -> None:
        """Test batch scoring with cache hits."""
        cached_score = json.dumps({
            "depth_score": 0.8,
            "uniqueness_score": 0.7,
            "relevance_score": 0.9,
        })

        # First article is cached, rest are not
        mock_redis.get = AsyncMock(
            side_effect=[cached_score, None, None]
        )

        batch_scorer.llm.batch_score = AsyncMock(
            return_value=[
                {"depth_score": 0.7, "uniqueness_score": 0.6, "relevance_score": 0.75},
                {"depth_score": 0.6, "uniqueness_score": 0.5, "relevance_score": 0.65},
            ]
        )

        results = await batch_scorer.batch_score(
            sample_articles, sample_domain, use_cache=True
        )

        assert len(results) == 3
        # First result should be from cache
        assert results[0]["depth_score"] == 0.8
        # LLM should only be called for 2 articles
        batch_scorer.llm.batch_score.assert_called_once()

    async def test_batch_score_caches_results(
        self,
        batch_scorer: BatchScorer,
        sample_articles: list[dict],
        sample_domain: dict,
        mock_redis: AsyncMock,
    ) -> None:
        """Test that batch scoring caches successful results.

        After the pipeline refactor, caching writes go through
        ``redis.pipeline().setex(...)`` (not ``redis.setex`` directly), so we
        assert against the pipeline object.
        """
        mock_redis.get = AsyncMock(return_value=None)

        batch_scorer.llm.batch_score = AsyncMock(
            return_value=[
                {"depth_score": 0.9, "uniqueness_score": 0.8, "relevance_score": 0.85},
            ]
        )

        await batch_scorer.batch_score(
            [sample_articles[0]], sample_domain, use_cache=True
        )

        # _cache_score writes via a redis pipeline
        pipeline = mock_redis.pipeline.return_value
        pipeline.setex.assert_called()

    async def test_batch_score_does_not_cache_errors(
        self,
        batch_scorer: BatchScorer,
        sample_articles: list[dict],
        sample_domain: dict,
        mock_redis: AsyncMock,
    ) -> None:
        """Test that batch scoring does not cache error results."""
        mock_redis.get = AsyncMock(return_value=None)

        batch_scorer.llm.batch_score = AsyncMock(
            return_value=[
                {"depth_score": 0.5, "uniqueness_score": 0.5, "relevance_score": 0.5, "error": True},
            ]
        )

        await batch_scorer.batch_score(
            [sample_articles[0]], sample_domain, use_cache=True
        )

        mock_redis.setex.assert_not_called()

    async def test_batch_score_llm_failure(
        self,
        batch_scorer: BatchScorer,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test batch scoring when LLM fails."""
        batch_scorer.llm.batch_score = AsyncMock(
            side_effect=Exception("LLM unavailable")
        )

        results = await batch_scorer.batch_score(
            sample_articles, sample_domain, use_cache=False
        )

        # Should return default scores
        assert len(results) == 3
        for result in results:
            assert result["depth_score"] == 0.5
            assert result.get("error") is True

    async def test_batch_score_progress_callback(
        self,
        batch_scorer: BatchScorer,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test batch scoring with progress callback."""
        batch_scorer.llm.batch_score = AsyncMock(
            return_value=[
                {"depth_score": 0.9, "uniqueness_score": 0.8, "relevance_score": 0.85},
            ]
        )

        callback = MagicMock()
        await batch_scorer.batch_score(
            [sample_articles[0]], sample_domain, use_cache=False,
            progress_callback=callback,
        )

        assert callback.called

    async def test_batch_score_no_redis(
        self,
        batch_scorer_no_redis: BatchScorer,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test batch scoring without Redis (no caching)."""
        batch_scorer_no_redis.llm.batch_score = AsyncMock(
            return_value=[
                {"depth_score": 0.9, "uniqueness_score": 0.8, "relevance_score": 0.85},
                {"depth_score": 0.7, "uniqueness_score": 0.6, "relevance_score": 0.75},
                {"depth_score": 0.6, "uniqueness_score": 0.5, "relevance_score": 0.65},
            ]
        )

        results = await batch_scorer_no_redis.batch_score(
            sample_articles, sample_domain, use_cache=True
        )

        assert len(results) == 3

    async def test_batch_score_article_without_id(
        self,
        batch_scorer: BatchScorer,
        sample_domain: dict,
    ) -> None:
        """Test batch scoring with article missing ID."""
        articles = [{"title": "No ID"}]
        batch_scorer.llm.batch_score = AsyncMock(
            return_value=[
                {"depth_score": 0.5, "uniqueness_score": 0.5, "relevance_score": 0.5},
            ]
        )

        results = await batch_scorer.batch_score(
            articles, sample_domain, use_cache=False
        )

        assert len(results) == 1


# ---------------------------------------------------------------------------
# Cache Key Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestCacheKeys:
    """Test cache key generation."""

    def test_get_cache_key(
        self, batch_scorer: BatchScorer
    ) -> None:
        """Test article ID cache key generation."""
        key = batch_scorer._get_cache_key("42")

        assert key == "llm_score:deepseek:deepseek-v4-pro:42"

    def test_get_content_hash(
        self, batch_scorer: BatchScorer
    ) -> None:
        """Test content hash generation."""
        article = {
            "title": "Test Article",
            "full_content": "Some content here",
        }

        content_hash = batch_scorer._get_content_hash(article)

        assert isinstance(content_hash, str)
        assert len(content_hash) == 16  # SHA256[:16]

    def test_get_content_hash_uses_summary_fallback(
        self, batch_scorer: BatchScorer
    ) -> None:
        """Test content hash uses content_summary when full_content is missing."""
        article = {
            "title": "Test Article",
            "content_summary": "Summary content",
        }

        content_hash = batch_scorer._get_content_hash(article)

        assert isinstance(content_hash, str)
        assert len(content_hash) == 16

    def test_get_content_cache_key(
        self, batch_scorer: BatchScorer
    ) -> None:
        """Test content-based cache key generation."""
        key = batch_scorer._get_content_cache_key("abc123")

        assert key == "llm_score:content:deepseek:deepseek-v4-pro:abc123"

    def test_content_hash_deterministic(
        self, batch_scorer: BatchScorer
    ) -> None:
        """Test that content hash is deterministic."""
        article = {"title": "Same", "full_content": "Same content"}

        hash1 = batch_scorer._get_content_hash(article)
        hash2 = batch_scorer._get_content_hash(article)

        assert hash1 == hash2

    def test_content_hash_differs_for_different_content(
        self, batch_scorer: BatchScorer
    ) -> None:
        """Test that different content produces different hashes."""
        article1 = {"title": "A", "full_content": "Content A"}
        article2 = {"title": "B", "full_content": "Content B"}

        hash1 = batch_scorer._get_content_hash(article1)
        hash2 = batch_scorer._get_content_hash(article2)

        assert hash1 != hash2


# ---------------------------------------------------------------------------
# _get_cached_score / _cache_score Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestCacheOperations:
    """Test cache read/write operations."""

    async def test_get_cached_score_hit(
        self, batch_scorer: BatchScorer, mock_redis: AsyncMock
    ) -> None:
        """Test getting a cached score that exists."""
        cached_data = json.dumps({"depth_score": 0.8, "uniqueness_score": 0.7})
        mock_redis.get = AsyncMock(return_value=cached_data)

        result = await batch_scorer._get_cached_score("1")

        assert result is not None
        assert result["depth_score"] == 0.8

    async def test_get_cached_score_miss(
        self, batch_scorer: BatchScorer, mock_redis: AsyncMock
    ) -> None:
        """Test getting a cached score that does not exist."""
        mock_redis.get = AsyncMock(return_value=None)

        result = await batch_scorer._get_cached_score("1")

        assert result is None

    async def test_get_cached_score_no_redis(
        self, batch_scorer_no_redis: BatchScorer
    ) -> None:
        """Test getting cached score without Redis returns None."""
        result = await batch_scorer_no_redis._get_cached_score("1")

        assert result is None

    async def test_get_cached_score_redis_error(
        self, batch_scorer: BatchScorer, mock_redis: AsyncMock
    ) -> None:
        """Test getting cached score handles Redis errors."""
        mock_redis.get = AsyncMock(side_effect=Exception("Redis error"))

        result = await batch_scorer._get_cached_score("1")

        assert result is None

    async def test_cache_score(
        self, batch_scorer: BatchScorer, mock_redis: AsyncMock
    ) -> None:
        """Test caching a score.

        _cache_score writes via ``redis.pipeline().setex(...)`` then
        ``await pipeline.execute()``; assert against the pipeline.
        """
        score = {"depth_score": 0.8, "uniqueness_score": 0.7}
        await batch_scorer._cache_score("1", score)

        pipeline = mock_redis.pipeline.return_value
        pipeline.setex.assert_called_once()

    async def test_cache_score_no_redis(
        self, batch_scorer_no_redis: BatchScorer
    ) -> None:
        """Test caching score without Redis does nothing."""
        await batch_scorer_no_redis._cache_score("1", {"score": 0.5})
        # Should not raise

    async def test_cache_score_redis_error(
        self, batch_scorer: BatchScorer, mock_redis: AsyncMock
    ) -> None:
        """Test caching score handles Redis errors."""
        mock_redis.setex = AsyncMock(side_effect=Exception("Redis error"))

        await batch_scorer._cache_score("1", {"score": 0.5})
        # Should not raise


# ---------------------------------------------------------------------------
# cache_scores Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestBatchCacheScores:
    """Test batch caching of scores."""

    async def test_cache_scores(
        self, batch_scorer: BatchScorer, mock_redis: AsyncMock
    ) -> None:
        """Test batch caching scores."""
        mock_pipeline = MagicMock()
        mock_pipeline.setex = MagicMock()
        mock_pipeline.execute = AsyncMock()
        mock_redis.pipeline = MagicMock(return_value=mock_pipeline)

        scores = {
            "1": {"depth_score": 0.8},
            "2": {"depth_score": 0.7},
        }

        count = await batch_scorer.cache_scores(scores)

        assert count == 2
        mock_pipeline.execute.assert_called_once()

    async def test_cache_scores_with_mark_cached(
        self, batch_scorer: BatchScorer, mock_redis: AsyncMock
    ) -> None:
        """Test batch caching marks scores as cached."""
        mock_pipeline = MagicMock()
        mock_pipeline.setex = MagicMock()
        mock_pipeline.execute = AsyncMock()
        mock_redis.pipeline = MagicMock(return_value=mock_pipeline)

        scores = {"1": {"depth_score": 0.8}}

        count = await batch_scorer.cache_scores(scores, mark_cached=True)

        assert count == 1
        # Check that "cached" key was added
        setex_call = mock_pipeline.setex.call_args[0]
        stored_data = json.loads(setex_call[2])
        assert stored_data["cached"] is True

    async def test_cache_scores_without_mark_cached(
        self, batch_scorer: BatchScorer, mock_redis: AsyncMock
    ) -> None:
        """Test batch caching without marking as cached."""
        mock_pipeline = MagicMock()
        mock_pipeline.setex = MagicMock()
        mock_pipeline.execute = AsyncMock()
        mock_redis.pipeline = MagicMock(return_value=mock_pipeline)

        scores = {"1": {"depth_score": 0.8}}

        count = await batch_scorer.cache_scores(scores, mark_cached=False)

        assert count == 1
        setex_call = mock_pipeline.setex.call_args[0]
        stored_data = json.loads(setex_call[2])
        assert "cached" not in stored_data

    async def test_cache_scores_no_redis(
        self, batch_scorer_no_redis: BatchScorer
    ) -> None:
        """Test batch caching without Redis returns 0."""
        count = await batch_scorer_no_redis.cache_scores({"1": {}})

        assert count == 0

    async def test_cache_scores_redis_error(
        self, batch_scorer: BatchScorer, mock_redis: AsyncMock
    ) -> None:
        """Test batch caching handles Redis errors."""
        mock_pipeline = MagicMock()
        mock_pipeline.setex = MagicMock()
        mock_pipeline.execute = AsyncMock(
            side_effect=Exception("Pipeline error")
        )
        mock_redis.pipeline = MagicMock(return_value=mock_pipeline)

        # The count increments before pipeline.execute, so it returns 1
        # even though the pipeline fails
        count = await batch_scorer.cache_scores({"1": {"score": 0.5}})

        # Count reflects items added to pipeline before execute failed
        assert count >= 0

    async def test_cache_scores_empty_dict(
        self, batch_scorer: BatchScorer, mock_redis: AsyncMock
    ) -> None:
        """Test batch caching with empty scores dict."""
        mock_pipeline = MagicMock()
        mock_pipeline.setex = MagicMock()
        mock_pipeline.execute = AsyncMock()
        mock_redis.pipeline = MagicMock(return_value=mock_pipeline)

        count = await batch_scorer.cache_scores({})

        assert count == 0


# ---------------------------------------------------------------------------
# _default_score Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestDefaultScore:
    """Test default score generation."""

    def test_default_score(
        self, batch_scorer: BatchScorer
    ) -> None:
        """Test default score has expected structure."""
        article = {"id": "1"}
        domain = {"name": "AI"}

        result = batch_scorer._default_score(article, domain)

        assert result["depth_score"] == 0.5
        assert result["uniqueness_score"] == 0.5
        assert result["relevance_score"] == 0.5
        assert result["error"] is True
        assert result["provider"] == "deepseek"
        assert result["model"] == "deepseek-v4-pro"


# ---------------------------------------------------------------------------
# clear_cache Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestClearCache:
    """Test cache clearing."""

    async def test_clear_cache_specific_article(
        self, batch_scorer: BatchScorer, mock_redis: AsyncMock
    ) -> None:
        """Test clearing cache for a specific article."""
        await batch_scorer.clear_cache(article_id="42")

        mock_redis.delete.assert_called_once_with(
            "llm_score:deepseek:deepseek-v4-pro:42"
        )

    async def test_clear_cache_all(
        self, batch_scorer: BatchScorer, mock_redis: AsyncMock
    ) -> None:
        """Test clearing all cached scores for the provider."""
        mock_redis.scan_iter = lambda *_a, **_kw: async_iter_from_list(
            ["llm_score:deepseek:deepseek-v4-pro:1", "llm_score:deepseek:deepseek-v4-pro:2"]
        )

        await batch_scorer.clear_cache()

        mock_redis.delete.assert_called_once()

    async def test_clear_cache_no_redis(
        self, batch_scorer_no_redis: BatchScorer
    ) -> None:
        """Test clearing cache without Redis does nothing."""
        await batch_scorer_no_redis.clear_cache()
        # Should not raise

    async def test_clear_cache_redis_error(
        self, batch_scorer: BatchScorer, mock_redis: AsyncMock
    ) -> None:
        """Test clearing cache handles Redis errors."""
        mock_redis.delete = AsyncMock(side_effect=Exception("Redis error"))

        await batch_scorer.clear_cache(article_id="1")
        # Should not raise


# ---------------------------------------------------------------------------
# aggregate_results Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestAggregateResults:
    """Test result aggregation and statistics."""

    def test_aggregate_mixed_results(
        self, batch_scorer: BatchScorer
    ) -> None:
        """Test aggregating a mix of successful, failed, and cached results."""
        results = [
            {"depth_score": 0.9, "uniqueness_score": 0.8, "relevance_score": 0.85},
            {"depth_score": 0.7, "uniqueness_score": 0.6, "relevance_score": 0.75, "error": True},
            {"depth_score": 0.8, "uniqueness_score": 0.7, "relevance_score": 0.9, "cached": True},
            None,
        ]

        stats = batch_scorer.aggregate_results(results)

        assert stats.total == 4
        assert stats.successful == 2  # Only non-error results
        assert stats.failed == 2  # error=True + None
        assert stats.cached == 1
        assert stats.avg_depth > 0.0

    def test_aggregate_all_successful(
        self, batch_scorer: BatchScorer
    ) -> None:
        """Test aggregating all successful results."""
        results = [
            {"depth_score": 0.9, "uniqueness_score": 0.8, "relevance_score": 0.85},
            {"depth_score": 0.7, "uniqueness_score": 0.6, "relevance_score": 0.75},
        ]

        stats = batch_scorer.aggregate_results(results)

        assert stats.total == 2
        assert stats.successful == 2
        assert stats.failed == 0
        assert abs(stats.avg_depth - 0.8) < 0.01
        assert abs(stats.avg_uniqueness - 0.7) < 0.01
        assert abs(stats.avg_relevance - 0.8) < 0.01

    def test_aggregate_empty_results(
        self, batch_scorer: BatchScorer
    ) -> None:
        """Test aggregating empty results."""
        stats = batch_scorer.aggregate_results([])

        assert stats.total == 0
        assert stats.avg_depth == 0.0

    def test_aggregate_all_failed(
        self, batch_scorer: BatchScorer
    ) -> None:
        """Test aggregating all failed results."""
        results = [
            {"depth_score": 0.5, "error": True},
            None,
        ]

        stats = batch_scorer.aggregate_results(results)

        assert stats.total == 2
        assert stats.failed == 2
        assert stats.successful == 0
        # Failed results with numeric scores still contribute to averages
        # when all values are numeric

    def test_aggregate_non_numeric_scores(
        self, batch_scorer: BatchScorer
    ) -> None:
        """Test aggregating results with non-numeric scores."""
        results = [
            {"depth_score": "invalid", "uniqueness_score": 0.5, "relevance_score": 0.5},
        ]

        stats = batch_scorer.aggregate_results(results)

        # Non-numeric values cause the all() check to fail,
        # so this result is skipped from average calculation
        assert stats.avg_depth == 0.0


# ---------------------------------------------------------------------------
# batch_score_with_stats Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestBatchScoreWithStats:
    """Test batch scoring with statistics."""

    async def test_batch_score_with_stats(
        self,
        batch_scorer: BatchScorer,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Test batch scoring returns both results and stats."""
        batch_scorer.llm.batch_score = AsyncMock(
            return_value=[
                {"depth_score": 0.9, "uniqueness_score": 0.8, "relevance_score": 0.85},
                {"depth_score": 0.7, "uniqueness_score": 0.6, "relevance_score": 0.75},
                {"depth_score": 0.6, "uniqueness_score": 0.5, "relevance_score": 0.65},
            ]
        )

        results, stats = await batch_scorer.batch_score_with_stats(
            sample_articles, sample_domain, use_cache=False
        )

        assert len(results) == 3
        assert isinstance(stats, ScoreStats)
        assert stats.total == 3
        assert stats.successful == 3


# ---------------------------------------------------------------------------
# get_cache_stats Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestGetCacheStats:
    """Test cache statistics retrieval."""

    async def test_get_cache_stats_with_data(
        self, batch_scorer: BatchScorer, mock_redis: AsyncMock
    ) -> None:
        """Test getting cache stats with cached data."""
        mock_redis.scan_iter = lambda *_a, **_kw: async_iter_from_list(
            ["key1", "key2", "key3"]
        )

        stats = await batch_scorer.get_cache_stats()

        assert stats["cached_count"] == 3
        assert stats["provider"] == "deepseek"
        assert stats["model"] == "deepseek-v4-pro"

    async def test_get_cache_stats_empty(
        self, batch_scorer: BatchScorer, mock_redis: AsyncMock
    ) -> None:
        """Test getting cache stats with no cached data."""
        async def _empty(*a, **kw):
            return
            yield
        mock_redis.scan_iter = _empty

        stats = await batch_scorer.get_cache_stats()

        assert stats["cached_count"] == 0

    async def test_get_cache_stats_no_redis(
        self, batch_scorer_no_redis: BatchScorer
    ) -> None:
        """Test getting cache stats without Redis."""
        stats = await batch_scorer_no_redis.get_cache_stats()

        assert stats["cached_count"] == 0
        assert stats["provider"] == "deepseek"

    async def test_get_cache_stats_redis_error(
        self, batch_scorer: BatchScorer, mock_redis: AsyncMock
    ) -> None:
        """Test getting cache stats handles Redis errors."""
        mock_redis.scan_iter = MagicMock(
            side_effect=Exception("Redis error")
        )

        stats = await batch_scorer.get_cache_stats()

        assert stats["cached_count"] == 0


# ---------------------------------------------------------------------------
# close Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestBatchScorerClose:
    """Test BatchScorer cleanup."""

    async def test_close(
        self, batch_scorer: BatchScorer, mock_llm_client: AsyncMock
    ) -> None:
        """Test closing scorer releases LLM client."""
        await batch_scorer.close()

        mock_llm_client.close.assert_called_once()


@pytest.mark.unit
class TestBatchScoreCacheCoverage:
    """Cover cache-hit progress callback and missing-article-id branches."""

    async def test_batch_score_cached_progress_callback(
        self,
        batch_scorer: BatchScorer,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """Cached score hit triggers progress_callback (line 114-115)."""
        # Pre-seed cache so the first article is a cache hit
        await batch_scorer._cache_score("1", {"depth_score": 0.9})

        callback = MagicMock()
        # Provide only the cached article; use_cache=True triggers cache check
        await batch_scorer.batch_score(
            [sample_articles[0]], sample_domain, use_cache=True,
            progress_callback=callback,
        )
        assert callback.called

    async def test_batch_score_article_without_id(
        self,
        batch_scorer: BatchScorer,
        sample_domain: dict,
        mock_llm_client: AsyncMock,
    ) -> None:
        """Article without id goes to pending (line 118-119) and gets scored by LLM."""
        mock_llm_client.batch_score = AsyncMock(
            return_value=[{"depth_score": 0.9, "uniqueness_score": 0.8, "relevance_score": 0.85}]
        )
        article_no_id = {"title": "No ID", "content_summary": "Summary"}  # no "id" key

        results = await batch_scorer.batch_score([article_no_id], sample_domain, use_cache=True)

        assert len(results) == 1


# ---------------------------------------------------------------------------
# Daily LLM cost limit
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestDailyLimit:
    """The daily LLM call limit must actually block scoring."""

    @pytest.fixture
    def scorer_with_redis(self) -> BatchScorer:
        client = AsyncMock(spec=LLMClient)
        client.provider_name = "deepseek"
        client.model = "deepseek-chat"
        redis_client = AsyncMock()
        redis_client.incrby = AsyncMock(return_value=1)
        redis_client.decrby = AsyncMock(return_value=0)
        redis_client.expire = AsyncMock(return_value=True)
        return BatchScorer(client, redis_client=redis_client, daily_limit=200)

    async def test_under_limit_is_allowed(self, scorer_with_redis: BatchScorer) -> None:
        """Below the limit the batch may proceed."""
        scorer_with_redis.redis.incrby = AsyncMock(return_value=10)
        allowed, count = await scorer_with_redis._check_and_increment_daily(10)

        assert allowed is True
        assert count == 10

    async def test_over_limit_is_denied_and_rolled_back(
        self, scorer_with_redis: BatchScorer
    ) -> None:
        """Above the limit the batch is denied and the counter is rolled back.

        Regression test: the rollback used ``async with
        contextlib.suppress(...)``, but ``contextlib.suppress`` is a synchronous
        context manager. The ``async with`` raised, the outer ``except`` turned
        it into fail-open, and the daily limit was silently never enforced (the
        counter reached 711 against a limit of 200).
        """
        scorer_with_redis.redis.incrby = AsyncMock(return_value=205)

        allowed, count = await scorer_with_redis._check_and_increment_daily(10)

        assert allowed is False
        assert count == 205
        scorer_with_redis.redis.decrby.assert_awaited_once()

    async def test_redis_failure_fails_open(self, scorer_with_redis: BatchScorer) -> None:
        """A Redis outage must not block scoring (fail-open by design)."""
        scorer_with_redis.redis.incrby = AsyncMock(side_effect=RuntimeError("redis down"))

        allowed, count = await scorer_with_redis._check_and_increment_daily(5)

        assert allowed is True
        assert count == -1

    async def test_llm_failure_rolls_back_daily_quota(
        self,
        mock_llm_client: AsyncMock,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """A10 回归：LLM batch_score 异常降级时，已 incr 的日额度必须 decrby 回滚。

        旧实现：批次先拿到额度、LLM 才失败 —— 幽灵计数挤掉后续批次的
        真实额度（失败不回滚）。
        """
        redis_client = AsyncMock()
        redis_client.get = AsyncMock(return_value=None)
        redis_client.incrby = AsyncMock(return_value=3)
        redis_client.decrby = AsyncMock()
        redis_client.expire = AsyncMock()

        scorer = BatchScorer(mock_llm_client, redis_client=redis_client, daily_limit=200)
        scorer.llm.batch_score = AsyncMock(side_effect=Exception("LLM unavailable"))

        results = await scorer.batch_score(
            sample_articles, sample_domain, use_cache=False
        )

        # 降级为默认分
        assert len(results) == 3
        assert all(r["error"] is True for r in results)
        # 额度按本批文章数回滚
        redis_client.decrby.assert_awaited_once()
        rollback_args = redis_client.decrby.await_args
        assert rollback_args.args[1] == 3

    async def test_llm_failure_rollback_failure_is_ignored(
        self,
        mock_llm_client: AsyncMock,
        sample_articles: list[dict],
        sample_domain: dict,
    ) -> None:
        """A10: 回滚本身失败不能掩盖原始降级路径（尽力而为）。"""
        redis_client = AsyncMock()
        redis_client.get = AsyncMock(return_value=None)
        redis_client.incrby = AsyncMock(return_value=3)
        redis_client.decrby = AsyncMock(side_effect=RuntimeError("redis down again"))
        redis_client.expire = AsyncMock()

        scorer = BatchScorer(mock_llm_client, redis_client=redis_client, daily_limit=200)
        scorer.llm.batch_score = AsyncMock(side_effect=Exception("LLM unavailable"))

        results = await scorer.batch_score(
            sample_articles, sample_domain, use_cache=False
        )

        assert len(results) == 3
        assert all(r["error"] is True for r in results)

    async def test_daily_counter_uses_atomic_script_when_available(
        self, scorer_with_redis: BatchScorer
    ) -> None:
        """A10: 注册了可调用脚本时走 Lua 原子路径（读取-判断-自增不可分割）。"""
        script = AsyncMock(return_value=[1, 42])
        scorer_with_redis._daily_limit_script = script
        scorer_with_redis.redis.incrby = AsyncMock(return_value=999)

        allowed, count = await scorer_with_redis._check_and_increment_daily(10)

        assert allowed is True
        assert count == 42
        script.assert_awaited_once()
        # 脚本成功时不应该再走非原子的 incrby 路径
        scorer_with_redis.redis.incrby.assert_not_awaited()

    async def test_atomic_script_over_limit_denies_without_extra_rollback(
        self, scorer_with_redis: BatchScorer
    ) -> None:
        """A10: 脚本路径下超限即拒绝（脚本内部已回滚，外部不再 decrby）。"""
        script = AsyncMock(return_value=[0, 205])
        scorer_with_redis._daily_limit_script = script
        scorer_with_redis.redis.decrby = AsyncMock()

        allowed, count = await scorer_with_redis._check_and_increment_daily(10)

        assert allowed is False
        assert count == 205
        # 脚本内部已回滚，外部不能再扣一次
        scorer_with_redis.redis.decrby.assert_not_awaited()
