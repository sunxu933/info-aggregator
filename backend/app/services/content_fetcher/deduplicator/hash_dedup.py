"""
Hash-based deduplication for URLs and content.

Uses SHA256 hashes to detect exact duplicates.
"""

import hashlib
from typing import cast

from redis.asyncio import Redis

from app.utils.logger import get_logger

logger = get_logger(__name__)


class HashDeduplicator:
    """
    Deduplicator based on URL and content hashing.

    Uses Redis to store hashes for fast duplicate detection.
    """

    # Redis key prefixes
    URL_HASH_PREFIX = "dedup:url:"
    CONTENT_HASH_PREFIX = "dedup:content:"

    # Hash expiration (7 days)
    HASH_EXPIRE_SECONDS = 7 * 24 * 3600

    def __init__(
        self, redis_client: Redis | None, scope: int | None = None
    ) -> None:
        self.redis = redis_client
        self.scope = scope
        self._redis_available = redis_client is not None
        self._logger = logger
        if not self._redis_available:
            self._logger.warning("HashDeduplicator: Redis unavailable, skipping Redis-based dedup (may allow some duplicates)")

    def for_domain(self, domain_id: int | None) -> "HashDeduplicator":
        return HashDeduplicator(self.redis, scope=domain_id)

    def _key(self, prefix: str, digest: str) -> str:
        if self.scope is None:
            return f"{prefix}{digest}"
        return f"{prefix}domain:{self.scope}:{digest}"

    async def check_url_duplicate(self, url: str) -> bool:
        """
        Check if URL has been seen before.

        Args:
            url: URL to check

        Returns:
            True if URL is a duplicate
        """
        if not self._redis_available:
            return False  # Redis unavailable: don't flag as duplicate

        url_hash = self.generate_url_hash(url)
        key = self._key(self.URL_HASH_PREFIX, url_hash)

        # _redis_available 已确认为 True，self.redis 非 None；cast 为恒等操作
        redis = cast(Redis, self.redis)
        is_duplicate = await redis.exists(key) > 0

        if is_duplicate:
            self._logger.debug(f"Duplicate URL detected: {url}")

        return is_duplicate

    async def mark_url_seen(self, url: str, expire: int | None = None) -> None:
        """
        Mark a URL as seen.

        Args:
            url: URL to mark
            expire: Optional expiration time in seconds
        """
        if not self._redis_available:
            return  # Redis unavailable: skip marking

        url_hash = self.generate_url_hash(url)
        key = self._key(self.URL_HASH_PREFIX, url_hash)

        expire = expire or self.HASH_EXPIRE_SECONDS
        # _redis_available 已确认为 True，self.redis 非 None；cast 为恒等操作
        redis = cast(Redis, self.redis)
        await redis.set(key, "1", ex=expire)

    async def unmark_url(self, url: str) -> None:
        """
        Remove the seen mark for a URL (compensation for failed storage).

        去重阶段会先把 URL 写入 Redis seen 键 (TTL 7 天)；若随后 DB 入库
        失败，这个 URL 在 TTL 内会被一直判为重复、文章永久丢失。入库失败
        后调用本方法删掉标记，下一次抓取即可重试该 URL。

        Args:
            url: URL to unmark
        """
        if not self._redis_available:
            return  # Redis unavailable: nothing to remove

        url_hash = self.generate_url_hash(url)
        key = self._key(self.URL_HASH_PREFIX, url_hash)

        # _redis_available 已确认为 True，self.redis 非 None；cast 为恒等操作
        redis = cast(Redis, self.redis)
        await redis.delete(key)

    async def unmark_content(self, content: str) -> None:
        if not self._redis_available or not content:
            return
        key = self._key(
            self.CONTENT_HASH_PREFIX, self.generate_content_hash(content)
        )
        await cast(Redis, self.redis).delete(key)

    async def check_content_duplicate(self, content: str) -> bool:
        """
        Check if content has been seen before.

        Args:
            content: Content to check

        Returns:
            True if content is a duplicate
        """
        if not self._redis_available:
            return False  # Redis unavailable: don't flag as duplicate

        if not content:
            return False

        content_hash = self.generate_content_hash(content)
        key = self._key(self.CONTENT_HASH_PREFIX, content_hash)

        # _redis_available 已确认为 True，self.redis 非 None；cast 为恒等操作
        redis = cast(Redis, self.redis)
        is_duplicate = await redis.exists(key) > 0

        if is_duplicate:
            self._logger.debug(f"Duplicate content detected (hash: {content_hash[:16]}...)")

        return is_duplicate

    async def mark_content_seen(self, content: str, expire: int | None = None) -> None:
        """
        Mark content as seen.

        Args:
            content: Content to mark
            expire: Optional expiration time in seconds
        """
        if not self._redis_available:
            return  # Redis unavailable: skip marking

        if not content:
            return

        content_hash = self.generate_content_hash(content)
        key = self._key(self.CONTENT_HASH_PREFIX, content_hash)

        expire = expire or self.HASH_EXPIRE_SECONDS
        # _redis_available 已确认为 True，self.redis 非 None；cast 为恒等操作
        redis = cast(Redis, self.redis)
        await redis.set(key, "1", ex=expire)

    async def batch_check_urls(self, urls: list[str]) -> dict[str, bool]:
        """
        Check multiple URLs for duplicates.

        Args:
            urls: List of URLs to check

        Returns:
            Dictionary mapping URLs to duplicate status
        """
        if not self._redis_available:
            return {}  # Redis unavailable: treat all as non-duplicate

        if not urls:
            return {}

        # Generate keys
        keys = [
            self._key(self.URL_HASH_PREFIX, self.generate_url_hash(url))
            for url in urls
        ]

        # Check existence in batch
        # _redis_available 已确认为 True，self.redis 非 None；cast 为恒等操作
        redis = cast(Redis, self.redis)
        exists = await redis.mget(keys)

        return {
            url: result is not None
            for url, result in zip(urls, exists, strict=False)
        }

    async def batch_mark_urls_seen(self, urls: list[str], expire: int | None = None) -> None:
        """
        Mark multiple URLs as seen.

        Args:
            urls: List of URLs to mark
            expire: Optional expiration time in seconds
        """
        if not self._redis_available:
            return  # Redis unavailable: skip marking

        if not urls:
            return

        expire = expire or self.HASH_EXPIRE_SECONDS

        # Create pipeline for efficiency
        # _redis_available 已确认为 True，self.redis 非 None；cast 为恒等操作
        redis = cast(Redis, self.redis)
        async with redis.pipeline() as pipe:
            for url in urls:
                url_hash = self.generate_url_hash(url)
                key = self._key(self.URL_HASH_PREFIX, url_hash)
                pipe.set(key, "1", ex=expire)

            await pipe.execute()

    def generate_url_hash(self, url: str) -> str:
        """
        Generate hash for URL.

        Args:
            url: URL to hash

        Returns:
            Hexadecimal hash string
        """
        # Normalize URL for hashing
        normalized = self._normalize_url(url)
        return hashlib.sha256(normalized.encode()).hexdigest()

    def generate_content_hash(self, content: str) -> str:
        """
        Generate hash for content.

        Args:
            content: Content to hash

        Returns:
            Hexadecimal hash string
        """
        if not content:
            return ""

        # Normalize content for hashing
        import re

        normalized = re.sub(r"\s+", " ", content).strip().lower()
        return hashlib.sha256(normalized.encode()).hexdigest()

    def _normalize_url(self, url: str) -> str:
        """
        Normalize URL for consistent hashing.

        Args:
            url: URL to normalize

        Returns:
            Normalized URL
        """
        from urllib.parse import urlparse, urlunparse

        parsed = urlparse(url.lower())

        # Remove common tracking parameters
        # (This is a simplified version - web_worker has more comprehensive logic)
        return urlunparse(parsed)

    async def clear_expired_hashes(self) -> int:
        """
        Clear expired hash entries (if using custom expiration logic).

        Returns:
            Number of entries cleared
        """
        # Redis handles expiration automatically
        # This is a placeholder for any custom cleanup logic
        return 0

    async def get_stats(self) -> dict[str, int]:
        """
        Get statistics on stored hashes.

        Returns:
            Dictionary with hash counts
        """
        if not self._redis_available:
            return {"url_hashes": 0, "content_hashes": 0, "total": 0}

        url_count = 0
        content_count = 0

        # _redis_available 已确认为 True，self.redis 非 None；cast 为恒等操作
        redis = cast(Redis, self.redis)
        async for _key in redis.scan_iter(f"{self.URL_HASH_PREFIX}*"):
            url_count += 1

        async for _key in redis.scan_iter(f"{self.CONTENT_HASH_PREFIX}*"):
            content_count += 1

        return {
            "url_hashes": url_count,
            "content_hashes": content_count,
            "total": url_count + content_count,
        }
