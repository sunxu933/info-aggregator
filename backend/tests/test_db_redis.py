"""
Tests for Redis client and CacheService.

Covers lazy initialization, connection lifecycle, and all cache operations.
"""
from unittest.mock import AsyncMock, patch

import pytest

from app.db.redis import CacheService, close_redis, get_cache, get_redis


@pytest.fixture(autouse=True)
def reset_redis_global():
    """Reset the global Redis client between tests."""
    import app.db.redis as redis_module

    original = redis_module._redis_client
    redis_module._redis_client = None
    yield
    redis_module._redis_client = original


class TestGetRedis:
    """Test get_redis lazy initialization."""

    @pytest.mark.asyncio
    async def test_creates_client_on_first_call(self):
        """Test that get_redis creates a client when none exists."""
        mock_client = AsyncMock()
        with patch("app.db.redis.redis") as mock_redis_lib:
            mock_redis_lib.from_url.return_value = mock_client
            client = await get_redis()
            mock_redis_lib.from_url.assert_called_once()
            assert client is mock_client

    @pytest.mark.asyncio
    async def test_returns_existing_client_on_subsequent_calls(self):
        """Test that get_redis returns the same client on subsequent calls."""
        mock_client = AsyncMock()
        with patch("app.db.redis.redis") as mock_redis_lib:
            mock_redis_lib.from_url.return_value = mock_client
            client1 = await get_redis()
            client2 = await get_redis()
            assert client1 is client2
            assert mock_redis_lib.from_url.call_count == 1

    @pytest.mark.asyncio
    async def test_passes_settings_redis_url(self):
        """Test that get_redis uses settings.redis_url."""
        with patch("app.db.redis.redis") as mock_redis_lib, \
             patch("app.db.redis.settings") as mock_settings:
            mock_settings.redis_url = "redis://testhost:6379/5"
            mock_redis_lib.from_url.return_value = AsyncMock()
            await get_redis()
            mock_redis_lib.from_url.assert_called_once_with(
                "redis://testhost:6379/5",
                encoding="utf-8",
                decode_responses=True,
                # protocol=2 (RESP2) is required: redis-py 8 defaults to
                # RESP3, and Redis 5 rejects the HELLO 3 handshake.
                protocol=2,
            )


class TestCloseRedis:
    """Test close_redis connection cleanup."""

    @pytest.mark.asyncio
    async def test_closes_existing_client(self):
        """Test that close_redis closes an existing client."""
        import app.db.redis as redis_module

        mock_client = AsyncMock()
        redis_module._redis_client = mock_client

        await close_redis()

        mock_client.close.assert_awaited_once()
        assert redis_module._redis_client is None

    @pytest.mark.asyncio
    async def test_noop_when_no_client(self):
        """Test that close_redis does nothing when no client exists."""
        import app.db.redis as redis_module

        redis_module._redis_client = None
        await close_redis()
        assert redis_module._redis_client is None

    @pytest.mark.asyncio
    async def test_resets_global_to_none(self):
        """Test that close_redis resets the global to None."""
        import app.db.redis as redis_module

        mock_client = AsyncMock()
        redis_module._redis_client = mock_client
        await close_redis()
        assert redis_module._redis_client is None


