"""
Unit tests for ContentFetcher orchestrator.

Covers source routing, batch fetching, domain processing,
worker type resolution, and error handling.
"""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.content_fetcher.fetcher import ContentFetcher
from app.services.content_fetcher.models import ArticleData, FetchResult, FetchStatus

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_source(
    source_id: int = 1,
    url: str = "https://www.example.com",
    rss_url: str | None = None,
    source_type: str = "rss",
    fetch_strategy: str | None = None,
    domain_id: int = 10,
    is_active: bool = True,
    status: str = "active",
    consecutive_failures: int = 0,
) -> MagicMock:
    """Create a mock Source object."""
    source = MagicMock(spec=[
        "id", "url", "rss_url", "source_type", "domain_id",
        "is_active", "status", "consecutive_failures",
        "is_healthy", "record_crawl_result", "metadata",
        "fetch_strategy",  # added 2026-06-27 (fetch_strategy routing)
    ])
    source.id = source_id
    source.url = url
    source.rss_url = rss_url
    source.source_type = source_type
    source.domain_id = domain_id
    source.is_active = is_active
    source.status = status
    source.consecutive_failures = consecutive_failures
    source.metadata = {}
    if fetch_strategy is not None:
        source.fetch_strategy = fetch_strategy
    source.is_healthy.return_value = (
        is_active and status == "active" and consecutive_failures < 5
    )
    return source


def _make_fetcher(
    db_session: AsyncSession | None = None,
    redis_client: MagicMock | None = None,
) -> ContentFetcher:
    """Create a ContentFetcher with mocked dependencies."""
    if db_session is None:
        db_session = AsyncMock(spec=AsyncSession)
    if redis_client is None:
        redis_client = MagicMock()

    with patch(
        "app.services.content_fetcher.fetcher.CrossSourceDeduplicator",
    ) as mock_dedup_cls:
        mock_dedup_cls.return_value = MagicMock()
        fetcher = ContentFetcher(
            db_session=db_session,
            redis_client=redis_client,
        )

    return fetcher


SAMPLE_ARTICLE = ArticleData(
    title="Test Article",
    url="https://www.example.com/article/1",
    content="Article content.",
    excerpt="Summary.",
    author="Author",
    source_id=1,
    domain_id=10,
    metadata={},
)


# ---------------------------------------------------------------------------
# Initialization
# ---------------------------------------------------------------------------


