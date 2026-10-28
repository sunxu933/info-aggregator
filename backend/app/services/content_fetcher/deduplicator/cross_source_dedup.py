"""
Cross-source deduplication combining all deduplication methods.

Coordinates multiple deduplication strategies for comprehensive duplicate detection.
"""

import uuid
from collections import defaultdict
from typing import Any

from redis.asyncio import Redis

from app.utils.logger import get_logger

from ..models import ArticleData
from .hash_dedup import HashDeduplicator
from .title_dedup import TitleDeduplicator
from .vector_dedup import VectorDeduplicator

logger = get_logger(__name__)


class CrossSourceDeduplicator:
    """
    Comprehensive deduplicator combining all strategies.

    Performs deduplication in layers:
    1. URL hash (exact duplicates)
    2. Content hash (identical content)
    3. Title similarity (near-duplicate titles)
    4. Vector similarity (semantic duplicates)
    """

    def __init__(
        self,
        redis_client: Redis | None,
        embedding_service: Any | None = None,
        title_threshold: float = 0.85,
        vector_threshold: float = 0.90,
    ) -> None:
        """
        Initialize the cross-source deduplicator.

        Args:
            redis_client: Redis client for hash storage
            embedding_service: Optional embedding service for vector dedup
            title_threshold: Similarity threshold for title matching
            vector_threshold: Similarity threshold for vector matching
        """
        # Initialize component deduplicators
        self.hash_dedup = HashDeduplicator(redis_client)
        self.title_dedup = TitleDeduplicator(threshold=title_threshold)
        self.vector_dedup = VectorDeduplicator(
            embedding_service=embedding_service,
            threshold=vector_threshold,
        )

        self._logger = logger

    async def deduplicate_articles(
        self,
        articles: list[ArticleData],
    ) -> list[ArticleData]:
        """
        Deduplicate articles using all strategies.

        Args:
            articles: List of articles to deduplicate

        Returns:
            Deduplicated list of articles
        """
        if not articles:
            return []

        self._logger.info(f"Starting deduplication for {len(articles)} articles")

        # Layer 1: URL hash deduplication
        unique_articles = await self._url_dedup(articles)
        self._logger.debug(f"After URL dedup: {len(unique_articles)} articles")

        # Layer 2: Content hash deduplication
        unique_articles = await self._content_dedup(unique_articles)
        self._logger.debug(f"After content hash dedup: {len(unique_articles)} articles")

        # Layer 3: Title similarity deduplication
        unique_articles = await self._title_dedup(unique_articles)
        self._logger.debug(f"After title dedup: {len(unique_articles)} articles")

        # Layer 4: Vector similarity deduplication (optional, expensive)
        if self.vector_dedup.embedding_service:
            unique_articles = await self._vector_dedup(unique_articles)
            self._logger.debug(f"After vector dedup: {len(unique_articles)} articles")

        # P0 #5 修复 (2026-06-30): 对 dedup 后的剩余文章再 group 一次,
        # 写入 duplicate_group_id + duplicate_group_size 到 article.metadata.
        # 旧版只 dedup 不 group, 导致文章无 group 关系可查.
        # 非致命失败: try/except 保护, 不影响 dedup 主流程.
        try:
            groups = await self.find_duplicate_groups(unique_articles)
            await self.assign_group_ids(groups)
            if groups:
                total_marked = sum(len(g) for g in groups)
                self._logger.info(
                    f"Assigned duplicate_group_id: "
                    f"{len(groups)} groups, {total_marked} articles"
                )
        except Exception as e:
            self._logger.warning(
                f"Group ID assignment failed (non-fatal, dedup result kept): {e}"
            )

        self._logger.info(f"Deduplication complete: {len(articles)} -> {len(unique_articles)} articles")

        return unique_articles

    async def find_duplicate_groups(
        self,
        articles: list[ArticleData],
    ) -> list[list[ArticleData]]:
        """
        Find all groups of duplicate articles.

        Args:
            articles: List of articles to analyze

        Returns:
            List of duplicate groups (each group is a list of articles)
        """
        duplicate_groups = []

        # Check URL duplicates
        url_groups = await self._find_url_duplicate_groups(articles)
        duplicate_groups.extend(url_groups)

        # Check title duplicates
        title_groups = await self.title_dedup.find_duplicate_groups(articles)
        duplicate_groups.extend(title_groups)

        # Check vector duplicates
        if self.vector_dedup.embedding_service:
            vector_groups = await self.vector_dedup.find_duplicate_groups(articles)
            duplicate_groups.extend(vector_groups)

        # Merge overlapping groups
        merged_groups = self._merge_overlapping_groups(duplicate_groups)

        return merged_groups

    async def assign_group_ids(
        self,
        groups: list[list[ArticleData]],
    ) -> None:
        """
        Assign duplicate_group_id to articles.

        Args:
            groups: List of duplicate groups
        """
        for group in groups:
            if len(group) < 2:
                continue

            # Generate unique group ID
            group_id = str(uuid.uuid4())

            # Assign to all articles in group
            for article in group:
                article.metadata["duplicate_group_id"] = group_id
                article.metadata["duplicate_group_size"] = len(group)

    def select_representative(self, group: list[ArticleData]) -> ArticleData:
        """
        Select the representative article from a duplicate group.

        Priority rules:
        1. Articles without canonical URL (likely original)
        2. Articles with higher word count (more complete)
        3. Articles from higher authority source
        4. First article as fallback

        Args:
            group: List of duplicate articles

        Returns:
            Representative article
        """
        if not group:
            raise ValueError("Cannot select from empty group")

        if len(group) == 1:
            return group[0]

        # Sort by priority
        sorted_articles = sorted(
            group,
            key=lambda a: (
                # Prefer articles without canonical (likely original)
                0 if not a.metadata.get("canonical_url") else 1,
                # Prefer longer content
                -(a.metadata.get("word_count", 0)),
                # Prefer articles from higher quality source
                -(a.source_id or 0),
            ),
        )

        representative = sorted_articles[0]

        # Mark duplicates
        for article in group:
            if article is not representative:
                article.metadata["is_duplicate_of"] = representative.url
                article.metadata["duplicate_group_representive"] = representative.url

        return representative

    async def _url_dedup(self, articles: list[ArticleData]) -> list[ArticleData]:
        """Layer 1: URL hash deduplication."""
        unique_articles = []
        seen_in_batch: set[str] = set()

        # Check all URLs in batch
        urls = [a.url for a in articles]
        duplicate_status = await self.hash_dedup.batch_check_urls(urls)

        for article in articles:
            # batch_check_urls() returns a {url: bool} mapping. Reading it by key
            # instead of zipping over .values() keeps every status attached to
            # the article it belongs to: the old zip silently mis-paired the
            # statuses and truncated the tail of the batch when the same URL
            # appeared twice -- exactly the case this layer exists for.
            already_seen = duplicate_status.get(article.url, False)
            if already_seen or article.url in seen_in_batch:
                continue

            seen_in_batch.add(article.url)
            unique_articles.append(article)
            # Mark as seen
            await self.hash_dedup.mark_url_seen(article.url)

        return unique_articles

    async def _content_dedup(self, articles: list[ArticleData]) -> list[ArticleData]:
        """Layer 2: Content hash deduplication."""
        unique_articles = []
        seen_content_hashes: set[str] = set()

        for article in articles:
            if not article.content:
                # Keep articles without content
                unique_articles.append(article)
                continue

            content_hash = self.hash_dedup.generate_content_hash(article.content)

            if content_hash in seen_content_hashes:
                self._logger.debug(f"Content hash duplicate (in batch): {article.url}")
                continue

            # Cross-batch / cross-source check. The Redis content-hash index was
            # written by mark_content_seen() but never read, so content that had
            # already been stored in an earlier run was never detected as a
            # duplicate.
            if await self.hash_dedup.check_content_duplicate(article.content):
                self._logger.debug(f"Content hash duplicate (redis): {article.url}")
                seen_content_hashes.add(content_hash)
                continue

            unique_articles.append(article)
            seen_content_hashes.add(content_hash)
            # Mark in Redis
            await self.hash_dedup.mark_content_seen(article.content)

        return unique_articles

    async def _title_dedup(self, articles: list[ArticleData]) -> list[ArticleData]:
        """Layer 3: Title similarity deduplication."""
        if len(articles) < 2:
            return articles

        # Find duplicates
        duplicate_pairs = await self.title_dedup.find_duplicates(articles)

        if not duplicate_pairs:
            return articles

        # find_duplicates() yields (later_article, earlier_article): the earlier
        # article is the representative and has to be kept. The previous logic
        # only removed an article whose *exact* title had already been seen, so
        # the first duplicate of every cluster survived -- N copies of a title
        # left N-1 rows in the database.
        # ArticleData is not hashable, so identity is compared via id().
        to_remove_ids: set[int] = set()
        for later, earlier in duplicate_pairs:
            later.metadata["title_duplicate_of"] = earlier.url
            to_remove_ids.add(id(later))

        return [a for a in articles if id(a) not in to_remove_ids]

    async def _vector_dedup(self, articles: list[ArticleData]) -> list[ArticleData]:
        """Layer 4: Vector similarity deduplication."""
        if len(articles) < 2:
            return articles

        try:
            # Use vector deduplicator
            unique = await self.vector_dedup.deduplicate_by_content(
                articles,
                keep_first=True,
            )

            # Mark removed articles (use URL comparison since ArticleData
            # is not hashable and cannot be placed in a set).
            unique_urls = {a.url for a in unique}
            for article in articles:
                if article.url not in unique_urls:
                    article.metadata["vector_duplicate"] = True

            return unique

        except Exception as e:
            self._logger.warning(f"Vector deduplication failed: {e}")
            return articles

    async def _find_url_duplicate_groups(
        self,
        articles: list[ArticleData],
    ) -> list[list[ArticleData]]:
        """Find groups of articles with duplicate URLs."""
        groups = defaultdict(list)

        for article in articles:
            url_hash = self.hash_dedup.generate_url_hash(article.url)
            groups[url_hash].append(article)

        # Return only groups with more than one article
        return [group for group in groups.values() if len(group) > 1]

    def _merge_overlapping_groups(
        self,
        groups: list[list[ArticleData]],
    ) -> list[list[ArticleData]]:
        """
        Merge overlapping duplicate groups.

        Args:
            groups: List of groups that may overlap

        Returns:
            List of merged groups
        """
        if not groups:
            return []

        # Build article to group mapping
        article_to_groups = defaultdict(list)

        for i, group in enumerate(groups):
            for article in group:
                article_to_groups[article.url].append(i)

        # Merge overlapping groups using union-find
        parent = list(range(len(groups)))

        def find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(x: int, y: int) -> None:
            px, py = find(x), find(y)
            if px != py:
                parent[px] = py

        # Unite groups that share articles
        for group_indices in article_to_groups.values():
            if len(group_indices) > 1:
                for i in range(1, len(group_indices)):
                    union(group_indices[0], group_indices[i])

        # Collect merged groups
        merged = defaultdict(set)

        for i, group in enumerate(groups):
            root = find(i)
            for article in group:
                merged[root].add(article)

        # Convert to list of lists
        return [list(group) for group in merged.values() if len(group) > 1]

    async def get_dedup_stats(self) -> dict[str, Any]:
        """
        Get statistics on deduplication.

        Returns:
            Dictionary with deduplication statistics
        """
        hash_stats = await self.hash_dedup.get_stats()

        return {
            "url_hashes_stored": hash_stats.get("url_hashes", 0),
            "content_hashes_stored": hash_stats.get("content_hashes", 0),
            "total_hashes_stored": hash_stats.get("total", 0),
            "title_threshold": self.title_dedup.threshold,
            "vector_threshold": self.vector_dedup.threshold,
            "vector_enabled": self.vector_dedup.embedding_service is not None,
        }
