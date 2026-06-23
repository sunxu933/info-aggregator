"""
Tests for Score Cache - Redis-based caching for scoring results.

Caches Stage 1, Stage 2, and aggregated scores with TTL management,
invalidation, cache warming, and statistics. All Redis calls are mocked.
"""

import json
from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.scoring.cache import ScoreCache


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
def mock_redis() -> AsyncMock:
    """Mock Redis client."""
    redis = AsyncMock()
    redis.get = AsyncMock(return_value=None)
    redis.setex = AsyncMock()
    redis.delete = AsyncMock()
    # scan_iter must return an async iterable
    async def _empty_async_iter(*args, **kwargs):
        return
        yield  # make it an async generator
    redis.scan_iter = _empty_async_iter
    redis.pipeline = MagicMock()
    return redis


@pytest.fixture
def cache(mock_redis: AsyncMock) -> ScoreCache:
    """ScoreCache with mocked Redis."""
    return ScoreCache(redis_client=mock_redis)


@pytest.fixture
def cache_no_redis() -> ScoreCache:
    """ScoreCache without Redis client."""
    return ScoreCache(redis_client=None)


# ---------------------------------------------------------------------------
# Initialization Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestScoreCacheInit:
    """Test ScoreCache initialization."""

    def test_with_redis(self, mock_redis: AsyncMock) -> None:
        """Test cache with Redis client."""
        c = ScoreCache(redis_client=mock_redis)
        assert c.redis is mock_redis

    def test_without_redis(self) -> None:
        """Test cache without Redis client."""
        c = ScoreCache(redis_client=None)
        assert c.redis is None

    def test_ttl_constants(self) -> None:
        """Test TTL constants are set correctly."""
        assert ScoreCache.STAGE1_TTL == timedelta(hours=24)
        assert ScoreCache.STAGE2_TTL == timedelta(days=7)
        assert ScoreCache.AGGREGATED_TTL == timedelta(hours=12)

    def test_prefix_constants(self) -> None:
        """Test cache key prefix constants."""
        assert ScoreCache.STAGE1_PREFIX == "score:stage1"
        assert ScoreCache.STAGE2_PREFIX == "score:stage2"
        assert ScoreCache.AGGREGATED_PREFIX == "score:aggregated"


# ---------------------------------------------------------------------------
# _make_key Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestMakeKey:
    """Test cache key generation."""

    def test_make_key_stage1(self, cache: ScoreCache) -> None:
        """Test stage 1 cache key generation."""
        key = cache._make_key(ScoreCache.STAGE1_PREFIX, 42)
        assert key == "score:stage1:42"

    def test_make_key_stage2(self, cache: ScoreCache) -> None:
        """Test stage 2 cache key generation."""
        key = cache._make_key(ScoreCache.STAGE2_PREFIX, 99)
        assert key == "score:stage2:99"

    def test_make_key_aggregated(self, cache: ScoreCache) -> None:
        """Test aggregated cache key generation."""
        key = cache._make_key(ScoreCache.AGGREGATED_PREFIX, 1)
        assert key == "score:aggregated:1"

    def test_make_key_custom_prefix(self, cache: ScoreCache) -> None:
        """Test key generation with a custom prefix."""
        key = cache._make_key("custom:prefix", 7)
        assert key == "custom:prefix:7"

    def test_make_key_zero_article_id(self, cache: ScoreCache) -> None:
        """Test key generation with article_id of 0."""
        key = cache._make_key(ScoreCache.STAGE1_PREFIX, 0)
        assert key == "score:stage1:0"

    def test_make_key_large_article_id(self, cache: ScoreCache) -> None:
        """Test key generation with a large article_id."""
        key = cache._make_key(ScoreCache.AGGREGATED_PREFIX, 999999)
        assert key == "score:aggregated:999999"