class TestCacheService:
    """Test CacheService operations."""

    @pytest.fixture
    def mock_redis(self):
        """Create a mock Redis client."""
        return AsyncMock()

    @pytest.fixture
    def cache_service(self, mock_redis):
        """Create a CacheService with a mock Redis client."""
        return CacheService(mock_redis)

    @pytest.mark.asyncio
    async def test_get_json_value(self, cache_service, mock_redis):
        """Test getting a JSON-deserialized value from cache."""
        import json
        stored = json.dumps({"key": "value"})
        mock_redis.get.return_value = stored

        result = await cache_service.get("test_key")

        mock_redis.get.assert_awaited_once_with("test_key")
        assert result == {"key": "value"}

    @pytest.mark.asyncio
    async def test_get_string_value(self, cache_service, mock_redis):
        """Test getting a plain string value that is not JSON."""
        mock_redis.get.return_value = "plain_string"

        result = await cache_service.get("test_key")

        assert result == "plain_string"

    @pytest.mark.asyncio
    async def test_get_missing_key(self, cache_service, mock_redis):
        """Test getting a key that does not exist returns None."""
        mock_redis.get.return_value = None

        result = await cache_service.get("missing_key")

        assert result is None

    @pytest.mark.asyncio
    async def test_get_json_list(self, cache_service, mock_redis):
        """Test getting a JSON list value from cache."""
        import json
        stored = json.dumps([1, 2, 3])
        mock_redis.get.return_value = stored

        result = await cache_service.get("list_key")

        assert result == [1, 2, 3]

    @pytest.mark.asyncio
    async def test_set_dict_value(self, cache_service, mock_redis):
        """Test setting a dict value (auto-serializes to JSON)."""
        mock_redis.set.return_value = True

        result = await cache_service.set("test_key", {"data": 42})

        mock_redis.set.assert_awaited_once()
        call_args = mock_redis.set.call_args
        assert call_args[0][0] == "test_key"
        import json
        assert json.loads(call_args[0][1]) == {"data": 42}
        assert call_args[1].get("ex") is None
        assert result is True

    @pytest.mark.asyncio
    async def test_set_string_value(self, cache_service, mock_redis):
        """Test setting a string value (no JSON serialization)."""
        mock_redis.set.return_value = True

        result = await cache_service.set("test_key", "raw_string")

        mock_redis.set.assert_awaited_once_with("test_key", "raw_string", ex=None)
        assert result is True

    @pytest.mark.asyncio
    async def test_set_with_expiration(self, cache_service, mock_redis):
        """Test setting a value with expiration time."""
        mock_redis.set.return_value = True

        result = await cache_service.set("test_key", {"temp": True}, expire=300)

        call_args = mock_redis.set.call_args
        assert call_args[1]["ex"] == 300
        assert result is True

    @pytest.mark.asyncio
    async def test_set_list_value(self, cache_service, mock_redis):
        """Test setting a list value (auto-serializes to JSON)."""
        mock_redis.set.return_value = True

        await cache_service.set("test_key", [1, 2, 3])

        call_args = mock_redis.set.call_args
        import json
        assert json.loads(call_args[0][1]) == [1, 2, 3]

    @pytest.mark.asyncio
    async def test_delete_existing_key(self, cache_service, mock_redis):
        """Test deleting an existing key returns True."""
        mock_redis.delete.return_value = 1

        result = await cache_service.delete("test_key")

        mock_redis.delete.assert_awaited_once_with("test_key")
        assert result is True

    @pytest.mark.asyncio
    async def test_delete_missing_key(self, cache_service, mock_redis):
        """Test deleting a missing key returns False."""
        mock_redis.delete.return_value = 0

        result = await cache_service.delete("missing_key")

        assert result is False

    @pytest.mark.asyncio
    async def test_exists_key_present(self, cache_service, mock_redis):
        """Test exists returns True for a present key."""
        mock_redis.exists.return_value = 1

        result = await cache_service.exists("test_key")

        mock_redis.exists.assert_awaited_once_with("test_key")
        assert result is True

    @pytest.mark.asyncio
    async def test_exists_key_absent(self, cache_service, mock_redis):
        """Test exists returns False for an absent key."""
        mock_redis.exists.return_value = 0

        result = await cache_service.exists("missing_key")

        assert result is False

    @pytest.mark.asyncio
    async def test_clear_pattern_with_matches(self, cache_service, mock_redis):
        """Test clearing keys matching a pattern."""
        async def mock_scan_iter(match=None):
            for key in ["user:1", "user:2", "user:3"]:
                yield key

        mock_redis.scan_iter = mock_scan_iter
        mock_redis.delete.return_value = 3

        result = await cache_service.clear_pattern("user:*")

        assert result == 3
        mock_redis.delete.assert_awaited_once_with("user:1", "user:2", "user:3")

    @pytest.mark.asyncio
    async def test_clear_pattern_no_matches(self, cache_service, mock_redis):
        """Test clearing pattern with no matching keys returns 0."""
        async def mock_scan_iter(match=None):
            return
            yield  # make it an async generator

        mock_redis.scan_iter = mock_scan_iter

        result = await cache_service.clear_pattern("nonexistent:*")

        assert result == 0
        mock_redis.delete.assert_not_awaited()


class TestGetCache:
    """Test get_cache factory function."""

    @pytest.mark.asyncio
    async def test_returns_cache_service(self):
        """Test that get_cache returns a CacheService instance."""
        mock_redis = AsyncMock()
        with patch("app.db.redis.get_redis", return_value=mock_redis):
            cache = await get_cache()
            assert isinstance(cache, CacheService)
            assert cache.redis is mock_redis
