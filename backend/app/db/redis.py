"""
Redis client for caching and session management.
"""

import json
from typing import Any

import redis.asyncio as redis
from redis.asyncio import Redis

from app.core.config import settings

# Global Redis client
_redis_client: Redis | None = None


async def get_redis() -> Redis:
    """
    Get Redis client instance (lazy initialization).

    Returns:
        Redis client instance
    """
    global _redis_client
    if _redis_client is None:
        _redis_client = redis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
            protocol=2,
        )
    return _redis_client


async def close_redis() -> None:
    """Close Redis connection."""
    global _redis_client
    if _redis_client:
        await _redis_client.close()
        _redis_client = None


class CacheService:
    """Service for caching operations using Redis."""

    def __init__(self, redis_client: Redis):
        """
        Initialize cache service.

        Args:
            redis_client: Redis client instance
        """
        self.redis = redis_client

    async def get(self, key: str) -> Any | None:
        """
        Get value from cache.

        Args:
            key: Cache key

        Returns:
            Cached value or None
        """
        value = await self.redis.get(key)
        if value is None:
            return None
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value

    async def set(
        self,
        key: str,
        value: Any,
        expire: int | None = None,
    ) -> bool:
        """
        Set value in cache.

        Args:
            key: Cache key
            value: Value to cache
            expire: Optional expiration time in seconds

        Returns:
            True if successful
        """
        if not isinstance(value, str):
            value = json.dumps(value)
        return bool(await self.redis.set(key, value, ex=expire))

    async def delete(self, key: str) -> bool:
        """
        Delete value from cache.

        Args:
            key: Cache key

        Returns:
            True if key was deleted
        """
        return await self.redis.delete(key) > 0

    async def exists(self, key: str) -> bool:
        """
        Check if key exists in cache.

        Args:
            key: Cache key

        Returns:
            True if key exists
        """
        return await self.redis.exists(key) > 0

    async def clear_pattern(self, pattern: str) -> int:
        """
        Clear all keys matching a pattern.

        Args:
            pattern: Key pattern (e.g., "user:*")

        Returns:
            Number of keys deleted
        """
        keys = []
        async for key in self.redis.scan_iter(match=pattern):
            keys.append(key)
        if keys:
            return await self.redis.delete(*keys)
        return 0


async def get_cache() -> CacheService:
    """
    Get cache service instance.

    Returns:
        CacheService instance
    """
    redis_client = await get_redis()
    return CacheService(redis_client)
