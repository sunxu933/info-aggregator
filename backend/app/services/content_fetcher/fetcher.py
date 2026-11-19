"""
Main content fetcher orchestrator.

Coordinates content fetching from multiple source types using specialized workers.
"""

import asyncio
import time
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ssrf import validate_outbound_url
from app.models.domain import Domain
from app.models.source import Source
from app.utils.logger import get_logger
from app.utils.timeutils import utcnow_naive

from .deduplicator import CrossSourceDeduplicator
from .models import ArticleData, FetchResult, FetchStatus
from .parsers import ArticleParser
from .storage import ArticleStorage
from .workers import APIWorker, RSSWorker, WebWorker

if TYPE_CHECKING:
    from redis.asyncio import Redis

    from app.services.embedding.factory import EmbeddingService

logger = get_logger(__name__)


class ContentFetcher:
    """
    Main orchestrator for content fetching.

    Routes fetch requests to appropriate workers based on source type,
    handles deduplication, and stores results.
    """

    # Worker type mapping (source_type → worker)
    WORKER_TYPES = {
        "rss": "rss",
        "blog": "web",          # Changed: blog without RSS → web worker
        "web": "web",
        "api": "api",
        "news": "web",
    }

    # fetch_strategy → worker mapping (takes priority over source_type)
    FETCH_STRATEGY_WORKER = {
        "rss": "rss",
        "web_scrape": "web",
        "search": "web",
        "api": "api",
    }

    def __init__(
        self,
        db_session: AsyncSession,
        redis_client: "Redis | None",
        config: dict | None = None,
    ) -> None:
        """
        Initialize the content fetcher.

        Args:
            db_session: Database session
            redis_client: Redis client for caching
            config: Optional configuration dictionary
        """
        self.session = db_session
        self.redis = redis_client
        self.config = config or {}

        # Initialize components
        self.article_parser = ArticleParser()
        self.storage = ArticleStorage(db_session)

        # Initialize deduplicator
        self.deduplicator = CrossSourceDeduplicator(
            redis_client=redis_client,
            embedding_service=self._get_embedding_service(),
        )

        # Workers will be initialized on first use
        self._workers: dict[str, RSSWorker | WebWorker | APIWorker] | None = None
        self._logger = logger

    def _get_embedding_service(self) -> "EmbeddingService | None":
        """Get embedding service for vector deduplication."""
        # Lazy import to avoid circular dependencies
        try:
            from app.services.embedding.factory import get_embedding_service
            return get_embedding_service()
        except Exception:
            logger.warning("Embedding service not available, vector deduplication disabled")
            return None

    @property
    def workers(self) -> dict[str, RSSWorker | WebWorker | APIWorker]:
        """Lazy initialization of workers."""
        if self._workers is None:
            self._workers = {
                "rss": RSSWorker(),
                "web": WebWorker(article_parser=self.article_parser),
                "api": APIWorker(article_parser=self.article_parser),
            }
        return self._workers

    async def init_workers(self) -> None:
        """Initialize async workers (like Playwright)."""
        web_worker = self.workers.get("web")
        if isinstance(web_worker, WebWorker):
            await web_worker.init()

    async def shutdown_workers(self) -> None:
        """Shutdown async workers."""
        web_worker = self.workers.get("web")
        if isinstance(web_worker, WebWorker):
            await web_worker.shutdown()

    @staticmethod
    async def _is_blocked_by_robots(worker: object, source: Source) -> bool:
        """这个源是不是被 robots.txt 挡住了？

        抓取为空时用来区分"页面没抓到"与"页面抓到了但没新文章"。
        robots 检查器有 per-domain 缓存，所以这里的复查几乎不产生额外请求。

        Args:
            worker: 实际执行抓取的 worker
            source: 信源

        Returns:
            True = robots.txt 明确禁止抓这个 URL
        """
        checker = getattr(worker, "robots_checker", None)
        if checker is None or not getattr(source, "url", None):
            return False
        try:
            return not await checker.can_fetch(source.url)
        except Exception:
            # 判不出来就当没被挡 —— 不能因为检查器出错就把源判死
            return False

    async def fetch_source(self, source: Source) -> FetchResult:
        """
        Fetch content from a single source.

        Args:
            source: Source to fetch from

        Returns:
            FetchResult with articles and metadata
        """
        start_time = time.time()
        result = FetchResult(
            source_id=source.id,
            status=FetchStatus.SUCCESS,
        )

        # Check if source is healthy
        if not source.is_healthy():
            result.status = FetchStatus.SKIPPED
            result.add_error(f"Source {source.id} is not healthy for fetching")
            result.metadata["skip_reason"] = "unhealthy_source"
            return result

        try:
            # SSRF guard: never fetch user-supplied URLs that resolve to
            # private/loopback/metadata addresses.
            if source.url:
                await validate_outbound_url(source.url)
            # 直接属性访问让 mypy 收窄出 str（getattr 的类型不参与收窄）
            if source.rss_url:
                await validate_outbound_url(source.rss_url)

            # Determine worker type
            worker_type = self._get_worker_type(source)

            # Get appropriate worker
            worker = self.workers.get(worker_type)
            if worker is None:
                result.status = FetchStatus.FAILED
                result.add_error(f"No worker available for type: {worker_type}")
                return result

            # Fetch articles
            articles = await worker.fetch(source)

            # A5: worker.fetch() 返回 None 表示 worker 内部异常（区别于
            # "成功但 0 篇" 的 []）。异常详情 worker 已记日志，这里写固定
            # 文案即可按 source_id 关联到 worker 日志。
            if articles is None:
                result.articles = []
                result.status = FetchStatus.FAILED
                result.add_error("Worker fetch failed (see worker logs for details)")
                source.record_crawl_result(False)
            else:
                result.articles = articles

                # A4: record_crawl_result 必须在状态判定**之后**调用。
                # 之前在判定前无条件按 len(articles) 记 —— 页面抓取成功但
                # 0 新文章（PARTIAL，每个源每天都有）也被记成失败，
                # consecutive_failures 一路累积把健康源推向 suspended。
                if len(articles) == 0:
                    # 区分两种"空"：
                    #
                    # - **页面根本没抓到**（robots 禁止 / 浏览器不可用 / SSRF 拦截）
                    #   → 这是**失败**，该源要被记失败、连续失败后被隔离；
                    # - **页面抓到了但没有新文章**（去重后为空）→ 这是**正常**的
                    #   健康抓取，记成功。
                    #
                    # 之前一律标 PARTIAL，而 ``fetch_tasks`` 把 PARTIAL 当成功 ——
                    # 于是 robots 禁止的源被记成"抓取成功"，既不计入失败率，
                    # 也永远不会被自动隔离，每小时白抓一次。
                    if await self._is_blocked_by_robots(worker, source):
                        result.status = FetchStatus.FAILED
                        result.add_error("Blocked by robots.txt")
                        source.record_crawl_result(False)
                    else:
                        result.status = FetchStatus.PARTIAL
                        result.add_error("No articles fetched")
                        # 页面抓到了、只是没有新文章 = 健康抓取
                        source.record_crawl_result(True)
                else:
                    source.record_crawl_result(True)

        except Exception as e:
            self._logger.error(f"Error fetching source {source.id}: {e}")
            result.status = FetchStatus.FAILED
            result.add_error(str(e))
            source.record_crawl_result(False)

        finally:
            result.fetch_time = time.time() - start_time
            result.metadata["worker_type"] = self._get_worker_type(source)

        return result

    async def batch_fetch(
        self,
        sources: list[Source],
        concurrency: int = 5,
    ) -> list[FetchResult]:
        """
        Fetch content from multiple sources concurrently.

        Args:
            sources: List of sources to fetch
            concurrency: Maximum concurrent fetches

        Returns:
            List of FetchResults
        """
        semaphore = asyncio.Semaphore(concurrency)

        async def fetch_with_semaphore(source: Source) -> FetchResult:
            async with semaphore:
                return await self.fetch_source(source)

        tasks = [fetch_with_semaphore(source) for source in sources]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        # Convert exceptions to failed results
        # gather(return_exceptions=True) 会把 BaseException（含 CancelledError）
        # 原样放进结果；只判 Exception 会漏掉 CancelledError，导致异常对象
        # 本身被塞进 fetch_results。按 BaseException 判别才与 gather 语义一致。
        fetch_results: list[FetchResult] = []
        for i, result in enumerate(results):
            if isinstance(result, BaseException):
                fetch_results.append(
                    FetchResult(
                        source_id=sources[i].id,
                        status=FetchStatus.FAILED,
                        errors=[str(result)],
                    )
                )
            else:
                fetch_results.append(result)

        return fetch_results

    async def _unmark_dedup_url(
        self, url: str, content: str | None = None, domain_id: int | None = None
    ) -> None:
        dedup = self.deduplicator.hash_dedup.for_domain(domain_id)
        try:
            await dedup.unmark_url(url)
            if content:
                await dedup.unmark_content(content)
        except Exception as e:
            self._logger.warning(f"Failed to unmark dedup seen-key for {url}: {e}")

    async def process_domain(
        self,
        domain_id: int,
        process_and_deduplicate: bool = True,
    ) -> dict[str, Any]:
        """
        Fetch and process all content for a domain.

        Args:
            domain_id: Domain ID to process
            process_and_deduplicate: Whether to deduplicate and store

        Returns:
            Dictionary with processing results
        """
        # Get domain
        domain_result = await self.session.execute(
            select(Domain).where(Domain.id == domain_id)
        )
        domain = domain_result.scalar_one_or_none()

        if domain is None:
            raise ValueError(f"Domain {domain_id} not found")

        # Get active sources for domain
        sources_result = await self.session.execute(
            select(Source)
            .where(Source.domain_id == domain_id)
            .where(Source.is_active)
            .where(Source.status == "active")
        )
        sources = list(sources_result.scalars().all())

        if not sources:
            return {
                "domain_id": domain_id,
                "source_count": 0,
                "article_count": 0,
                "duplicate_count": 0,
                "stored_count": 0,
                "errors": ["No active sources found for domain"],
            }

        # Batch fetch from all sources
        results = await self.batch_fetch(sources)

        # Collect all articles
        all_articles: list[ArticleData] = []
        total_errors: list[str] = []

        for result in results:
            all_articles.extend(result.articles)
            total_errors.extend(result.errors)

        if process_and_deduplicate:
            # Deduplicate articles
            unique_articles = await self.deduplicator.deduplicate_articles(
                all_articles,
            )

            # Store articles
            stored_count = 0
            for article_data in unique_articles:
                try:
                    stored = await self.storage.store_article(article_data)
                    if stored is None:
                        # store_article 把异常吞成 None（返回 None = 入库失败）：
                        # 必须回滚去重阶段写入的 Redis seen 标记，否则该 URL
                        # 在 7 天 TTL 内一直被判重复，文章永久丢失。
                        await self._unmark_dedup_url(
                            article_data.url, article_data.content, article_data.domain_id
                        )
                    else:
                        stored_count += 1
                except Exception as e:
                    self._logger.error(f"Error storing article: {e}")
                    total_errors.append(str(e))
                    # 入库抛异常同样回滚 seen 标记（补偿）
                    await self._unmark_dedup_url(
                            article_data.url, article_data.content, article_data.domain_id
                        )

            return {
                "domain_id": domain_id,
                "domain_name": domain.name,
                "source_count": len(sources),
                "article_count": len(all_articles),
                "duplicate_count": len(all_articles) - len(unique_articles),
                "stored_count": stored_count,
                "errors": total_errors[:10],  # Limit errors in response
            }

        return {
            "domain_id": domain_id,
            "domain_name": domain.name,
            "source_count": len(sources),
            "article_count": len(all_articles),
            "duplicate_count": 0,
            "stored_count": 0,
            "errors": total_errors[:10],
        }

    def _get_worker_type(self, source: Source) -> str:
        """
        Determine appropriate worker type for a source.

        Priority: fetch_strategy → source_type → rss_url → default web

        Args:
            source: Source to classify

        Returns:
            Worker type string
        """
        # 1. fetch_strategy takes highest priority
        if source.fetch_strategy in self.FETCH_STRATEGY_WORKER:
            return self.FETCH_STRATEGY_WORKER[source.fetch_strategy]

        # 2. Lookup by source_type
        if source.source_type in self.WORKER_TYPES:
            return self.WORKER_TYPES[source.source_type]

        # 3. Check for RSS URL
        if source.rss_url:
            return "rss"

        # 4. Default to web worker
        return "web"

    async def get_fetch_stats(self, domain_id: int | None = None) -> dict[str, Any]:
        """
        Get statistics about recent fetches.

        Args:
            domain_id: Optional domain ID to filter by

        Returns:
            Dictionary with fetch statistics
        """
        # This would typically query a fetch_stats table or similar
        # For now, return basic info
        from sqlalchemy import func, select

        query = select(func.count(Source.id)).where(Source.is_active)

        if domain_id:
            query = query.where(Source.domain_id == domain_id)

        result = await self.session.execute(query)
        active_source_count = result.scalar()

        return {
            "domain_id": domain_id,
            "active_source_count": active_source_count,
            "last_fetch_at": utcnow_naive().isoformat(),
        }