# ---------------------------------------------------------------------------
# get_score / set_score Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestGetSetScore:
    """Test aggregated score caching."""

    async def test_set_and_get_score(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test setting and getting aggregated score."""
        score_data = {"stage1_score": 0.8, "final_score": 0.75}
        mock_redis.get = AsyncMock(
            return_value=json.dumps(score_data, ensure_ascii=False)
        )

        await cache.set_score(1, score_data)
        result = await cache.get_score(1)

        assert result is not None
        assert result["stage1_score"] == 0.8
        assert result["final_score"] == 0.75

    async def test_get_score_not_cached(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test getting score that is not cached."""
        mock_redis.get = AsyncMock(return_value=None)

        result = await cache.get_score(1)

        assert result is None

    async def test_get_score_no_redis(self, cache_no_redis: ScoreCache) -> None:
        """Test getting score without Redis returns None."""
        result = await cache_no_redis.get_score(1)

        assert result is None

    async def test_set_score_no_redis(self, cache_no_redis: ScoreCache) -> None:
        """Test setting score without Redis does nothing."""
        await cache_no_redis.set_score(1, {"score": 0.5})
        # Should not raise

    async def test_set_score_uses_correct_ttl(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test that set_score uses AGGREGATED_TTL."""
        await cache.set_score(1, {"score": 0.5})

        call_args = mock_redis.setex.call_args
        ttl_seconds = call_args[0][1]
        assert ttl_seconds == int(timedelta(hours=12).total_seconds())

    async def test_get_score_redis_error(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test get_score handles Redis errors gracefully."""
        mock_redis.get = AsyncMock(side_effect=Exception("Redis error"))

        result = await cache.get_score(1)

        assert result is None

    async def test_set_score_redis_error(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test set_score handles Redis errors gracefully."""
        mock_redis.setex = AsyncMock(side_effect=Exception("Redis error"))

        await cache.set_score(1, {"score": 0.5})
        # Should not raise

    async def test_set_score_stores_correct_key(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test that set_score stores data under the aggregated key."""
        await cache.set_score(42, {"score": 0.5})

        call_args = mock_redis.setex.call_args[0]
        assert call_args[0] == "score:aggregated:42"

    async def test_set_score_serializes_json(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test that set_score serializes score data as JSON."""
        score_data = {"stage1_score": 0.8, "final_score": 0.75}
        await cache.set_score(1, score_data)

        call_args = mock_redis.setex.call_args[0]
        stored = json.loads(call_args[2])
        assert stored == score_data

    async def test_get_score_no_redis_returns_none_immediately(
        self, cache_no_redis: ScoreCache
    ) -> None:
        """Test get_score returns None without attempting any Redis call."""
        result = await cache_no_redis.get_score(999)
        assert result is None


# ---------------------------------------------------------------------------
# get_stage1_score / set_stage1_score Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestStage1Score:
    """Test stage 1 score caching."""

    async def test_set_and_get_stage1_score(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test setting and getting stage 1 score."""
        # set_stage1_score stores in STAGE1_PREFIX key
        await cache.set_stage1_score(1, 0.8, 0.7, 0.6, 0.7)

        # get_stage1_score reads from AGGREGATED_PREFIX key
        # Since they use different keys, we need to mock accordingly
        mock_redis.get = AsyncMock(return_value=None)
        result = await cache.get_stage1_score(1)
        assert result is None

    async def test_get_stage1_score_from_aggregated(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test getting stage1 score from aggregated cache."""
        aggregated_data = {"stage1_score": 0.75, "final_score": 0.8}
        mock_redis.get = AsyncMock(
            return_value=json.dumps(aggregated_data, ensure_ascii=False)
        )

        result = await cache.get_stage1_score(1)

        assert result == 0.75

    async def test_set_stage1_score_stores_all_dimensions(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test that set_stage1_score stores all score dimensions."""
        await cache.set_stage1_score(42, 0.8, 0.7, 0.6, 0.7)

        call_args = mock_redis.setex.call_args
        stored_data = json.loads(call_args[0][2])
        assert stored_data["relevance"] == 0.8
        assert stored_data["timeliness"] == 0.7
        assert stored_data["heuristic"] == 0.6
        assert stored_data["aggregated"] == 0.7

    async def test_set_stage1_score_uses_correct_ttl(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test that set_stage1_score uses STAGE1_TTL."""
        await cache.set_stage1_score(1, 0.5, 0.5, 0.5, 0.5)

        call_args = mock_redis.setex.call_args
        ttl_seconds = call_args[0][1]
        assert ttl_seconds == int(timedelta(hours=24).total_seconds())

    async def test_set_stage1_score_no_redis(
        self, cache_no_redis: ScoreCache
    ) -> None:
        """Test set_stage1_score without Redis does nothing."""
        await cache_no_redis.set_stage1_score(1, 0.5, 0.5, 0.5, 0.5)
        # Should not raise

    async def test_set_stage1_score_redis_error(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test set_stage1_score handles Redis errors gracefully."""
        mock_redis.setex = AsyncMock(side_effect=Exception("Redis error"))

        await cache.set_stage1_score(1, 0.5, 0.5, 0.5, 0.5)
        # Should not raise

    async def test_get_stage1_score_no_redis(
        self, cache_no_redis: ScoreCache
    ) -> None:
        """Test get_stage1_score without Redis returns None."""
        result = await cache_no_redis.get_stage1_score(1)
        assert result is None

    async def test_get_stage1_score_cached_without_stage1_key(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test get_stage1_score when aggregated cache has no stage1_score key."""
        aggregated_data = {"final_score": 0.8}
        mock_redis.get = AsyncMock(
            return_value=json.dumps(aggregated_data, ensure_ascii=False)
        )

        result = await cache.get_stage1_score(1)

        assert result is None

    async def test_get_stage1_score_uses_get_score(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test get_stage1_score reads from the aggregated key via get_score."""
        aggregated_data = {"stage1_score": 0.65, "other": "data"}
        mock_redis.get = AsyncMock(
            return_value=json.dumps(aggregated_data, ensure_ascii=False)
        )

        result = await cache.get_stage1_score(5)

        mock_redis.get.assert_called_once_with("score:aggregated:5")
        assert result == 0.65

    async def test_set_stage1_score_stores_correct_key(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test that set_stage1_score stores data under the stage1 key."""
        await cache.set_stage1_score(10, 0.8, 0.7, 0.6, 0.7)

        call_args = mock_redis.setex.call_args[0]
        assert call_args[0] == "score:stage1:10"


# ---------------------------------------------------------------------------
# get_stage2_score / set_stage2_score Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestStage2Score:
    """Test stage 2 score caching."""

    async def test_set_and_get_stage2_score(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test setting and getting stage 2 score."""
        await cache.set_stage2_score(1, 0.9, 0.8, 0.85, 0.9, "Good article")

        # Mock get to return the stored data
        stored_data = {
            "depth": 0.9,
            "uniqueness": 0.8,
            "relevance": 0.85,
            "confidence": 0.9,
            "reasoning": "Good article",
        }
        mock_redis.get = AsyncMock(
            return_value=json.dumps(stored_data, ensure_ascii=False, default=str)
        )

        result = await cache.get_stage2_score(1)

        assert result is not None
        assert result["depth"] == 0.9
        assert result["uniqueness"] == 0.8
        assert result["relevance"] == 0.85
        assert result["confidence"] == 0.9
        assert result["reasoning"] == "Good article"

    async def test_get_stage2_score_not_cached(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test getting stage 2 score that is not cached."""
        mock_redis.get = AsyncMock(return_value=None)

        result = await cache.get_stage2_score(1)

        assert result is None

    async def test_get_stage2_score_no_redis(
        self, cache_no_redis: ScoreCache
    ) -> None:
        """Test getting stage 2 score without Redis."""
        result = await cache_no_redis.get_stage2_score(1)

        assert result is None

    async def test_set_stage2_score_stores_all_dimensions(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test that set_stage2_score stores all dimensions."""
        await cache.set_stage2_score(42, 0.9, 0.8, 0.85, 0.9, "Reasoning text")

        call_args = mock_redis.setex.call_args
        stored_data = json.loads(call_args[0][2])
        assert stored_data["depth"] == 0.9
        assert stored_data["uniqueness"] == 0.8
        assert stored_data["relevance"] == 0.85
        assert stored_data["confidence"] == 0.9
        assert stored_data["reasoning"] == "Reasoning text"

    async def test_set_stage2_score_without_reasoning(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test set_stage2_score with None reasoning."""
        await cache.set_stage2_score(1, 0.9, 0.8, 0.85, 0.9, None)

        call_args = mock_redis.setex.call_args
        stored_data = json.loads(call_args[0][2])
        assert stored_data["reasoning"] is None

    async def test_set_stage2_score_uses_correct_ttl(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test that set_stage2_score uses STAGE2_TTL."""
        await cache.set_stage2_score(1, 0.5, 0.5, 0.5, 0.5)

        call_args = mock_redis.setex.call_args
        ttl_seconds = call_args[0][1]
        assert ttl_seconds == int(timedelta(days=7).total_seconds())

    async def test_set_stage2_score_no_redis(
        self, cache_no_redis: ScoreCache
    ) -> None:
        """Test set_stage2_score without Redis does nothing."""
        await cache_no_redis.set_stage2_score(1, 0.5, 0.5, 0.5, 0.5)
        # Should not raise

    async def test_get_stage2_score_redis_error(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test get_stage2_score handles Redis errors gracefully."""
        mock_redis.get = AsyncMock(side_effect=Exception("Redis error"))

        result = await cache.get_stage2_score(1)

        assert result is None

    async def test_set_stage2_score_redis_error(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test set_stage2_score handles Redis errors gracefully."""
        mock_redis.setex = AsyncMock(side_effect=Exception("Redis error"))

        await cache.set_stage2_score(1, 0.5, 0.5, 0.5, 0.5)
        # Should not raise

    async def test_set_stage2_score_without_reasoning_arg(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test set_stage2_score without passing reasoning argument (defaults to None)."""
        await cache.set_stage2_score(1, 0.9, 0.8, 0.85, 0.9)

        call_args = mock_redis.setex.call_args[0]
        stored_data = json.loads(call_args[2])
        assert stored_data["reasoning"] is None

    async def test_set_stage2_score_stores_correct_key(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test that set_stage2_score stores data under the stage2 key."""
        await cache.set_stage2_score(7, 0.9, 0.8, 0.85, 0.9, "reason")

        call_args = mock_redis.setex.call_args[0]
        assert call_args[0] == "score:stage2:7"

    async def test_set_stage2_score_uses_default_str_for_non_serializable(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test that set_stage2_score uses default=str for non-serializable values."""
        await cache.set_stage2_score(1, 0.9, 0.8, 0.85, 0.9, "reasoning")

        call_args = mock_redis.setex.call_args[0]
        # Should not raise on json.loads - the data is valid JSON
        stored_data = json.loads(call_args[2])
        assert stored_data["depth"] == 0.9


# ---------------------------------------------------------------------------
# invalidate_article Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestInvalidateArticle:
    """Test article cache invalidation."""

    async def test_invalidate_article(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test invalidating all caches for an article."""
        await cache.invalidate_article(42)

        mock_redis.delete.assert_called_once()
        # Should delete 3 keys (stage1, stage2, aggregated)
        call_args = mock_redis.delete.call_args[0]
        assert len(call_args) == 3
        assert "score:stage1:42" in call_args
        assert "score:stage2:42" in call_args
        assert "score:aggregated:42" in call_args

    async def test_invalidate_article_no_redis(
        self, cache_no_redis: ScoreCache
    ) -> None:
        """Test invalidating article without Redis does nothing."""
        await cache_no_redis.invalidate_article(1)
        # Should not raise

    async def test_invalidate_article_redis_error(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test invalidating article handles Redis errors gracefully."""
        mock_redis.delete = AsyncMock(side_effect=Exception("Redis error"))

        await cache.invalidate_article(1)
        # Should not raise

    async def test_invalidate_article_deletes_all_three_keys(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test invalidate_article passes exactly the three expected keys."""
        await cache.invalidate_article(5)

        call_args = mock_redis.delete.call_args[0]
        expected_keys = ("score:stage1:5", "score:stage2:5", "score:aggregated:5")
        assert set(call_args) == set(expected_keys)
        assert len(call_args) == 3


# ---------------------------------------------------------------------------
# invalidate_domain Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestInvalidateDomain:
    """Test domain cache invalidation."""

    async def test_invalidate_domain_with_keys(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test invalidating domain caches when keys exist."""
        mock_redis.scan_iter = lambda *a, **kw: async_iter_from_list(
            ["score:stage1:domain:1:1", "score:stage1:domain:1:2"]
        )

        await cache.invalidate_domain(1)

        mock_redis.delete.assert_called_once()

    async def test_invalidate_domain_no_keys(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test invalidating domain caches when no keys exist."""
        async def _empty(*a, **kw):
            return
            yield
        mock_redis.scan_iter = _empty

        await cache.invalidate_domain(1)

        mock_redis.delete.assert_not_called()

    async def test_invalidate_domain_no_redis(
        self, cache_no_redis: ScoreCache
    ) -> None:
        """Test invalidating domain without Redis does nothing."""
        await cache_no_redis.invalidate_domain(1)
        # Should not raise

    async def test_invalidate_domain_redis_error(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test invalidating domain handles Redis errors gracefully."""
        mock_redis.scan_iter = MagicMock(
            side_effect=Exception("Redis error")
        )

        await cache.invalidate_domain(1)
        # Should not raise

    async def test_invalidate_domain_uses_correct_pattern(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test invalidate_domain scans with the correct pattern for the domain."""
        captured_pattern = None

        def capture_scan(*args, **kwargs):
            nonlocal captured_pattern
            captured_pattern = kwargs.get("match", args[0] if args else None)
            return async_iter_from_list([])

        mock_redis.scan_iter = capture_scan

        await cache.invalidate_domain(3)

        assert captured_pattern == "score:stage1:domain:3:*"

    async def test_invalidate_domain_deletes_found_keys(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test invalidate_domain passes found keys to delete."""
        keys = ["score:stage1:domain:5:1", "score:stage1:domain:5:2", "score:stage1:domain:5:3"]
        mock_redis.scan_iter = lambda *a, **kw: async_iter_from_list(keys)

        await cache.invalidate_domain(5)

        mock_redis.delete.assert_called_once_with(*keys)


# ---------------------------------------------------------------------------
# clear_all Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestClearAll:
    """Test clearing all score caches."""

    async def test_clear_all_with_keys(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test clearing all caches when keys exist."""
        call_count = 0
        def mock_scan(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return async_iter_from_list(["score:stage1:1", "score:stage1:2"])
            elif call_count == 2:
                return async_iter_from_list(["score:stage2:1"])
            return async_iter_from_list([])
        mock_redis.scan_iter = mock_scan

        await cache.clear_all()

        # Should delete keys from stage1 and stage2
        assert mock_redis.delete.call_count == 2

    async def test_clear_all_no_keys(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test clearing all caches when no keys exist."""
        async def _empty(*a, **kw):
            return
            yield
        mock_redis.scan_iter = _empty

        await cache.clear_all()

        mock_redis.delete.assert_not_called()

    async def test_clear_all_no_redis(
        self, cache_no_redis: ScoreCache
    ) -> None:
        """Test clearing all caches without Redis does nothing."""
        await cache_no_redis.clear_all()
        # Should not raise

    async def test_clear_all_redis_error(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test clearing all caches handles Redis errors gracefully."""
        mock_redis.scan_iter = MagicMock(
            side_effect=Exception("Redis error")
        )

        await cache.clear_all()
        # Should not raise

    async def test_clear_all_scans_all_three_patterns(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test clear_all scans all three prefix patterns."""
        scanned_patterns = []

        def capture_scan(*args, **kwargs):
            pattern = kwargs.get("match", args[0] if args else None)
            scanned_patterns.append(pattern)
            return async_iter_from_list([])

        mock_redis.scan_iter = capture_scan

        await cache.clear_all()

        assert "score:stage1:*" in scanned_patterns
        assert "score:stage2:*" in scanned_patterns
        assert "score:aggregated:*" in scanned_patterns
        assert len(scanned_patterns) == 3

    async def test_clear_all_counts_total_deleted(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test clear_all correctly counts total deleted keys."""
        call_count = 0

        def mock_scan(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return async_iter_from_list(["score:stage1:1", "score:stage1:2", "score:stage1:3"])
            elif call_count == 2:
                return async_iter_from_list(["score:stage2:1", "score:stage2:2"])
            return async_iter_from_list(["score:aggregated:1"])
        mock_redis.scan_iter = mock_scan

        await cache.clear_all()

        # 3 delete calls: one per pattern that had keys
        assert mock_redis.delete.call_count == 3

    async def test_clear_all_no_keys_no_delete(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test clear_all does not call delete when no keys found in any pattern."""
        async def _empty(*a, **kw):
            return
            yield
        mock_redis.scan_iter = _empty

        await cache.clear_all()

        mock_redis.delete.assert_not_called()


# ---------------------------------------------------------------------------
# get_cache_stats Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestGetCacheStats:
    """Test cache statistics retrieval."""

    async def test_get_cache_stats_with_data(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test getting cache stats with cached data."""
        call_count = 0
        def mock_scan(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return async_iter_from_list(["score:stage1:1", "score:stage1:2", "score:stage1:3"])
            elif call_count == 2:
                return async_iter_from_list(["score:stage2:1", "score:stage2:2"])
            return async_iter_from_list(["score:aggregated:1"])
        mock_redis.scan_iter = mock_scan

        stats = await cache.get_cache_stats()

        assert stats["stage1"] == 3
        assert stats["stage2"] == 2
        assert stats["aggregated"] == 1
        assert stats["total"] == 6

    async def test_get_cache_stats_empty(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test getting cache stats with no cached data."""
        async def _empty(*a, **kw):
            return
            yield
        mock_redis.scan_iter = _empty

        stats = await cache.get_cache_stats()

        assert stats["stage1"] == 0
        assert stats["stage2"] == 0
        assert stats["aggregated"] == 0
        assert stats["total"] == 0

    async def test_get_cache_stats_no_redis(
        self, cache_no_redis: ScoreCache
    ) -> None:
        """Test getting cache stats without Redis."""
        stats = await cache_no_redis.get_cache_stats()

        assert stats == {"total": 0, "stage1": 0, "stage2": 0, "aggregated": 0}

    async def test_get_cache_stats_redis_error(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test getting cache stats handles Redis errors."""
        mock_redis.scan_iter = MagicMock(
            side_effect=Exception("Redis error")
        )

        stats = await cache.get_cache_stats()

        assert "error" in stats
        assert "Redis error" in stats["error"]

    async def test_get_cache_stats_no_redis_returns_zeroes(
        self, cache_no_redis: ScoreCache
    ) -> None:
        """Test get_cache_stats without Redis returns all-zero stats."""
        stats = await cache_no_redis.get_cache_stats()

        assert stats == {"total": 0, "stage1": 0, "stage2": 0, "aggregated": 0}

    async def test_get_cache_stats_scans_correct_patterns(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test get_cache_stats scans with the correct patterns for each prefix."""
        scanned_patterns = []

        def capture_scan(*args, **kwargs):
            pattern = kwargs.get("match", args[0] if args else None)
            scanned_patterns.append(pattern)
            return async_iter_from_list([])

        mock_redis.scan_iter = capture_scan

        stats = await cache.get_cache_stats()

        assert "score:stage1:*" in scanned_patterns
        assert "score:stage2:*" in scanned_patterns
        assert "score:aggregated:*" in scanned_patterns
        assert stats["total"] == 0


# ---------------------------------------------------------------------------
# warm_cache Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestWarmCache:
    """Test cache warming."""

    async def test_warm_cache_aggregated(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test warming cache with aggregated scores."""
        scores = {
            1: {"stage1_score": 0.8, "final_score": 0.75},
            2: {"stage1_score": 0.7, "final_score": 0.65},
        }

        await cache.warm_cache(scores, score_type="aggregated")

        assert mock_redis.setex.call_count == 2

    async def test_warm_cache_stage1(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test warming cache with stage1 scores."""
        scores = {1: {"relevance": 0.8, "timeliness": 0.7, "heuristic": 0.6, "aggregated": 0.7}}

        await cache.warm_cache(scores, score_type="stage1")

        mock_redis.setex.assert_called_once()
        call_args = mock_redis.setex.call_args[0]
        assert call_args[0] == "score:stage1:1"

    async def test_warm_cache_stage2(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test warming cache with stage2 scores."""
        scores = {1: {"depth": 0.9, "uniqueness": 0.8, "relevance": 0.85}}

        await cache.warm_cache(scores, score_type="stage2")

        mock_redis.setex.assert_called_once()
        call_args = mock_redis.setex.call_args[0]
        assert call_args[0] == "score:stage2:1"

    async def test_warm_cache_empty_scores(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test warming cache with empty scores dict."""
        await cache.warm_cache({})

        mock_redis.setex.assert_not_called()

    async def test_warm_cache_no_redis(
        self, cache_no_redis: ScoreCache
    ) -> None:
        """Test warming cache without Redis does nothing."""
        await cache_no_redis.warm_cache({1: {"score": 0.5}})
        # Should not raise

    async def test_warm_cache_redis_error(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test warming cache handles Redis errors gracefully."""
        mock_redis.setex = AsyncMock(side_effect=Exception("Redis error"))

        await cache.warm_cache({1: {"score": 0.5}})
        # Should not raise

    async def test_warm_cache_invalid_score_type(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test warming cache with invalid score type defaults to aggregated."""
        scores = {1: {"score": 0.5}}

        await cache.warm_cache(scores, score_type="invalid_type")

        mock_redis.setex.assert_called_once()
        call_args = mock_redis.setex.call_args[0]
        assert call_args[0] == "score:aggregated:1"

    async def test_warm_cache_no_redis_empty_scores(
        self, cache_no_redis: ScoreCache
    ) -> None:
        """Test warming cache without Redis and empty scores does nothing."""
        await cache_no_redis.warm_cache({})
        # Should not raise

    async def test_warm_cache_multiple_articles(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test warming cache with multiple articles sets each one."""
        scores = {
            1: {"score": 0.5},
            2: {"score": 0.6},
            3: {"score": 0.7},
        }

        await cache.warm_cache(scores, score_type="aggregated")

        assert mock_redis.setex.call_count == 3
        keys = [call[0][0] for call in mock_redis.setex.call_args_list]
        assert "score:aggregated:1" in keys
        assert "score:aggregated:2" in keys
        assert "score:aggregated:3" in keys

    async def test_warm_cache_uses_aggregated_ttl(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test warm_cache uses AGGREGATED_TTL for all score types."""
        scores = {1: {"score": 0.5}}

        await cache.warm_cache(scores, score_type="stage1")

        call_args = mock_redis.setex.call_args[0]
        ttl_seconds = call_args[1]
        assert ttl_seconds == int(timedelta(hours=12).total_seconds())

    async def test_warm_cache_empty_dict_no_redis(
        self, cache_no_redis: ScoreCache
    ) -> None:
        """Test warm_cache with empty dict and no Redis does nothing."""
        await cache_no_redis.warm_cache({})
        # Should not raise


# ---------------------------------------------------------------------------
# check_cache_hit_rate Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestCheckCacheHitRate:
    """Test cache hit rate checking."""

    async def test_check_hit_rate_with_cached_data(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test hit rate calculation with cached data."""
        call_count = 0
        def mock_scan(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return async_iter_from_list(["k1", "k2", "k3"])
            elif call_count == 2:
                return async_iter_from_list(["k4"])
            return async_iter_from_list(["k5"])
        mock_redis.scan_iter = mock_scan

        result = await cache.check_cache_hit_rate(sample_size=10)

        assert result["total_cached"] == 5
        assert result["sample_size"] == 10
        assert result["estimated_hit_rate"] == 0.5

    async def test_check_hit_rate_no_cache(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test hit rate with no cached data."""
        async def _empty(*a, **kw):
            return
            yield
        mock_redis.scan_iter = _empty

        result = await cache.check_cache_hit_rate(sample_size=100)

        assert result["total_cached"] == 0
        assert result["estimated_hit_rate"] == 0.0

    async def test_check_hit_rate_capped_at_1(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test hit rate is capped at 1.0."""
        call_count = 0
        def mock_scan(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return async_iter_from_list([f"k{i}" for i in range(50)])
            elif call_count == 2:
                return async_iter_from_list([f"k{i}" for i in range(50)])
            return async_iter_from_list([f"k{i}" for i in range(50)])
        mock_redis.scan_iter = mock_scan

        result = await cache.check_cache_hit_rate(sample_size=10)

        assert result["estimated_hit_rate"] == 1.0

    async def test_check_hit_rate_default_sample_size(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test hit rate with default sample_size of 100."""
        async def _empty(*a, **kw):
            return
            yield
        mock_redis.scan_iter = _empty

        result = await cache.check_cache_hit_rate()

        assert result["sample_size"] == 100
        assert result["estimated_hit_rate"] == 0.0

    async def test_check_hit_rate_no_redis(
        self, cache_no_redis: ScoreCache
    ) -> None:
        """Test hit rate without Redis returns zero stats."""
        result = await cache_no_redis.check_cache_hit_rate(sample_size=50)

        assert result["total_cached"] == 0
        assert result["sample_size"] == 50
        assert result["estimated_hit_rate"] == 0.0

    async def test_check_hit_rate_with_error_in_stats(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test hit rate when get_cache_stats returns an error dict."""
        mock_redis.scan_iter = MagicMock(
            side_effect=Exception("Redis error")
        )

        result = await cache.check_cache_hit_rate(sample_size=100)

        # When stats has an error, total defaults to 0
        assert result["total_cached"] == 0
        assert result["estimated_hit_rate"] == 0.0

    async def test_check_hit_rate_exact_match(
        self, cache: ScoreCache, mock_redis: AsyncMock
    ) -> None:
        """Test hit rate when total_cached equals sample_size."""
        call_count = 0
        def mock_scan(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return async_iter_from_list([f"k{i}" for i in range(5)])
            elif call_count == 2:
                return async_iter_from_list([f"k{i}" for i in range(3)])
            return async_iter_from_list([f"k{i}" for i in range(2)])
        mock_redis.scan_iter = mock_scan

        result = await cache.check_cache_hit_rate(sample_size=10)

        assert result["total_cached"] == 10
        assert result["estimated_hit_rate"] == 1.0
