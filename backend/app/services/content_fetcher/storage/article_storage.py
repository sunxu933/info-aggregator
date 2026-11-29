"""
Unified storage interface for articles.

Handles article persistence with duplicate handling and metadata enrichment.
"""

import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from typing import TypedDict

    class _BatchStoreResult(TypedDict):
        """``batch_store`` 的返回结构（int 计数 + str 错误列表，异构 dict）。"""

        total: int
        created: int
        updated: int
        failed: int
        errors: list[str]

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.utils.logger import get_logger
from app.utils.textutils import count_words, sanitize_published_at
from app.utils.timeutils import utcnow_naive

from ..models import ArticleData

logger = get_logger(__name__)


def _json_safe(value: Any) -> Any:
    """Recursively convert values to JSON-serializable types.

    Parsers put datetime objects into metadata (published_at/updated_at);
    the ``extra_metadata`` column is JSONB and Postgres rejects datetimes.
    """
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


class ArticleStorage:
    """
    Unified storage interface for articles.

    Handles:
    - Article creation and updates
    - Duplicate detection
    - Metadata enrichment
    - Error tracking
    """

    def __init__(self, db_session: AsyncSession) -> None:
        """
        Initialize article storage.

        Args:
            db_session: Database session
        """
        self.session = db_session
        self._logger = logger

    async def store_article(self, article_data: ArticleData) -> Article | None:
        """
        Store an article in the database.

        Args:
            article_data: Article data to store

        Returns:
            Created Article instance or None on failure
        """
        try:
            # Check for existing article by URL
            existing = await self._find_by_url(
                article_data.url, article_data.source_id
            )

            if existing:
                self._logger.debug(f"Article already exists: {article_data.url}")
                # Update if needed
                return await self._update_article(existing, article_data)

            # Create new article
            return await self._create_article(article_data)

        except Exception as e:
            self._logger.error(f"Error storing article {article_data.url}: {e}")
            return None

    async def batch_store(
        self,
        articles: list[ArticleData],
    ) -> "_BatchStoreResult":
        """
        Store multiple articles in batch.

        Bulk-fetches existing articles by URL in one query to avoid
        N+1 duplicate-check queries (O(N) → O(1)).

        Args:
            articles: List of articles to store

        Returns:
            Dictionary with storage results
        """
        results: _BatchStoreResult = {
            "total": len(articles),
            "created": 0,
            "updated": 0,
            "failed": 0,
            "errors": [],
        }

        if not articles:
            return results

        # ── Bulk pre-fetch existing articles by URL ───────────────────
        # A3: 查询失败才回退逐条查询。空 dict 是合法结果（首次抓取常态：
        # bulk 查询成功但库里没有任何已存在文章），不能当成失败 ——
        # 之前 `not existing_map` 把它误判成 bulk 失败，每篇文章多打
        # 一次 _find_by_url，整个批次退化成 N+1。
        existing_map = await self._bulk_find_by_articles(articles)

        for article_data in articles:
            try:
                if existing_map is None:
                    existing = await self._find_by_url(
                        article_data.url, article_data.source_id
                    )
                else:
                    existing = existing_map.get(
                        (article_data.source_id, article_data.url)
                    )
                if existing:
                    result = await self._update_article(existing, article_data)
                    results["updated"] += 1
                else:
                    result = await self._create_article(article_data)
                    results["created"] += 1

                if result is None:
                    results["failed"] += 1

            except Exception as e:
                results["failed"] += 1
                results["errors"].append(str(e))

                # Limit error list size
                if len(results["errors"]) >= 10:
                    results["errors"].append("... (additional errors truncated)")
                    break

        return results

    async def _find_by_url(
        self, url: str, source_id: int | None = None
    ) -> Article | None:
        conditions = [Article.url == url]
        if source_id is not None:
            conditions.append(Article.source_id == source_id)
        result = await self.session.execute(select(Article).where(*conditions))
        return result.scalar_one_or_none()

    async def _bulk_find_by_articles(
        self, articles: list[ArticleData]
    ) -> dict[tuple[int | None, str], Article] | None:
        try:
            existing_result = await self.session.execute(
                select(Article).where(
                    Article.source_id.in_({a.source_id for a in articles}),
                    Article.url.in_({a.url for a in articles}),
                )
            )
            return {
                (a.source_id, a.url): a
                for a in existing_result.scalars().all()
            }
        except Exception as exc:
            self._logger.warning(
                "Bulk existing-article lookup failed, falling back per item: %s",
                exc,
            )
            return None

    async def _create_article(self, article_data: ArticleData) -> Article:
        """
        Create a new article.

        Args:
            article_data: Article data

        Returns:
            Created Article instance
        """
        # Enrich metadata
        metadata = article_data.metadata.copy() if article_data.metadata else {}
        metadata["word_count"] = self._estimate_word_count(article_data.content)
        metadata["language"] = self._detect_language(article_data.content)
        metadata = _json_safe(metadata)

        # Calculate reading time
        word_count = metadata.get("word_count", 0)
        reading_time = max(1, round(word_count / 250))  # 250 words per minute

        # Normalize published_at to naive UTC for TIMESTAMP WITHOUT TIME ZONE column.
        # Workers (rss/api) emit tz-aware datetimes; asyncpg rejects mixed tz/naive.
        # sanitize_published_at 丢弃明显未来/过旧的源站日期 (研讨会页写"12月
        # 举行"被当成发布日期, 生产时间榜曾全是未来日期), 丢掉后回退 fetched_at。
        # normalize_naive=True: naive 且带时间分量的按 +08:00 归一 (中文站
        # "北京时间无标记"原样当 UTC 会凭空"新" 8 小时, 生产实测 62 篇)。
        pub_naive = sanitize_published_at(article_data.published_at, normalize_naive=True)
        if pub_naive is not None and pub_naive.tzinfo is not None:
            pub_naive = pub_naive.astimezone(UTC).replace(tzinfo=None)

        article = Article(
            source_id=article_data.source_id,
            domain_id=article_data.domain_id,
            title=article_data.title,
            url=article_data.url,
            content=article_data.content,
            excerpt=article_data.excerpt,
            author=article_data.author,
            published_at=pub_naive,
            fetched_at=utcnow_naive(),
            word_count=word_count,
            language=metadata.get("language"),
            reading_time_minutes=reading_time,
            processing_status="pending",
            is_duplicate=False,
            extra_metadata=metadata,
        )

        self.session.add(article)
        await self.session.flush()

        self._logger.info(f"Created article: {article.id} - {article.title[:50]}")

        return article

    async def _update_article(
        self,
        existing: Article,
        article_data: ArticleData,
    ) -> Article:
        """
        Update an existing article.

        Args:
            existing: Existing article instance
            article_data: New article data

        Returns:
            Updated article instance
        """
        # Update fields if they're missing
        update_needed = False

        # 自愈闸 (2026-11-29): 插入路径自 2026-11-25 起丢弃明显未来/过旧的
        # 源站日期, 但更新路径此前只补缺失字段、不碰 published_at —— 闸上线
        # 前入库的未来日期 (研讨会页写活动日期) 永远不会被治愈。这里对存量
        # 行重跑同一把尺子, 不可信日期置空 (展示层回退 fetched_at)。
        if existing.published_at is not None and sanitize_published_at(existing.published_at) is None:
            existing.published_at = None
            update_needed = True

        if not existing.content and article_data.content:
            existing.content = article_data.content
            update_needed = True

        if not existing.excerpt and article_data.excerpt:
            existing.excerpt = article_data.excerpt
            update_needed = True

        if not existing.author and article_data.author:
            existing.author = article_data.author
            update_needed = True

        # Update metadata
        if existing.extra_metadata is None:
            existing.extra_metadata = {}

        for key, value in (article_data.metadata or {}).items():
            if key not in existing.extra_metadata:
                existing.extra_metadata[key] = _json_safe(value)
                update_needed = True

        # Update word count if content changed
        if update_needed:
            word_count = self._estimate_word_count(existing.content)
            existing.word_count = word_count
            existing.reading_time_minutes = max(1, round(word_count / 250))
            existing.updated_at = datetime.now(UTC)

            await self.session.flush()

            self._logger.debug(f"Updated article: {existing.id}")

        return existing

    async def mark_duplicate(
        self,
        article: Article,
        duplicate_of: Article,
        reason: str = "title_similarity",
    ) -> None:
        """
        Mark an article as a duplicate.

        Args:
            article: Article to mark as duplicate
            duplicate_of: Original article
            reason: Reason for duplicate marking
        """
        article.is_duplicate = True
        article.duplicate_of = duplicate_of.id

        if article.extra_metadata is None:
            article.extra_metadata = {}

        article.extra_metadata["duplicate_reason"] = reason
        article.extra_metadata["duplicate_of_url"] = duplicate_of.url

        await self.session.flush()

        self._logger.info(f"Marked article {article.id} as duplicate of {duplicate_of.id}")

    async def get_pending_articles(
        self,
        limit: int = 100,
    ) -> list[Article]:
        """
        Get articles pending processing.

        Args:
            limit: Maximum number of articles to return

        Returns:
            List of pending articles
        """
        result = await self.session.execute(
            select(Article)
            .where(Article.processing_status == "pending")
            .where(Article.is_duplicate.is_not(True))
            .order_by(Article.fetched_at.desc())
            .limit(limit)
        )

        return list(result.scalars().all())

    async def update_processing_status(
        self,
        article: Article,
        status: str,
        error_message: str | None = None,
    ) -> None:
        """
        Update article processing status.

        Args:
            article: Article to update
            status: New processing status
            error_message: Optional error message
        """
        article.transition_to(status)
        article.error_message = error_message
        article.updated_at = datetime.now(UTC)

        await self.session.flush()

    async def get_source_stats(self, source_id: int) -> dict[str, Any]:
        """
        Get statistics for a source.

        Args:
            source_id: Source ID

        Returns:
            Dictionary with source statistics
        """
        result = await self.session.execute(
            select(
                func.count(Article.id).label("total"),
                func.sum(case((Article.is_duplicate, 1), else_=0)).label("duplicates"),
                func.sum(case((Article.processing_status == "completed", 1), else_=0)).label("completed"),
            )
            .where(Article.source_id == source_id)
        )

        row = result.one()

        return {
            "total_articles": row.total or 0,
            "duplicate_count": row.duplicates or 0,
            "completed_count": row.completed or 0,
            "pending_count": (row.total or 0) - (row.completed or 0),
        }

    def _estimate_word_count(self, content: str | None) -> int:
        """Estimate word count of content."""
        # count_words: CJK 逐字 + 其余按词 (\b\w+\b 对中文失效, 中文整段算 1 "词")
        return count_words(content)

    def _detect_language(self, content: str | None) -> str | None:
        """Detect language from content."""
        if not content:
            return None

        # Simple heuristic: check for Chinese characters
        has_chinese = any("一" <= char <= "鿿" for char in content)

        if has_chinese:
            return "zh"

        # Default to English
        return "en"