class TestContentFetcherInit:
    """Tests for ContentFetcher initialization."""

    def test_init_stores_session_and_redis(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        redis = MagicMock()
        fetcher = _make_fetcher(db_session=session, redis_client=redis)

        assert fetcher.session is session
        assert fetcher.redis is redis

    def test_init_creates_parser_and_storage(self) -> None:
        fetcher = _make_fetcher()

        assert fetcher.article_parser is not None
        assert fetcher.storage is not None

    def test_init_workers_is_none(self) -> None:
        fetcher = _make_fetcher()

        assert fetcher._workers is None

    def test_workers_lazy_initialization(self) -> None:
        fetcher = _make_fetcher()

        # Mock worker creation since RSSWorker init signature differs
        with patch("app.services.content_fetcher.fetcher.RSSWorker"), \
             patch("app.services.content_fetcher.fetcher.WebWorker"), \
             patch("app.services.content_fetcher.fetcher.APIWorker"):
            workers = fetcher.workers
            assert "rss" in workers
            assert "web" in workers
            assert "api" in workers

            # Second access returns same instance
            assert fetcher.workers is workers

    def test_config_defaults_to_empty_dict(self) -> None:
        fetcher = _make_fetcher()
        assert fetcher.config == {}

    def test_config_with_custom_value(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        redis = MagicMock()
        with patch(
            "app.services.content_fetcher.fetcher.CrossSourceDeduplicator",
        ) as mock_dedup_cls:
            mock_dedup_cls.return_value = MagicMock()
            fetcher = ContentFetcher(
                db_session=session,
                redis_client=redis,
                config={"timeout": 60},
            )
        assert fetcher.config == {"timeout": 60}

    def test_workers_creates_rss_worker_with_correct_args(self) -> None:
        fetcher = _make_fetcher()

        with patch("app.services.content_fetcher.fetcher.RSSWorker") as mock_rss, \
             patch("app.services.content_fetcher.fetcher.WebWorker") as mock_web, \
             patch("app.services.content_fetcher.fetcher.APIWorker") as mock_api:
            _ = fetcher.workers

            # RSSWorker's current constructor takes only timeout/retries/UA.
            mock_rss.assert_called_once_with()
            mock_web.assert_called_once_with(
                article_parser=fetcher.article_parser,
            )
            mock_api.assert_called_once_with(
                article_parser=fetcher.article_parser,
            )

    def test_workers_returns_same_instance_on_repeated_access(self) -> None:
        fetcher = _make_fetcher()

        with patch("app.services.content_fetcher.fetcher.RSSWorker") as mock_rss, \
             patch("app.services.content_fetcher.fetcher.WebWorker") as mock_web, \
             patch("app.services.content_fetcher.fetcher.APIWorker") as mock_api:
            workers_first = fetcher.workers
            workers_second = fetcher.workers

            assert workers_first is workers_second
            # Workers should only be constructed once
            assert mock_rss.call_count == 1
            assert mock_web.call_count == 1
            assert mock_api.call_count == 1


# ---------------------------------------------------------------------------
# _get_worker_type
# ---------------------------------------------------------------------------


class TestGetWorkerType:
    """Tests for ContentFetcher._get_worker_type."""

    def test_rss_type(self) -> None:
        fetcher = _make_fetcher()
        source = _make_source(source_type="rss")
        assert fetcher._get_worker_type(source) == "rss"

    def test_blog_type_maps_to_rss(self) -> None:
        """Blog sources without RSS route to the web worker (2026 change)."""
        fetcher = _make_fetcher()
        source = _make_source(source_type="blog")
        assert fetcher._get_worker_type(source) == "web"

    def test_web_type(self) -> None:
        fetcher = _make_fetcher()
        source = _make_source(source_type="web")
        assert fetcher._get_worker_type(source) == "web"

    def test_api_type(self) -> None:
        fetcher = _make_fetcher()
        source = _make_source(source_type="api")
        assert fetcher._get_worker_type(source) == "api"

    def test_news_type_maps_to_web(self) -> None:
        fetcher = _make_fetcher()
        source = _make_source(source_type="news")
        assert fetcher._get_worker_type(source) == "web"

    def test_unknown_type_with_rss_url(self) -> None:
        fetcher = _make_fetcher()
        source = _make_source(source_type="unknown", rss_url="https://example.com/feed.xml")
        assert fetcher._get_worker_type(source) == "rss"

    def test_unknown_type_without_rss_url_defaults_to_web(self) -> None:
        fetcher = _make_fetcher()
        source = _make_source(source_type="unknown", rss_url=None)
        assert fetcher._get_worker_type(source) == "web"


# ---------------------------------------------------------------------------
# fetch_source
# ---------------------------------------------------------------------------


class TestFetchSource:
    """Tests for ContentFetcher.fetch_source."""

    def _setup_workers(self, fetcher: ContentFetcher, mock_worker: MagicMock) -> None:
        """Set up mock workers dict, bypassing the workers property."""
        fetcher._workers = {"rss": mock_worker, "web": mock_worker, "api": mock_worker}

    @pytest.mark.asyncio
    async def test_fetch_source_success(self) -> None:
        fetcher = _make_fetcher()
        source = _make_source()

        mock_worker = AsyncMock()
        mock_worker.fetch = AsyncMock(return_value=[SAMPLE_ARTICLE])

        self._setup_workers(fetcher, mock_worker)
        result = await fetcher.fetch_source(source)

        assert result.status == FetchStatus.SUCCESS
        assert len(result.articles) == 1
        assert result.fetch_time >= 0

    @pytest.mark.asyncio
    async def test_fetch_source_skips_unhealthy(self) -> None:
        fetcher = _make_fetcher()
        source = _make_source(consecutive_failures=10)
        source.is_healthy.return_value = False

        result = await fetcher.fetch_source(source)

        assert result.status == FetchStatus.SKIPPED
        assert result.metadata.get("skip_reason") == "unhealthy_source"

    @pytest.mark.asyncio
    async def test_fetch_source_partial_when_no_articles(self) -> None:
        fetcher = _make_fetcher()
        source = _make_source()

        mock_worker = AsyncMock()
        mock_worker.fetch = AsyncMock(return_value=[])

        self._setup_workers(fetcher, mock_worker)
        result = await fetcher.fetch_source(source)

        assert result.status == FetchStatus.PARTIAL
        assert len(result.articles) == 0

    @pytest.mark.asyncio
    async def test_fetch_source_failed_when_blocked_by_robots(self) -> None:
        """robots.txt 禁止 = **失败**，不是"抓到但没新文章"。

        之前一律标 PARTIAL，而 ``fetch_tasks`` 把 PARTIAL 当成功 ——
        robots 禁止的源被记成"抓取成功"，既不计入失败率，也永远不会被
        自动隔离，每小时白抓一次。
        """
        fetcher = _make_fetcher()
        source = _make_source()

        mock_worker = AsyncMock()
        mock_worker.fetch = AsyncMock(return_value=[])
        mock_worker.robots_checker.can_fetch = AsyncMock(return_value=False)

        self._setup_workers(fetcher, mock_worker)
        result = await fetcher.fetch_source(source)

        assert result.status == FetchStatus.FAILED
        assert any("robots" in e.lower() for e in result.errors)
        # 失败要计入连续失败次数，源才会被自动隔离
        source.record_crawl_result.assert_called_once_with(False)

    @pytest.mark.asyncio
    async def test_fetch_source_partial_when_robots_allows_but_no_articles(self) -> None:
        """robots 允许、只是这次没有新文章 → 仍然是 PARTIAL（正常情况）。"""
        fetcher = _make_fetcher()
        source = _make_source()

        mock_worker = AsyncMock()
        mock_worker.fetch = AsyncMock(return_value=[])
        mock_worker.robots_checker.can_fetch = AsyncMock(return_value=True)

        self._setup_workers(fetcher, mock_worker)
        result = await fetcher.fetch_source(source)

        assert result.status == FetchStatus.PARTIAL
        assert len(result.articles) == 0

    @pytest.mark.asyncio
    async def test_fetch_source_failed_when_no_worker(self) -> None:
        fetcher = _make_fetcher()
        source = _make_source(source_type="unknown_type", rss_url=None)

        # Clear workers dict to trigger "No worker available"
        fetcher._workers = {}
        result = await fetcher.fetch_source(source)

        assert result.status == FetchStatus.FAILED

    @pytest.mark.asyncio
    async def test_fetch_source_handles_exception(self) -> None:
        fetcher = _make_fetcher()
        source = _make_source()

        mock_worker = AsyncMock()
        mock_worker.fetch = AsyncMock(side_effect=Exception("network error"))

        self._setup_workers(fetcher, mock_worker)
        result = await fetcher.fetch_source(source)

        assert result.status == FetchStatus.FAILED
        assert len(result.errors) > 0

    @pytest.mark.asyncio
    async def test_fetch_source_records_crawl_result(self) -> None:
        fetcher = _make_fetcher()
        source = _make_source()

        mock_worker = AsyncMock()
        mock_worker.fetch = AsyncMock(return_value=[SAMPLE_ARTICLE])

        self._setup_workers(fetcher, mock_worker)
        await fetcher.fetch_source(source)

        source.record_crawl_result.assert_called_once_with(True)

    @pytest.mark.asyncio
    async def test_fetch_source_records_failure_on_exception(self) -> None:
        fetcher = _make_fetcher()
        source = _make_source()

        mock_worker = AsyncMock()
        mock_worker.fetch = AsyncMock(side_effect=Exception("error"))

        self._setup_workers(fetcher, mock_worker)
        await fetcher.fetch_source(source)

        source.record_crawl_result.assert_called_once_with(False)

    @pytest.mark.asyncio
    async def test_fetch_source_sets_metadata(self) -> None:
        fetcher = _make_fetcher()
        source = _make_source()

        mock_worker = AsyncMock()
        mock_worker.fetch = AsyncMock(return_value=[SAMPLE_ARTICLE])

        self._setup_workers(fetcher, mock_worker)
        result = await fetcher.fetch_source(source)

        assert "worker_type" in result.metadata

    @pytest.mark.asyncio
    async def test_fetch_source_records_crawl_success_when_no_articles(self) -> None:
        """A4: 页面抓到但 0 新文章（PARTIAL）= 健康抓取，记 True。

        旧实现把 record_crawl_result 放在状态判定前无条件按
        len(articles) 记 False，consecutive_failures 一路累积把
        健康源推向 suspended。
        """
        fetcher = _make_fetcher()
        source = _make_source()

        mock_worker = AsyncMock()
        mock_worker.fetch = AsyncMock(return_value=[])
        mock_worker.robots_checker.can_fetch = AsyncMock(return_value=True)

        self._setup_workers(fetcher, mock_worker)
        await fetcher.fetch_source(source)

        source.record_crawl_result.assert_called_once_with(True)

    @pytest.mark.asyncio
    async def test_fetch_source_failed_when_worker_returns_none(self) -> None:
        """A5: worker.fetch() 返回 None（内部异常）→ FAILED，而非 PARTIAL。

        None 表示 worker 出了异常（详情在 worker 日志里），区别于
        "成功但 0 篇"的 []；这个失败还要计入熔断。
        """
        fetcher = _make_fetcher()
        source = _make_source()

        mock_worker = AsyncMock()
        mock_worker.fetch = AsyncMock(return_value=None)

        self._setup_workers(fetcher, mock_worker)
        result = await fetcher.fetch_source(source)

        assert result.status == FetchStatus.FAILED
        assert result.articles == []
        assert len(result.errors) > 0
        source.record_crawl_result.assert_called_once_with(False)

    @pytest.mark.asyncio
    async def test_fetch_source_sets_worker_type_on_exception(self) -> None:
        """Even when an exception occurs, worker_type metadata is set in the finally block."""
        fetcher = _make_fetcher()
        source = _make_source()

        mock_worker = AsyncMock()
        mock_worker.fetch = AsyncMock(side_effect=Exception("network error"))

        self._setup_workers(fetcher, mock_worker)
        result = await fetcher.fetch_source(source)

        assert result.metadata.get("worker_type") == "rss"
        assert result.status == FetchStatus.FAILED

    @pytest.mark.asyncio
    async def test_fetch_source_fetch_time_is_recorded(self) -> None:
        fetcher = _make_fetcher()
        source = _make_source()

        mock_worker = AsyncMock()
        mock_worker.fetch = AsyncMock(return_value=[SAMPLE_ARTICLE])

        self._setup_workers(fetcher, mock_worker)
        result = await fetcher.fetch_source(source)

        assert result.fetch_time >= 0


# ---------------------------------------------------------------------------
# batch_fetch
# ---------------------------------------------------------------------------


class TestBatchFetch:
    """Tests for ContentFetcher.batch_fetch."""

    @pytest.mark.asyncio
    async def test_batch_fetch_multiple_sources(self) -> None:
        fetcher = _make_fetcher()
        sources = [_make_source(source_id=i) for i in range(1, 4)]

        with patch.object(
            fetcher, "fetch_source", new_callable=AsyncMock,
            return_value=FetchResult(source_id=1, status=FetchStatus.SUCCESS, articles=[SAMPLE_ARTICLE]),
        ):
            results = await fetcher.batch_fetch(sources)

        assert len(results) == 3
        for result in results:
            assert result.status == FetchStatus.SUCCESS

    @pytest.mark.asyncio
    async def test_batch_fetch_respects_concurrency(self) -> None:
        fetcher = _make_fetcher()
        sources = [_make_source(source_id=i) for i in range(1, 11)]

        with patch.object(
            fetcher, "fetch_source", new_callable=AsyncMock,
            return_value=FetchResult(source_id=1, status=FetchStatus.SUCCESS, articles=[SAMPLE_ARTICLE]),
        ):
            results = await fetcher.batch_fetch(sources, concurrency=3)

        assert len(results) == 10

    @pytest.mark.asyncio
    async def test_batch_fetch_handles_exceptions(self) -> None:
        fetcher = _make_fetcher()
        sources = [_make_source(source_id=1)]

        with patch.object(
            fetcher, "fetch_source", new_callable=AsyncMock,
            side_effect=Exception("unexpected error"),
        ):
            results = await fetcher.batch_fetch(sources)

        assert len(results) == 1
        assert results[0].status == FetchStatus.FAILED

    @pytest.mark.asyncio
    async def test_batch_fetch_empty_sources(self) -> None:
        fetcher = _make_fetcher()

        results = await fetcher.batch_fetch([])

        assert results == []

    @pytest.mark.asyncio
    async def test_batch_fetch_mixed_success_and_exception(self) -> None:
        fetcher = _make_fetcher()
        sources = [_make_source(source_id=i) for i in range(1, 4)]

        call_count = 0

        async def side_effect(source):
            nonlocal call_count
            call_count += 1
            if call_count == 2:
                raise RuntimeError("mid-batch failure")
            return FetchResult(
                source_id=source.id,
                status=FetchStatus.SUCCESS,
                articles=[SAMPLE_ARTICLE],
            )

        with patch.object(
            fetcher, "fetch_source", new_callable=AsyncMock,
            side_effect=side_effect,
        ):
            results = await fetcher.batch_fetch(sources)

        assert len(results) == 3
        success_results = [r for r in results if r.status == FetchStatus.SUCCESS]
        failed_results = [r for r in results if r.status == FetchStatus.FAILED]
        assert len(success_results) == 2
        assert len(failed_results) == 1
        assert "mid-batch failure" in failed_results[0].errors[0]

    @pytest.mark.asyncio
    async def test_batch_fetch_default_concurrency(self) -> None:
        fetcher = _make_fetcher()
        sources = [_make_source(source_id=i) for i in range(1, 4)]

        with patch.object(
            fetcher, "fetch_source", new_callable=AsyncMock,
            return_value=FetchResult(source_id=1, status=FetchStatus.SUCCESS, articles=[]),
        ) as mock_fetch:
            await fetcher.batch_fetch(sources)

        assert mock_fetch.call_count == 3


# ---------------------------------------------------------------------------
# process_domain
# ---------------------------------------------------------------------------


class TestProcessDomain:
    """Tests for ContentFetcher.process_domain."""

    @pytest.mark.asyncio
    async def test_process_domain_not_found(self) -> None:
        mock_session = AsyncMock(spec=AsyncSession)
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        mock_session.execute = AsyncMock(return_value=mock_result)

        fetcher = _make_fetcher(db_session=mock_session)

        with pytest.raises(ValueError, match="Domain 999 not found"):
            await fetcher.process_domain(domain_id=999)

    @pytest.mark.asyncio
    async def test_process_domain_no_active_sources(self) -> None:
        mock_session = AsyncMock(spec=AsyncSession)

        # First query: get domain
        domain_result = MagicMock()
        domain_result.scalar_one_or_none.return_value = MagicMock(name="Test Domain")

        # Second query: get sources
        sources_result = MagicMock()
        sources_result.scalars.return_value.all.return_value = []

        mock_session.execute = AsyncMock(side_effect=[domain_result, sources_result])

        fetcher = _make_fetcher(db_session=mock_session)

        result = await fetcher.process_domain(domain_id=1)

        assert result["source_count"] == 0
        assert result["article_count"] == 0
        assert "No active sources found for domain" in result["errors"]

    @pytest.mark.asyncio
    async def test_process_domain_with_dedup_and_storage(self) -> None:
        mock_session = AsyncMock(spec=AsyncSession)

        # First query: get domain
        mock_domain = MagicMock()
        mock_domain.name = "Test Domain"
        domain_result = MagicMock()
        domain_result.scalar_one_or_none.return_value = mock_domain

        # Second query: get sources
        source = _make_source()
        sources_result = MagicMock()
        sources_result.scalars.return_value.all.return_value = [source]

        mock_session.execute = AsyncMock(side_effect=[domain_result, sources_result])

        fetcher = _make_fetcher(db_session=mock_session)

        # Mock batch_fetch to return articles
        fetch_result = FetchResult(
            source_id=1,
            status=FetchStatus.SUCCESS,
            articles=[SAMPLE_ARTICLE],
        )

        # Mock deduplicator
        fetcher.deduplicator.deduplicate_articles = AsyncMock(
            return_value=[SAMPLE_ARTICLE]
        )

        # Mock storage
        fetcher.storage.store_article = AsyncMock(return_value=MagicMock())

        with patch.object(
            fetcher, "batch_fetch", new_callable=AsyncMock,
            return_value=[fetch_result],
        ):
            result = await fetcher.process_domain(domain_id=1, process_and_deduplicate=True)

        assert result["domain_id"] == 1
        assert result["domain_name"] == "Test Domain"
        assert result["source_count"] == 1
        assert result["article_count"] == 1
        assert result["stored_count"] == 1

    @pytest.mark.asyncio
    async def test_process_domain_without_dedup(self) -> None:
        mock_session = AsyncMock(spec=AsyncSession)

        mock_domain = MagicMock()
        mock_domain.name = "Test Domain"
        domain_result = MagicMock()
        domain_result.scalar_one_or_none.return_value = mock_domain

        source = _make_source()
        sources_result = MagicMock()
        sources_result.scalars.return_value.all.return_value = [source]

        mock_session.execute = AsyncMock(side_effect=[domain_result, sources_result])

        fetcher = _make_fetcher(db_session=mock_session)

        fetch_result = FetchResult(
            source_id=1,
            status=FetchStatus.SUCCESS,
            articles=[SAMPLE_ARTICLE],
        )

        with patch.object(
            fetcher, "batch_fetch", new_callable=AsyncMock,
            return_value=[fetch_result],
        ):
            result = await fetcher.process_domain(domain_id=1, process_and_deduplicate=False)

        assert result["article_count"] == 1
        assert result["duplicate_count"] == 0
        assert result["stored_count"] == 0

    @pytest.mark.asyncio
    async def test_process_domain_handles_storage_error(self) -> None:
        mock_session = AsyncMock(spec=AsyncSession)

        mock_domain = MagicMock()
        mock_domain.name = "Test Domain"
        domain_result = MagicMock()
        domain_result.scalar_one_or_none.return_value = mock_domain

        source = _make_source()
        sources_result = MagicMock()
        sources_result.scalars.return_value.all.return_value = [source]

        mock_session.execute = AsyncMock(side_effect=[domain_result, sources_result])

        fetcher = _make_fetcher(db_session=mock_session)

        fetch_result = FetchResult(
            source_id=1,
            status=FetchStatus.SUCCESS,
            articles=[SAMPLE_ARTICLE],
        )

        fetcher.deduplicator.deduplicate_articles = AsyncMock(
            return_value=[SAMPLE_ARTICLE]
        )
        fetcher.storage.store_article = AsyncMock(side_effect=Exception("DB error"))

        with patch.object(
            fetcher, "batch_fetch", new_callable=AsyncMock,
            return_value=[fetch_result],
        ):
            result = await fetcher.process_domain(domain_id=1, process_and_deduplicate=True)

        assert result["stored_count"] == 0
        assert len(result["errors"]) > 0

    @pytest.mark.asyncio
    async def test_process_domain_unmarks_dedup_on_storage_exception(self) -> None:
        """A2 回归：入库抛异常时，去重 seen 标记必须被回滚。

        旧实现：URL 在去重阶段就写入 Redis seen 键 (TTL 7 天)，之后
        DB 入库失败该 URL 仍被判重复 7 天 —— 文章永久丢失。入库失败
        必须调用 hash_dedup.unmark_url 做补偿，下次抓取可重试。
        """
        mock_session = AsyncMock(spec=AsyncSession)

        mock_domain = MagicMock()
        mock_domain.name = "Test Domain"
        domain_result = MagicMock()
        domain_result.scalar_one_or_none.return_value = mock_domain

        source = _make_source()
        sources_result = MagicMock()
        sources_result.scalars.return_value.all.return_value = [source]

        mock_session.execute = AsyncMock(side_effect=[domain_result, sources_result])

        fetcher = _make_fetcher(db_session=mock_session)

        fetch_result = FetchResult(
            source_id=1,
            status=FetchStatus.SUCCESS,
            articles=[SAMPLE_ARTICLE],
        )

        fetcher.deduplicator.deduplicate_articles = AsyncMock(
            return_value=[SAMPLE_ARTICLE]
        )
        fetcher.storage.store_article = AsyncMock(side_effect=Exception("DB error"))
        fetcher.deduplicator.hash_dedup.unmark_url = AsyncMock()
        fetcher.deduplicator.hash_dedup.for_domain = MagicMock(
            return_value=fetcher.deduplicator.hash_dedup
        )

        with patch.object(
            fetcher, "batch_fetch", new_callable=AsyncMock,
            return_value=[fetch_result],
        ):
            result = await fetcher.process_domain(domain_id=1, process_and_deduplicate=True)

        fetcher.deduplicator.hash_dedup.unmark_url.assert_awaited_once_with(
            SAMPLE_ARTICLE.url
        )
        assert result["stored_count"] == 0

    @pytest.mark.asyncio
    async def test_process_domain_unmarks_dedup_when_store_returns_none(self) -> None:
        """A2: store_article 把异常吞成 None（返回 None = 失败）也要回滚标记。"""
        mock_session = AsyncMock(spec=AsyncSession)

        mock_domain = MagicMock()
        mock_domain.name = "Test Domain"
        domain_result = MagicMock()
        domain_result.scalar_one_or_none.return_value = mock_domain

        source = _make_source()
        sources_result = MagicMock()
        sources_result.scalars.return_value.all.return_value = [source]

        mock_session.execute = AsyncMock(side_effect=[domain_result, sources_result])

        fetcher = _make_fetcher(db_session=mock_session)

        fetch_result = FetchResult(
            source_id=1,
            status=FetchStatus.SUCCESS,
            articles=[SAMPLE_ARTICLE],
        )

        fetcher.deduplicator.deduplicate_articles = AsyncMock(
            return_value=[SAMPLE_ARTICLE]
        )
        # store_article 内部 except 会吞异常返回 None
        fetcher.storage.store_article = AsyncMock(return_value=None)
        fetcher.deduplicator.hash_dedup.unmark_url = AsyncMock()
        fetcher.deduplicator.hash_dedup.for_domain = MagicMock(
            return_value=fetcher.deduplicator.hash_dedup
        )

        with patch.object(
            fetcher, "batch_fetch", new_callable=AsyncMock,
            return_value=[fetch_result],
        ):
            result = await fetcher.process_domain(domain_id=1, process_and_deduplicate=True)

        fetcher.deduplicator.hash_dedup.unmark_url.assert_awaited_once_with(
            SAMPLE_ARTICLE.url
        )
        assert result["stored_count"] == 0

    @pytest.mark.asyncio
    async def test_process_domain_success_keeps_dedup_mark(self) -> None:
        """入库成功时不应回滚 seen 标记（补偿只针对失败）。"""
        mock_session = AsyncMock(spec=AsyncSession)

        mock_domain = MagicMock()
        mock_domain.name = "Test Domain"
        domain_result = MagicMock()
        domain_result.scalar_one_or_none.return_value = mock_domain

        source = _make_source()
        sources_result = MagicMock()
        sources_result.scalars.return_value.all.return_value = [source]

        mock_session.execute = AsyncMock(side_effect=[domain_result, sources_result])

        fetcher = _make_fetcher(db_session=mock_session)

        fetch_result = FetchResult(
            source_id=1,
            status=FetchStatus.SUCCESS,
            articles=[SAMPLE_ARTICLE],
        )

        fetcher.deduplicator.deduplicate_articles = AsyncMock(
            return_value=[SAMPLE_ARTICLE]
        )
        fetcher.storage.store_article = AsyncMock(return_value=MagicMock())
        fetcher.deduplicator.hash_dedup.unmark_url = AsyncMock()
        fetcher.deduplicator.hash_dedup.for_domain = MagicMock(
            return_value=fetcher.deduplicator.hash_dedup
        )

        with patch.object(
            fetcher, "batch_fetch", new_callable=AsyncMock,
            return_value=[fetch_result],
        ):
            result = await fetcher.process_domain(domain_id=1, process_and_deduplicate=True)

        fetcher.deduplicator.hash_dedup.unmark_url.assert_not_awaited()
        assert result["stored_count"] == 1

    @pytest.mark.asyncio
    async def test_process_domain_limits_errors_in_response(self) -> None:
        mock_session = AsyncMock(spec=AsyncSession)

        mock_domain = MagicMock()
        mock_domain.name = "Test Domain"
        domain_result = MagicMock()
        domain_result.scalar_one_or_none.return_value = mock_domain

        source = _make_source()
        sources_result = MagicMock()
        sources_result.scalars.return_value.all.return_value = [source]

        mock_session.execute = AsyncMock(side_effect=[domain_result, sources_result])

        fetcher = _make_fetcher(db_session=mock_session)

        # Create a fetch result with many errors
        fetch_result = FetchResult(
            source_id=1,
            status=FetchStatus.PARTIAL,
            articles=[],
            errors=[f"Error {i}" for i in range(20)],
        )

        with patch.object(
            fetcher, "batch_fetch", new_callable=AsyncMock,
            return_value=[fetch_result],
        ):
            result = await fetcher.process_domain(domain_id=1, process_and_deduplicate=False)

        assert len(result["errors"]) <= 10

    @pytest.mark.asyncio
    async def test_process_domain_with_dedup_reports_duplicate_count(self) -> None:
        mock_session = AsyncMock(spec=AsyncSession)

        mock_domain = MagicMock()
        mock_domain.name = "Test Domain"
        domain_result = MagicMock()
        domain_result.scalar_one_or_none.return_value = mock_domain

        source = _make_source()
        sources_result = MagicMock()
        sources_result.scalars.return_value.all.return_value = [source]

        mock_session.execute = AsyncMock(side_effect=[domain_result, sources_result])

        fetcher = _make_fetcher(db_session=mock_session)

        article_a = ArticleData(
            title="Article A",
            url="https://example.com/a",
            content="Content A",
            excerpt="Excerpt A",
            author="Author",
            source_id=1,
            domain_id=10,
            metadata={},
        )
        article_b = ArticleData(
            title="Article B",
            url="https://example.com/b",
            content="Content B",
            excerpt="Excerpt B",
            author="Author",
            source_id=1,
            domain_id=10,
            metadata={},
        )

        fetch_result = FetchResult(
            source_id=1,
            status=FetchStatus.SUCCESS,
            articles=[article_a, article_b],
        )

        # Dedup removes one article
        fetcher.deduplicator.deduplicate_articles = AsyncMock(
            return_value=[article_a]
        )
        fetcher.storage.store_article = AsyncMock(return_value=MagicMock())

        with patch.object(
            fetcher, "batch_fetch", new_callable=AsyncMock,
            return_value=[fetch_result],
        ):
            result = await fetcher.process_domain(domain_id=1, process_and_deduplicate=True)

        assert result["article_count"] == 2
        assert result["duplicate_count"] == 1
        assert result["stored_count"] == 1

    @pytest.mark.asyncio
    async def test_process_domain_no_errors_happy_path(self) -> None:
        mock_session = AsyncMock(spec=AsyncSession)

        mock_domain = MagicMock()
        mock_domain.name = "Test Domain"
        domain_result = MagicMock()
        domain_result.scalar_one_or_none.return_value = mock_domain

        source = _make_source()
        sources_result = MagicMock()
        sources_result.scalars.return_value.all.return_value = [source]

        mock_session.execute = AsyncMock(side_effect=[domain_result, sources_result])

        fetcher = _make_fetcher(db_session=mock_session)

        fetch_result = FetchResult(
            source_id=1,
            status=FetchStatus.SUCCESS,
            articles=[SAMPLE_ARTICLE],
            errors=[],
        )

        fetcher.deduplicator.deduplicate_articles = AsyncMock(
            return_value=[SAMPLE_ARTICLE]
        )
        fetcher.storage.store_article = AsyncMock(return_value=MagicMock())

        with patch.object(
            fetcher, "batch_fetch", new_callable=AsyncMock,
            return_value=[fetch_result],
        ):
            result = await fetcher.process_domain(domain_id=1, process_and_deduplicate=True)

        assert result["errors"] == []
        assert result["stored_count"] == 1
        assert result["domain_name"] == "Test Domain"


# ---------------------------------------------------------------------------
# init_workers / shutdown_workers
# ---------------------------------------------------------------------------


class TestWorkerLifecycle:
    """Tests for ContentFetcher worker initialization and shutdown."""

    @pytest.mark.asyncio
    async def test_init_workers(self) -> None:
        from app.services.content_fetcher.workers.web_worker import WebWorker

        fetcher = _make_fetcher()
        mock_web_worker = MagicMock(spec=WebWorker)
        mock_web_worker.init = AsyncMock()
        fetcher._workers = {"web": mock_web_worker, "rss": MagicMock(), "api": MagicMock()}

        await fetcher.init_workers()

        mock_web_worker.init.assert_called_once()

    @pytest.mark.asyncio
    async def test_init_workers_no_web_worker(self) -> None:
        fetcher = _make_fetcher()
        fetcher._workers = {"rss": MagicMock(), "api": MagicMock()}

        # Should not raise
        await fetcher.init_workers()

    @pytest.mark.asyncio
    async def test_shutdown_workers(self) -> None:
        from app.services.content_fetcher.workers.web_worker import WebWorker

        fetcher = _make_fetcher()
        mock_web_worker = MagicMock(spec=WebWorker)
        mock_web_worker.shutdown = AsyncMock()
        fetcher._workers = {"web": mock_web_worker, "rss": MagicMock(), "api": MagicMock()}

        await fetcher.shutdown_workers()

        mock_web_worker.shutdown.assert_called_once()

    @pytest.mark.asyncio
    async def test_shutdown_workers_no_web_worker(self) -> None:
        fetcher = _make_fetcher()
        fetcher._workers = {"rss": MagicMock(), "api": MagicMock()}

        # Should not raise
        await fetcher.shutdown_workers()

    @pytest.mark.asyncio
    async def test_init_workers_skips_non_web_worker_instance(self) -> None:
        """When workers dict has a 'web' key but value is not a WebWorker, init is skipped."""
        fetcher = _make_fetcher()
        mock_non_web = MagicMock()  # not spec=WebWorker, so isinstance check fails
        mock_non_web.init = AsyncMock()
        fetcher._workers = {"web": mock_non_web, "rss": MagicMock(), "api": MagicMock()}

        await fetcher.init_workers()

        mock_non_web.init.assert_not_called()

    @pytest.mark.asyncio
    async def test_shutdown_workers_skips_non_web_worker_instance(self) -> None:
        """When workers dict has a 'web' key but value is not a WebWorker, shutdown is skipped."""
        fetcher = _make_fetcher()
        mock_non_web = MagicMock()  # not spec=WebWorker, so isinstance check fails
        mock_non_web.shutdown = AsyncMock()
        fetcher._workers = {"web": mock_non_web, "rss": MagicMock(), "api": MagicMock()}

        await fetcher.shutdown_workers()

        mock_non_web.shutdown.assert_not_called()

    @pytest.mark.asyncio
    async def test_init_workers_with_no_workers_dict(self) -> None:
        """init_workers triggers lazy worker creation via the workers property."""
        from app.services.content_fetcher.workers.web_worker import WebWorker

        fetcher = _make_fetcher()

        # Patch only RSSWorker (which has a constructor signature mismatch in fetcher.py),
        # while letting WebWorker and APIWorker be created normally.
        with patch("app.services.content_fetcher.fetcher.RSSWorker") as mock_rss:
            mock_rss.return_value = MagicMock()

            # Access the workers property to trigger lazy init with real WebWorker
            _ = fetcher.workers

            # Now init_workers should call init on the real WebWorker
            with patch.object(WebWorker, "init", new_callable=AsyncMock) as mock_init:
                await fetcher.init_workers()
                mock_init.assert_called_once()


# ---------------------------------------------------------------------------
# get_fetch_stats
# ---------------------------------------------------------------------------


class TestGetFetchStats:
    """Tests for ContentFetcher.get_fetch_stats."""

    @pytest.mark.asyncio
    async def test_get_fetch_stats(self) -> None:
        mock_session = AsyncMock(spec=AsyncSession)
        mock_result = MagicMock()
        mock_result.scalar.return_value = 5
        mock_session.execute = AsyncMock(return_value=mock_result)

        fetcher = _make_fetcher(db_session=mock_session)

        result = await fetcher.get_fetch_stats()

        assert result["active_source_count"] == 5
        assert "last_fetch_at" in result

    @pytest.mark.asyncio
    async def test_get_fetch_stats_with_domain_filter(self) -> None:
        mock_session = AsyncMock(spec=AsyncSession)
        mock_result = MagicMock()
        mock_result.scalar.return_value = 3
        mock_session.execute = AsyncMock(return_value=mock_result)

        fetcher = _make_fetcher(db_session=mock_session)

        result = await fetcher.get_fetch_stats(domain_id=10)

        assert result["domain_id"] == 10
        assert result["active_source_count"] == 3


# ---------------------------------------------------------------------------
# _get_embedding_service
# ---------------------------------------------------------------------------


class TestGetEmbeddingService:
    """Tests for ContentFetcher._get_embedding_service."""

    def test_returns_service_when_available(self) -> None:
        mock_service = MagicMock(name="EmbeddingServiceInstance")
        with patch(
            "app.services.embedding.factory.get_embedding_service",
            return_value=mock_service,
        ) as mock_get:
            fetcher = _make_fetcher()
            result = fetcher._get_embedding_service()

            mock_get.assert_called()
            assert result is mock_service

    def test_returns_none_when_import_fails(self) -> None:
        with patch(
            "app.services.embedding.factory.get_embedding_service",
            side_effect=Exception("provider unavailable"),
        ):
            fetcher = _make_fetcher()
            result = fetcher._get_embedding_service()
            assert result is None

    def test_embedding_service_passed_to_deduplicator_on_init(self) -> None:
        mock_service = MagicMock(name="EmbeddingServiceInstance")
        with (
            patch(
                "app.services.embedding.factory.get_embedding_service",
                return_value=mock_service,
            ),
            patch("app.services.content_fetcher.fetcher.CrossSourceDeduplicator") as mock_dedup_cls,
        ):
            mock_dedup_cls.return_value = MagicMock()
            session = AsyncMock(spec=AsyncSession)
            redis = MagicMock()
            ContentFetcher(db_session=session, redis_client=redis)
            assert mock_dedup_cls.call_count >= 1
            _, kwargs = mock_dedup_cls.call_args
            assert kwargs["embedding_service"] is mock_service

            # CrossSourceDeduplicator should have been called with the embedding service
            mock_dedup_cls.assert_called_once_with(
                redis_client=redis,
                embedding_service=mock_service,
            )


class TestFetchResultProperties:
    """Cover FetchResult property accessors and ArticleData.to_dict."""

    def test_article_data_to_dict(self) -> None:
        """ArticleData.to_dict serializes all fields (line 55)."""
        article = ArticleData(
            title="T",
            url="https://example.com/a",
            content="c",
            excerpt="e",
            author="au",
            published_at=datetime(2024, 1, 1, tzinfo=UTC),
            source_id=1,
            domain_id=2,
        )
        d = article.to_dict()
        assert d["title"] == "T"
        assert d["url"] == "https://example.com/a"
        assert d["content"] == "c"

    def test_fetch_result_article_count(self) -> None:
        """FetchResult.article_count returns len(articles) (line 92)."""
        result = FetchResult(
            source_id=1,
            status=FetchStatus.SUCCESS,
            articles=[ArticleData(title="a", url="u", content="c", source_id=1, domain_id=1)],
        )
        assert result.article_count == 1

    def test_fetch_result_success_property(self) -> None:
        """FetchResult.success is True when status == SUCCESS (line 97)."""
        result = FetchResult(source_id=1, status=FetchStatus.SUCCESS, articles=[])
        assert result.success is True

    def test_fetch_result_partial_success_property(self) -> None:
        """FetchResult.partial_success is True when status == PARTIAL (line 102)."""
        result = FetchResult(source_id=1, status=FetchStatus.PARTIAL, articles=[])
        assert result.partial_success is True
        assert result.success is False
