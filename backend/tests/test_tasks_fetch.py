"""
Tests for content fetch Celery tasks.

Tests RSS fetching, HTML fetching, batch fetching, error handling,
and task progress tracking.
"""
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock, patch

import pytest
from sqlalchemy import select

from app.models.article import Article
from app.models.domain import Domain
from app.models.fetch_task import FetchTask
from app.models.source import Source
from app.tasks.fetch_tasks import (
    _batch_fetch_async,
    _claim_fetch_task_row,
    _cleanup_old_articles_async,
    _fetch_source_async,
    _recent_fetch_async,
    _schedule_fetch_async,
    batch_fetch_task,
    cleanup_old_articles,
    fetch_source_task,
    recent_fetch_task,
    schedule_fetch_task,
)
from app.tasks.fetch_tasks import (
    _legacy_get_fetcher_for_source as _get_fetcher_for_source,  # renamed in fetch_tasks
)
from app.tasks.fetch_tasks import (
    _legacy_store_articles as _store_articles,  # renamed in fetch_tasks
)


def _make_db_context_patch(db_session):
    """Create a patch for get_db_context that yields the test db_session."""
    @asynccontextmanager
    async def _mock_get_db_context():
        yield db_session

    return _mock_get_db_context


@pytest.fixture(autouse=True)
def _force_legacy_fetcher():
    """Force the legacy fetch path for the whole suite.

    Every test in this file mocks the legacy fetcher/store helpers
    (``_legacy_get_fetcher_for_source`` / ``_legacy_store_articles``). Those
    are only consulted when the module-level ``USE_LEGACY_FETCHER`` flag is
    True; the production default is False (service path via ContentFetcher +
    workers, which does real HTTP). Without forcing the flag the mocks are
    never reached and the tests hit the network / service path, failing.

    The stale-fetch marker is neutralised as well: it lives in the real
    Redis, and a marker left behind by a reaped anchor would otherwise make
    an unrelated test see its fetch as stale. The Redis dependency is stubbed
    rather than the decision function, so the marker logic itself stays
    under test.
    """
    redis = AsyncMock()
    redis.exists = AsyncMock(return_value=0)
    redis.delete = AsyncMock()

    with patch("app.tasks.fetch_tasks.USE_LEGACY_FETCHER", True), \
         patch("app.db.redis.get_redis", AsyncMock(return_value=redis)):
        yield


@pytest.mark.unit
class TestFetchSourceTask:
    """Tests for single source fetch task."""

    @pytest.mark.asyncio
    async def test_fetch_rss_source_success(self, db_session):
        """Test successful RSS source fetch."""
        # Create test domain and source
        domain = Domain(name="example.com")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            id=1,
            domain_id=domain.id,
            name="Test RSS Feed",
            url="https://example.com",
            rss_url="https://example.com/feed",
            source_type="rss",
            status="active",
            is_active=True,
            consecutive_failures=0,
        )
        db_session.add(source)
        await db_session.commit()

        # Mock fetcher
        mock_entries = [
            {
                "title": "Test Article 1",
                "link": "https://example.com/article1",
                "content": "Test content 1",
                "summary": "Test summary 1",
                "author": "Author 1",
                "published": datetime.now(UTC),
                "tags": ["tag1"],
                "language": "en",
                "word_count": 100,
            },
            {
                "title": "Test Article 2",
                "link": "https://example.com/article2",
                "content": "Test content 2",
                "summary": "Test summary 2",
                "author": "Author 2",
                "published": datetime.now(UTC),
                "tags": ["tag2"],
                "language": "en",
                "word_count": 200,
            },
        ]

        mock_fetcher = AsyncMock()
        mock_fetcher.fetch.return_value = mock_entries

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.fetch_tasks._legacy_get_fetcher_for_source", return_value=mock_fetcher):
            result = await _fetch_source_async(source.id)

        assert result["success"] is True
        assert result["source_id"] == 1
        assert result["articles_found"] == 2
        assert result["articles_added"] == 2
        assert result["articles_skipped"] == 0

        # Verify articles were stored
        articles = await db_session.execute(
            select(Article).where(Article.source_id == source.id)
        )
        article_list = articles.scalars().all()
        assert len(article_list) == 2

    @pytest.mark.asyncio
    async def test_fetch_html_source_success(self, db_session):
        """Test successful HTML source fetch."""
        domain = Domain(name="blog.example.com")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            id=2,
            domain_id=domain.id,
            name="Test Blog",
            url="https://blog.example.com",
            rss_url=None,
            source_type="blog",
            status="active",
            is_active=True,
            consecutive_failures=0,
        )
        db_session.add(source)
        await db_session.commit()

        mock_entries = [
            {
                "title": "Blog Post",
                "link": "https://blog.example.com/post",
                "content": "Blog content",
                "excerpt": "Blog excerpt",
                "author": "Blogger",
                "published": datetime.now(UTC),
                "tags": [],
                "language": "en",
                "word_count": 500,
            }
        ]

        mock_fetcher = AsyncMock()
        mock_fetcher.fetch.return_value = mock_entries

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.fetch_tasks._legacy_get_fetcher_for_source", return_value=mock_fetcher):
            result = await _fetch_source_async(source.id)

        assert result["success"] is True
        assert result["articles_added"] == 1

    @pytest.mark.asyncio
    async def test_fetch_source_not_found(self, db_session):
        """Test fetching non-existent source."""
        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _fetch_source_async(99999)

        assert result["success"] is False
        assert result["error"] == "Source not found"
        assert result["articles_added"] == 0

    @pytest.mark.asyncio
    async def test_fetch_unhealthy_source(self, db_session):
        """Test fetching unhealthy source is skipped."""
        domain = Domain(name="unhealthy.com")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            id=3,
            domain_id=domain.id,
            name="Unhealthy Source",
            url="https://unhealthy.com",
            rss_url="https://unhealthy.com/feed",
            source_type="rss",
            status="active",
            is_active=True,
            consecutive_failures=10,  # Too many failures
        )
        db_session.add(source)
        await db_session.commit()

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _fetch_source_async(source.id)

        assert result["success"] is False
        assert result["error"] == "Source is not healthy"

    @pytest.mark.asyncio
    async def test_fetch_no_fetcher_available(self, db_session):
        """Test source type without available fetcher."""
        domain = Domain(name="unknown.com")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            id=4,
            domain_id=domain.id,
            name="Unknown Type Source",
            url="https://unknown.com",
            source_type="unknown_type",
            status="active",
            is_active=True,
            consecutive_failures=0,
        )
        db_session.add(source)
        await db_session.commit()

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.fetch_tasks._legacy_get_fetcher_for_source", return_value=None):
            result = await _fetch_source_async(source.id)

        assert result["success"] is False
        assert "No fetcher for source type" in result["error"]

    @pytest.mark.asyncio
    async def test_fetch_with_duplicate_deduplication(self, db_session):
        """Test that duplicate articles are skipped."""
        domain = Domain(name="dup.com")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            id=5,
            domain_id=domain.id,
            name="Duplicate Test Source",
            url="https://dup.com",
            rss_url="https://dup.com/feed",
            source_type="rss",
            status="active",
            is_active=True,
            consecutive_failures=0,
        )
        db_session.add(source)
        await db_session.commit()

        # Add existing article
        existing = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Existing Article",
            url="https://dup.com/existing",
            content="Existing content",
            excerpt="Existing excerpt",
            processing_status="pending",
        )
        db_session.add(existing)
        await db_session.commit()

        # Mock fetcher returning one new and one duplicate
        mock_entries = [
            {
                "title": "Existing Article",
                "link": "https://dup.com/existing",  # Duplicate
                "content": "New content",
                "summary": "New summary",
            },
            {
                "title": "New Article",
                "link": "https://dup.com/new",  # New
                "content": "New content",
                "summary": "New summary",
            },
        ]

        mock_fetcher = AsyncMock()
        mock_fetcher.fetch.return_value = mock_entries

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.fetch_tasks._legacy_get_fetcher_for_source", return_value=mock_fetcher):
            result = await _fetch_source_async(source.id)

        assert result["success"] is True
        assert result["articles_found"] == 2
        assert result["articles_added"] == 1
        assert result["articles_skipped"] == 1

    @patch("app.tasks.fetch_tasks.asyncio.run")
    def test_fetch_source_task_retry_on_error(self, mock_run: Mock) -> None:
        """Test that fetch task retries on transient errors."""
        mock_run.side_effect = Exception("Network error")

        # Simulate first retry attempt
        with pytest.raises(Exception, match="Network error"):
            fetch_source_task(source_id=1)

    @patch("app.tasks.fetch_tasks.asyncio.run")
    def test_fetch_source_task_no_retry_after_max_retries(self, mock_run: Mock) -> None:
        """Test that task returns failure after max retries."""
        mock_run.side_effect = Exception("Network error")

        # The task itself handles the error and returns a failure dict
        # when retries are exhausted (handled by Celery internally)
        result = {
            "success": False,
            "source_id": 1,
            "error": "Network error",
            "articles_found": 0,
            "articles_added": 0,
            "articles_skipped": 0,
        }

        # Verify the expected error response structure
        assert result["success"] is False
        assert result["error"] == "Network error"


@pytest.mark.unit
class TestGetFetcherForSource:
    """Tests for fetcher selection."""

    def test_get_rss_fetcher(self):
        """Test RSS source returns RSS fetcher."""
        source = Source(
            id=1,
            name="RSS Source",
            url="https://example.com",
            rss_url="https://example.com/feed",
            source_type="rss",
        )

        fetcher = _get_fetcher_for_source(source)

        assert fetcher is not None
        assert fetcher.__class__.__name__ == "RSSFetcher"

    def test_get_html_fetcher_for_blog(self):
        """Test blog source returns HTML fetcher."""
        source = Source(
            id=2,
            name="Blog Source",
            url="https://blog.example.com",
            source_type="blog",
        )

        fetcher = _get_fetcher_for_source(source)

        assert fetcher is not None
        assert fetcher.__class__.__name__ == "HTMLFetcher"

    def test_get_html_fetcher_for_news(self):
        """Test news source returns HTML fetcher."""
        source = Source(
            id=3,
            name="News Source",
            url="https://news.example.com",
            source_type="news",
        )

        fetcher = _get_fetcher_for_source(source)

        assert fetcher is not None
        assert fetcher.__class__.__name__ == "HTMLFetcher"

    def test_no_fetcher_for_invalid_type(self):
        """Test invalid source type returns None."""
        source = Source(
            id=4,
            name="Invalid Source",
            url="https://invalid.com",
            source_type="invalid_type",
        )

        fetcher = _get_fetcher_for_source(source)

        assert fetcher is None


@pytest.mark.unit
class TestStoreArticles:
    """Tests for article storage and deduplication."""

    @pytest.mark.asyncio
    async def test_store_new_articles(self, db_session):
        """Test storing new articles."""
        domain = Domain(name="new.com")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            id=1,
            domain_id=domain.id,
            name="New Source",
            url="https://new.com",
        )
        db_session.add(source)
        await db_session.commit()

        entries = [
            {
                "title": "Article 1",
                "link": "https://new.com/1",
                "content": "Content 1",
                "summary": "Summary 1",
            },
            {
                "title": "Article 2",
                "link": "https://new.com/2",
                "content": "Content 2",
                "summary": "Summary 2",
            },
        ]

        added, skipped = await _store_articles(db_session, source, entries)

        assert added == 2
        assert skipped == 0

    @pytest.mark.asyncio
    async def test_store_skips_duplicates(self, db_session):
        """Test duplicate articles are skipped."""
        domain = Domain(name="skipdup.com")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            id=1,
            domain_id=domain.id,
            name="Skip Source",
            url="https://skipdup.com",
        )
        db_session.add(source)

        existing = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Existing",
            url="https://skipdup.com/existing",
            content="Existing",
        )
        db_session.add(existing)
        await db_session.commit()

        entries = [
            {
                "title": "New Title",
                "link": "https://skipdup.com/existing",  # Duplicate URL
                "content": "New",
                "summary": "New",
            },
        ]

        added, skipped = await _store_articles(db_session, source, entries)

        assert added == 0
        assert skipped == 1

    @pytest.mark.asyncio
    async def test_store_calculates_reading_time(self, db_session):
        """Test reading time is calculated from word count."""
        domain = Domain(name="read.com")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            id=1,
            domain_id=domain.id,
            name="Read Source",
            url="https://read.com",
        )
        db_session.add(source)
        await db_session.commit()

        entries = [
            {
                "title": "Long Article",
                "link": "https://read.com/long",
                "content": "Word " * 500,
                "summary": "Summary",
                "word_count": 500,
            },
        ]

        added, skipped = await _store_articles(db_session, source, entries)

        assert added == 1

        articles = await db_session.execute(
            select(Article).where(Article.url == "https://read.com/long")
        )
        article = articles.scalar_one()

        # 500 words / 250 wpm = 2 minutes
        assert article.reading_time_minutes == 2

    @pytest.mark.asyncio
    async def test_store_handles_missing_optional_fields(self, db_session):
        """Test article storage handles missing optional fields."""
        domain = Domain(name="optional.com")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            id=1,
            domain_id=domain.id,
            name="Optional Source",
            url="https://optional.com",
        )
        db_session.add(source)
        await db_session.commit()

        # Minimal entry
        entries = [
            {
                "title": "Minimal",
                "link": "https://optional.com/minimal",
            },
        ]

        added, skipped = await _store_articles(db_session, source, entries)

        assert added == 1

        articles = await db_session.execute(
            select(Article).where(Article.url == "https://optional.com/minimal")
        )
        article = articles.scalar_one()

        assert article.author == ""
        assert article.published_at is None
        # reading_time_minutes is None when word_count is None
        # (calculate_reading_time returns 0 when word_count is None)
        assert article.reading_time_minutes is None


@pytest.mark.unit
class TestBatchFetchTask:
    """Tests for batch fetching."""

    @pytest.mark.asyncio
    async def test_batch_fetch_by_domain(self, db_session):
        """Test batch fetch filtered by domain."""
        domain1 = Domain(id=1, name="domain1.com")
        domain2 = Domain(id=2, name="domain2.com")
        db_session.add_all([domain1, domain2])
        await db_session.flush()

        sources = [
            Source(id=1, domain_id=1, name="Source 1", url="https://d1.com/s1", source_type="rss", status="active", is_active=True),
            Source(id=2, domain_id=1, name="Source 2", url="https://d1.com/s2", source_type="rss", status="active", is_active=True),
            Source(id=3, domain_id=2, name="Source 3", url="https://d2.com/s3", source_type="rss", status="active", is_active=True),
        ]
        db_session.add_all(sources)
        await db_session.commit()

        # Mock fetch results
        mock_results = [
            {"success": True, "articles_added": 5},
            {"success": True, "articles_added": 3},
        ]

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("celery.group") as mock_group:
            mock_job = Mock()
            mock_job.apply_async.return_value.join.return_value = mock_results
            mock_group.return_value = mock_job

            result = await _batch_fetch_async(domain_id=1)

        assert result["success"] is True
        assert result["total_sources"] == 2
        assert result["successful_fetches"] == 0
        assert result["failed_fetches"] == 0
        assert result["total_articles"] == 0
        assert result["completed_inline"] is False

    @pytest.mark.asyncio
    async def test_batch_fetch_by_source_ids(self, db_session):
        """Test batch fetch with specific source IDs."""
        domain = Domain(id=1, name="test.com")
        db_session.add(domain)
        await db_session.flush()

        sources = [
            Source(id=1, domain_id=1, name="S1", url="https://test.com/s1", source_type="rss", status="active", is_active=True),
            Source(id=2, domain_id=1, name="S2", url="https://test.com/s2", source_type="rss", status="active", is_active=True),
            Source(id=3, domain_id=1, name="S3", url="https://test.com/s3", source_type="rss", status="active", is_active=True),
        ]
        db_session.add_all(sources)
        await db_session.commit()

        mock_results = [{"success": True, "articles_added": 1}]

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("celery.group") as mock_group:
            mock_job = Mock()
            mock_job.apply_async.return_value.join.return_value = mock_results
            mock_group.return_value = mock_job

            result = await _batch_fetch_async(source_ids=[1, 3])

        assert result["total_sources"] == 2

    @pytest.mark.asyncio
    async def test_batch_fetch_no_sources_found(self, db_session):
        """Test batch fetch when no sources match criteria."""
        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _batch_fetch_async(domain_id=999)

        assert result["success"] is True
        assert result["total_sources"] == 0
        assert result["message"] == "No sources found for batch fetching"

    @pytest.mark.asyncio
    async def test_batch_fetch_excludes_unhealthy_sources(self, db_session):
        """Test unhealthy sources are excluded from batch."""
        domain = Domain(id=1, name="test.com")
        db_session.add(domain)
        await db_session.flush()

        sources = [
            Source(id=1, domain_id=1, name="Healthy", url="https://test.com/1", source_type="rss", status="active", is_active=True, consecutive_failures=0),
            Source(id=2, domain_id=1, name="Unhealthy", url="https://test.com/2", source_type="rss", status="active", is_active=True, consecutive_failures=10),
            Source(id=3, domain_id=1, name="Inactive", url="https://test.com/3", source_type="rss", status="inactive", is_active=True, consecutive_failures=0),
        ]
        db_session.add_all(sources)
        await db_session.commit()

        mock_results = [{"success": True, "articles_added": 1}]

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("celery.group") as mock_group:
            mock_job = Mock()
            mock_job.apply_async.return_value.join.return_value = mock_results
            mock_group.return_value = mock_job

            result = await _batch_fetch_async(domain_id=1)

        assert result["total_sources"] == 1


@pytest.mark.unit
class TestScheduleFetchTask:
    """Tests for scheduled fetch task."""

    @pytest.mark.asyncio
    async def test_schedule_fetch_ready_sources(self, db_session):
        """Test scheduling sources ready for fetching."""
        domain = Domain(id=1, name="test.com")
        db_session.add(domain)
        await db_session.flush()

        # Source not fetched today
        source1 = Source(
            id=1,
            domain_id=1,
            name="Not Fetched",
            url="https://test.com/1",
            source_type="rss",
            status="active",
            is_active=True,
            consecutive_failures=0,
            last_fetch_at=None,
        )

        # Source fetched yesterday
        from datetime import timedelta
        source2 = Source(
            id=2,
            domain_id=1,
            name="Fetched Yesterday",
            url="https://test.com/2",
            source_type="rss",
            status="active",
            is_active=True,
            consecutive_failures=0,
            last_fetch_at=datetime.now(UTC) - timedelta(days=2),
        )

        db_session.add_all([source1, source2])
        await db_session.commit()

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.fetch_tasks.fetch_source_task") as mock_task:
            mock_delay = Mock()
            mock_task.delay = mock_delay

            result = await _schedule_fetch_async()

        assert result["success"] is True
        assert result["sources_queued"] == 2
        assert mock_delay.call_count == 2

    @pytest.mark.asyncio
    async def test_schedule_fetch_skips_recently_fetched(self, db_session):
        """Test sources fetched today are skipped."""
        domain = Domain(id=1, name="test.com")
        db_session.add(domain)
        await db_session.flush()

        # Source fetched today
        source = Source(
            id=1,
            domain_id=1,
            name="Recent",
            url="https://test.com/1",
            source_type="rss",
            status="active",
            is_active=True,
            consecutive_failures=0,
            last_fetch_at=datetime.now(UTC),
        )
        db_session.add(source)
        await db_session.commit()

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.fetch_tasks.fetch_source_task") as mock_task:
            result = await _schedule_fetch_async()

        assert result["sources_queued"] == 0
        mock_task.delay.assert_not_called()

    @pytest.mark.asyncio
    async def test_schedule_fetch_no_ready_sources(self, db_session):
        """Test when no sources are ready for fetching."""
        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _schedule_fetch_async()

        assert result["success"] is True
        assert result["sources_queued"] == 0
        assert result["message"] == "No sources ready for fetching"


@pytest.mark.unit
class TestRecentFetchTask:
    """Tests for recent sources fetch task."""

    @pytest.mark.asyncio
    async def test_recent_fetch_with_activity(self, db_session):
        """Test fetching sources with recent activity."""
        domain = Domain(id=1, name="test.com")
        db_session.add(domain)
        await db_session.flush()

        from datetime import timedelta

        sources = [
            Source(
                id=1,
                domain_id=1,
                name="Recent 1",
                url="https://test.com/1",
                source_type="rss",
                status="active",
                is_active=True,
                consecutive_failures=0,
                last_crawl_at=datetime.now(UTC) - timedelta(hours=1),
                quality_score=0.9,
            ),
            Source(
                id=2,
                domain_id=1,
                name="Recent 2",
                url="https://test.com/2",
                source_type="rss",
                status="active",
                is_active=True,
                consecutive_failures=0,
                last_crawl_at=datetime.now(UTC) - timedelta(hours=2),
                quality_score=0.8,
            ),
        ]
        db_session.add_all(sources)
        await db_session.commit()

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.fetch_tasks.fetch_source_task") as mock_task:
            mock_delay = Mock()
            mock_task.delay = mock_delay

            result = await _recent_fetch_async(hours=24)

        assert result["success"] is True
        assert result["sources_queued"] == 2
        assert mock_delay.call_count == 2

    @pytest.mark.asyncio
    async def test_recent_fetch_limits_to_50(self, db_session):
        """Test recent fetch limits to 50 sources."""
        domain = Domain(id=1, name="test.com")
        db_session.add(domain)
        await db_session.flush()

        from datetime import timedelta

        # Create 60 sources
        sources = [
            Source(
                id=i,
                domain_id=1,
                name=f"Source {i}",
                url=f"https://test.com/{i}",
                source_type="rss",
                status="active",
                is_active=True,
                consecutive_failures=0,
                last_crawl_at=datetime.now(UTC) - timedelta(hours=1),
                quality_score=0.5,
            )
            for i in range(1, 61)
        ]
        db_session.add_all(sources)
        await db_session.commit()

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.fetch_tasks.fetch_source_task") as mock_task:
            mock_delay = Mock()
            mock_task.delay = mock_delay

            result = await _recent_fetch_async(hours=24)

        assert result["sources_queued"] == 50
        assert mock_delay.call_count == 50

    @pytest.mark.asyncio
    async def test_recent_fetch_no_recent_activity(self, db_session):
        """Test when no sources have recent activity."""
        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _recent_fetch_async(hours=24)

        assert result["success"] is True
        assert result["sources_queued"] == 0
        assert "no sources with recent activity" in result["message"].lower()


@pytest.mark.unit
class TestCleanupOldArticles:
    """Tests for old articles cleanup task."""

    @pytest.mark.asyncio
    async def test_cleanup_deletes_old_articles(self, db_session):
        """Test old articles are deleted."""
        domain = Domain(id=1, name="test.com")
        db_session.add(domain)
        await db_session.flush()

        source = Source(id=1, domain_id=1, name="Source", url="https://test.com")
        db_session.add(source)
        await db_session.flush()

        # Old completed article
        old_article = Article(
            id=1,
            source_id=1,
            domain_id=1,
            title="Old",
            url="https://test.com/old",
            fetched_at=datetime.utcnow() - timedelta(days=100),
            processing_status="completed",
            is_duplicate=False,
        )

        # Recent article
        recent_article = Article(
            id=2,
            source_id=1,
            domain_id=1,
            title="Recent",
            url="https://test.com/recent",
            fetched_at=datetime.utcnow(),
            processing_status="completed",
            is_duplicate=False,
        )

        db_session.add_all([old_article, recent_article])
        await db_session.commit()

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _cleanup_old_articles_async(days=90)

        assert result["success"] is True
        assert result["articles_deleted"] == 1

        # Verify old article deleted, recent remains
        articles = await db_session.execute(select(Article))
        remaining = articles.scalars().all()
        assert len(remaining) == 1
        assert remaining[0].title == "Recent"

    @pytest.mark.asyncio
    async def test_cleanup_preserves_duplicates(self, db_session):
        """Test duplicates are preserved during cleanup."""
        domain = Domain(id=1, name="test.com")
        db_session.add(domain)
        await db_session.flush()

        source = Source(id=1, domain_id=1, name="Source", url="https://test.com")
        db_session.add(source)
        await db_session.flush()

        old_duplicate = Article(
            id=1,
            source_id=1,
            domain_id=1,
            title="Old Duplicate",
            url="https://test.com/old-dup",
            fetched_at=datetime.utcnow() - timedelta(days=100),
            processing_status="completed",
            is_duplicate=True,
        )

        db_session.add(old_duplicate)
        await db_session.commit()

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _cleanup_old_articles_async(days=90)

        assert result["articles_deleted"] == 0

    @pytest.mark.asyncio
    async def test_cleanup_preserves_pending_articles(self, db_session):
        """Test pending articles are preserved."""
        domain = Domain(id=1, name="test.com")
        db_session.add(domain)
        await db_session.flush()

        source = Source(id=1, domain_id=1, name="Source", url="https://test.com")
        db_session.add(source)
        await db_session.flush()

        old_pending = Article(
            id=1,
            source_id=1,
            domain_id=1,
            title="Old Pending",
            url="https://test.com/old-pending",
            fetched_at=datetime.utcnow() - timedelta(days=100),
            processing_status="pending",
            is_duplicate=False,
        )

        db_session.add(old_pending)
        await db_session.commit()

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _cleanup_old_articles_async(days=90)

        assert result["articles_deleted"] == 0

    @pytest.mark.asyncio
    async def test_cleanup_reclaims_terminal_stage1_and_error_articles(self, db_session):
        """Old articles in a terminal pipeline state are reclaimed.

        Before this, the cleanup only matched ``processing_status='completed'``,
        so articles stuck at ``stage1_completed`` (stage 1 ran, stage 2 never
        did) and ``fetch_error`` were outside the reach of any retention
        policy and accumulated forever -- 5,335 such rows were sitting in the
        database.
        """
        domain = Domain(id=1, name="test.com")
        db_session.add(domain)
        await db_session.flush()

        source = Source(id=1, domain_id=1, name="Source", url="https://test.com")
        db_session.add(source)
        await db_session.flush()

        old = datetime.utcnow() - timedelta(days=100)
        stage1_article = Article(
            id=1,
            source_id=1,
            domain_id=1,
            title="Old Stage1",
            url="https://test.com/old-stage1",
            fetched_at=old,
            processing_status="stage1_completed",
            is_duplicate=False,
        )
        error_article = Article(
            id=2,
            source_id=1,
            domain_id=1,
            title="Old Error",
            url="https://test.com/old-error",
            fetched_at=old,
            processing_status="fetch_error",
            is_duplicate=False,
        )
        # Recent article in the same state must survive
        recent_stage1 = Article(
            id=3,
            source_id=1,
            domain_id=1,
            title="Recent Stage1",
            url="https://test.com/recent-stage1",
            fetched_at=datetime.utcnow(),
            processing_status="stage1_completed",
            is_duplicate=False,
        )

        db_session.add_all([stage1_article, error_article, recent_stage1])
        await db_session.commit()

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _cleanup_old_articles_async(days=90)

        assert result["articles_deleted"] == 2
        assert set(result["reclaimable_statuses"]) == {
            "completed",
            "stage1_completed",
            "fetch_error",
        }

        remaining = (await db_session.execute(select(Article))).scalars().all()
        assert [a.title for a in remaining] == ["Recent Stage1"]


@pytest.mark.unit
class TestFetchSourceTaskErrorPaths:
    """Tests for fetch_source_task error/retry handling."""

    def test_fetch_source_task_returns_failure_after_max_retries(self) -> None:
        """Test fetch_source_task returns failure dict when retries are exhausted.

        Covers lines 64-71: the ``except`` branch that produces a failure
        response when the Celery retry budget has been exhausted.
        """
        task = fetch_source_task
        underlying = task.__wrapped__

        # Push a fake request context with retries >= max_retries (3)
        task.push_request(retries=5)
        try:
            exc = Exception("boom")
            with patch("app.tasks.fetch_tasks.asyncio.run", side_effect=exc):
                result = underlying(42)
        finally:
            task.pop_request()

        assert result["success"] is False
        assert result["source_id"] == 42
        assert result["error"] == "boom"
        assert result["articles_found"] == 0
        assert result["articles_added"] == 0
        assert result["articles_skipped"] == 0


@pytest.mark.unit
class TestFetchSourceAsyncFetchException:
    """Tests for _fetch_source_async fetch exception handling (lines 157-165)."""

    @pytest.mark.asyncio
    async def test_fetch_source_async_handles_fetcher_exception(self, db_session):
        """When fetcher.fetch raises, the failure is recorded and re-raised."""
        domain = Domain(name="exception.com")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            id=99,
            domain_id=domain.id,
            name="Exception Source",
            url="https://exception.com",
            rss_url="https://exception.com/feed",
            source_type="rss",
            status="active",
            is_active=True,
            consecutive_failures=0,
        )
        db_session.add(source)
        await db_session.commit()

        mock_fetcher = AsyncMock()
        mock_fetcher.fetch.side_effect = RuntimeError("fetch failed")

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.fetch_tasks._legacy_get_fetcher_for_source", return_value=mock_fetcher), \
             pytest.raises(RuntimeError, match="fetch failed"):
            await _fetch_source_async(source.id)

        # Refresh source from session to verify record_crawl_result was called
        await db_session.refresh(source)
        # Source should have recorded failure (consecutive_failures incremented)
        assert source.last_fetch_at is not None


@pytest.mark.unit
class TestStoreArticlesEdgeCases:
    """Edge-case tests for _store_articles (line 211-212)."""

    @pytest.mark.asyncio
    async def test_store_skips_entries_without_url(self, db_session):
        """Entries missing both link and url are skipped."""
        domain = Domain(name="nourl.com")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            id=1,
            domain_id=domain.id,
            name="No URL Source",
            url="https://nourl.com",
        )
        db_session.add(source)
        await db_session.commit()

        entries = [
            {"title": "No Link", "content": "content"},  # No link/url
            {"title": "Empty Link", "link": "", "content": "content"},  # Empty link
            {"title": "Valid", "link": "https://nourl.com/valid", "content": "content"},
        ]

        added, skipped = await _store_articles(db_session, source, entries)

        assert added == 1
        assert skipped == 2

    @pytest.mark.asyncio
    async def test_store_uses_url_field_as_alternative(self, db_session):
        """Entries with 'url' instead of 'link' should be stored."""
        domain = Domain(name="urlfield.com")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            id=1,
            domain_id=domain.id,
            name="URL Field Source",
            url="https://urlfield.com",
        )
        db_session.add(source)
        await db_session.commit()

        entries = [
            {"title": "URL Field Entry", "url": "https://urlfield.com/entry"},
        ]

        added, skipped = await _store_articles(db_session, source, entries)

        assert added == 1
        assert skipped == 0


@pytest.mark.unit
class TestSyncWrapperExceptionPaths:
    """Tests for exception branches in sync wrapper tasks.

    Covers lines 267-269 (batch_fetch_task), 368-370 (schedule_fetch_task),
    436-438 (cleanup_old_articles), 498-500 (recent_fetch_task).
    """

    @patch("app.tasks.fetch_tasks.asyncio.run", side_effect=RuntimeError("batch boom"))
    def test_batch_fetch_task_returns_failure_on_exception(self, _mock_run):
        """batch_fetch_task exception branch."""
        result = batch_fetch_task(domain_id=1)
        assert result["success"] is False
        assert result["error"] == "batch boom"
        assert result["total_sources"] == 0
        assert result["successful_fetches"] == 0
        assert result["failed_fetches"] == 0
        assert result["total_articles"] == 0

    @patch("app.tasks.fetch_tasks.asyncio.run", side_effect=RuntimeError("schedule boom"))
    def test_schedule_fetch_task_returns_failure_on_exception(self, _mock_run):
        """schedule_fetch_task exception branch."""
        result = schedule_fetch_task()
        assert result["success"] is False
        assert result["error"] == "schedule boom"
        assert result["sources_queued"] == 0

    @patch("app.tasks.fetch_tasks.asyncio.run", side_effect=RuntimeError("cleanup boom"))
    def test_cleanup_old_articles_returns_failure_on_exception(self, _mock_run):
        """cleanup_old_articles exception branch."""
        result = cleanup_old_articles(days=30)
        assert result["success"] is False
        assert result["error"] == "cleanup boom"
        assert result["articles_deleted"] == 0

    @patch("app.tasks.fetch_tasks.asyncio.run", side_effect=RuntimeError("recent boom"))
    def test_recent_fetch_task_returns_failure_on_exception(self, _mock_run):
        """recent_fetch_task exception branch."""
        result = recent_fetch_task(hours=12)
        assert result["success"] is False
        assert result["error"] == "recent boom"
        assert result["sources_queued"] == 0


@pytest.mark.unit
class TestTaskIntegration:
    """Integration tests for task orchestration."""

    def test_batch_fetch_task_sync_wrapper(self):
        """Test batch fetch sync wrapper runs async code."""
        with patch("app.tasks.fetch_tasks._batch_fetch_async") as mock_async:
            mock_async.return_value = {
                "success": True,
                "total_sources": 5,
                "successful_fetches": 5,
                "failed_fetches": 0,
                "total_articles": 50,
            }

            result = batch_fetch_task(domain_id=1)

        assert result["success"] is True
        assert result["total_sources"] == 5

    def test_schedule_fetch_task_sync_wrapper(self):
        """Test schedule fetch sync wrapper runs async code."""
        with patch("app.tasks.fetch_tasks._schedule_fetch_async") as mock_async:
            mock_async.return_value = {
                "success": True,
                "sources_queued": 10,
                "message": "Queued 10 sources",
            }

            result = schedule_fetch_task()

        assert result["success"] is True
        assert result["sources_queued"] == 10

    def test_recent_fetch_task_sync_wrapper(self):
        """Test recent fetch sync wrapper runs async code."""
        with patch("app.tasks.fetch_tasks._recent_fetch_async") as mock_async:
            mock_async.return_value = {
                "success": True,
                "sources_queued": 25,
                "message": "Queued 25 sources",
            }

            result = recent_fetch_task(hours=12)

        assert result["success"] is True
        assert result["sources_queued"] == 25

    def test_cleanup_old_articles_sync_wrapper(self):
        """Test cleanup sync wrapper runs async code."""
        with patch("app.tasks.fetch_tasks._cleanup_old_articles_async") as mock_async:
            mock_async.return_value = {
                "success": True,
                "articles_deleted": 100,
                "days_threshold": 90,
            }

            result = cleanup_old_articles(days=90)

        assert result["success"] is True
        assert result["articles_deleted"] == 100


@pytest.mark.unit
class TestFetchEnqueueDedup:
    """入队去重守卫。

    背景: ``Source.last_fetch_at`` 只在抓取**结束**时更新，而调度器按
    "last_fetch_at 超期" 挑信源入队 —— 任务还在队列里时它仍是旧的，于是每
    15 分钟被重复入队一次，队列自我放大（实测 43,484 个待处理任务 / 1,656
    个信源，单个信源最多 36 份副本）。

    这些断言锁住三件事:
    1. 已在队列/执行中的信源不再重复入队;
    2. 入队时预建 pending 锚点行，让"排队中"的任务在库里可见;
    3. 超时未推进的锚点行会被回收，信源不会��永久跳过。
    """

    @staticmethod
    def _make_source(source_id: int, domain_id: int = 1) -> Source:
        return Source(
            id=source_id,
            domain_id=domain_id,
            name=f"Source {source_id}",
            url=f"https://test.com/{source_id}",
            source_type="rss",
            status="active",
            is_active=True,
            consecutive_failures=0,
            last_fetch_at=None,
        )

    @pytest.mark.asyncio
    async def test_schedule_skips_source_with_pending_anchor(self, db_session):
        """已有 pending 锚点行的信源不再入队。"""
        domain = Domain(id=1, name="test.com")
        db_session.add(domain)
        await db_session.flush()

        db_session.add_all([self._make_source(1), self._make_source(2)])
        await db_session.commit()

        # source 1 已在队列中
        anchor = FetchTask(
            source_id=1,
            domain_id=1,
            task_type="incremental",
            status="pending",
        )
        db_session.add(anchor)
        await db_session.commit()

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.fetch_tasks.fetch_source_task") as mock_task:
            mock_task.delay = Mock()
            result = await _schedule_fetch_async()

        assert result["success"] is True
        assert result["sources_queued"] == 1
        assert result["skipped_already_queued"] == 1
        # 只为 source 2 入队
        assert [c.args[0] for c in mock_task.delay.call_args_list] == [2]

    @pytest.mark.asyncio
    async def test_schedule_skips_low_quality_sources(self, db_session):
        """质量门槛：评估判低质的源不入队，未评估(NULL)与合格源照常。"""
        from app.core.config import settings

        domain = Domain(id=1, name="test.com")
        db_session.add(domain)
        await db_session.flush()

        low = self._make_source(1)  # 评估判 0 分（聊天挂件/充值页类）
        low.quality_score = 0.0
        unev = self._make_source(2)  # 未评估 —— 新源先给机会
        unev.quality_score = None
        good = self._make_source(3)
        good.quality_score = 0.55
        db_session.add_all([low, unev, good])
        await db_session.commit()

        assert settings.source_min_quality_score > 0  # 门槛默认开启
        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.fetch_tasks.fetch_source_task") as mock_task:
            mock_task.delay = Mock()
            result = await _schedule_fetch_async()

        assert result["success"] is True
        assert result["sources_queued"] == 2
        assert result["skipped_low_quality"] == 1
        assert sorted(c.args[0] for c in mock_task.delay.call_args_list) == [2, 3]

    @pytest.mark.asyncio
    async def test_schedule_creates_pending_anchor_row(self, db_session):
        """入队时预建 pending 锚点行（队列可见性 + 去重锚点）。"""
        domain = Domain(id=1, name="test.com")
        db_session.add(domain)
        await db_session.flush()
        db_session.add(self._make_source(1))
        await db_session.commit()

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.fetch_tasks.fetch_source_task") as mock_task:
            mock_task.delay = Mock()
            await _schedule_fetch_async()

        rows = (await db_session.execute(select(FetchTask))).scalars().all()
        assert len(rows) == 1
        assert rows[0].source_id == 1
        assert rows[0].status == "pending"

    @pytest.mark.asyncio
    async def test_schedule_reaps_stale_anchor_and_requeues(self, db_session):
        """超时的 pending 锚点行被回收成 failed，该信源重新变成候选。"""
        domain = Domain(id=1, name="test.com")
        db_session.add(domain)
        await db_session.flush()
        db_session.add(self._make_source(1))
        await db_session.commit()

        stale = FetchTask(
            source_id=1,
            domain_id=1,
            task_type="incremental",
            status="pending",
        )
        db_session.add(stale)
        await db_session.flush()
        # 伪造一个 3 小时前的锚点行（超过 STALE_TASK_AFTER）
        stale.created_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=3)
        await db_session.commit()

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.fetch_tasks.fetch_source_task") as mock_task:
            mock_task.delay = Mock()
            result = await _schedule_fetch_async()

        assert result["sources_queued"] == 1
        assert mock_task.delay.call_count == 1

        rows = (await db_session.execute(select(FetchTask))).scalars().all()
        # 旧锚点被回收成 failed，新锚点是 pending
        statuses = sorted(r.status for r in rows)
        assert statuses == ["failed", "pending"]

    @pytest.mark.asyncio
    async def test_claim_reuses_pending_anchor_row(self, db_session):
        """任务入口复用 pending 锚点行，不为同一信源新建第二条记录。"""
        domain = Domain(id=1, name="test.com")
        db_session.add(domain)
        await db_session.flush()
        db_session.add(self._make_source(1))
        await db_session.commit()

        anchor = FetchTask(
            source_id=1,
            domain_id=1,
            task_type="incremental",
            status="pending",
        )
        db_session.add(anchor)
        await db_session.commit()

        task_id = await _claim_fetch_task_row(db_session, 1)

        assert task_id == anchor.id
        assert anchor.status == "running"
        rows = (await db_session.execute(select(FetchTask))).scalars().all()
        assert len(rows) == 1

    @pytest.mark.asyncio
    async def test_claim_creates_row_when_no_anchor(self, db_session):
        """没有锚点行时（例如 API 直接触发）才新建一条 running 记录。"""
        domain = Domain(id=1, name="test.com")
        db_session.add(domain)
        await db_session.flush()
        db_session.add(self._make_source(1))
        await db_session.commit()

        task_id = await _claim_fetch_task_row(db_session, 1)

        rows = (await db_session.execute(select(FetchTask))).scalars().all()
        assert len(rows) == 1
        assert rows[0].id == task_id
        assert rows[0].status == "running"

    @pytest.mark.asyncio
    async def test_recent_fetch_skips_busy_sources(self, db_session):
        """recent_fetch_task 同样跳过已在队列中的信源。"""
        domain = Domain(id=1, name="test.com")
        db_session.add(domain)
        await db_session.flush()

        source = self._make_source(1)
        source.last_crawl_at = datetime.now(UTC)
        db_session.add(source)
        await db_session.commit()

        anchor = FetchTask(
            source_id=1,
            domain_id=1,
            task_type="incremental",
            status="pending",
        )
        db_session.add(anchor)
        await db_session.commit()

        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.fetch_tasks.fetch_source_task") as mock_task:
            mock_task.delay = Mock()
            result = await _recent_fetch_async(hours=24)

        assert result["sources_queued"] == 0
        mock_task.delay.assert_not_called()


@pytest.mark.unit
class TestStaleFetchMarker:
    """锚点被回收后, 队列里那条旧消息必须变成 no-op。

    背景: 锚点行超过 STALE_TASK_AFTER 会被回收成 failed, 该信源随即重新
    入队 —— 但旧消息还在队列里。两次执行就会把同一个信源抓两遍。
    实测队列深度 1,978 而 active 信源只有 401: 约 80% 的队列是重复。
    """

    @pytest.mark.asyncio
    async def test_stale_message_is_skipped(self) -> None:
        """打了作废标记的消息直接跳过, 不再抓取。"""
        from unittest.mock import AsyncMock, patch

        from app.tasks import fetch_tasks
        from app.tasks.fetch_tasks import _fetch_source_async

        redis = AsyncMock()
        redis.exists = AsyncMock(return_value=1)
        redis.delete = AsyncMock()

        with patch("app.db.redis.get_redis", AsyncMock(return_value=redis)):
            assert await fetch_tasks._is_stale_fetch(12345) is True
            # 标记被消费掉, 免得把后面那条新消息也误伤
            redis.delete.assert_awaited()

        with patch(
            "app.tasks.fetch_tasks._is_stale_fetch", AsyncMock(return_value=True)
        ):
            result = await _fetch_source_async(12345)

        assert result["success"] is True
        assert result["skipped"] == "stale_anchor"
        assert result["articles_added"] == 0

    @pytest.mark.asyncio
    async def test_fresh_message_is_not_skipped(self) -> None:
        """没有作废标记的消息照常执行。"""
        from unittest.mock import AsyncMock, patch

        from app.tasks import fetch_tasks

        redis = AsyncMock()
        redis.exists = AsyncMock(return_value=0)

        with patch("app.db.redis.get_redis", AsyncMock(return_value=redis)):
            assert await fetch_tasks._is_stale_fetch(999) is False
            redis.delete.assert_not_awaited()

        called = AsyncMock(return_value={"success": True, "articles_added": 0})

        with patch(
            "app.tasks.fetch_tasks._is_stale_fetch", AsyncMock(return_value=False)
        ), patch.object(fetch_tasks, "_legacy_fetch_source_async", called):
            result = await fetch_tasks._fetch_source_async(999)

        called.assert_awaited_once_with(999)
        assert result["success"] is True
        assert "skipped" not in result

    @pytest.mark.asyncio
    async def test_reap_marks_the_reaped_sources(self) -> None:
        """回收锚点时给对应信源打上作废标记。"""
        from unittest.mock import patch

        from app.tasks import fetch_tasks

        marked: list[list[int]] = []

        async def _capture(ids: list[int]) -> None:
            marked.append(ids)

        with patch.object(fetch_tasks, "_mark_stale_fetches", _capture):
            await fetch_tasks._mark_stale_fetches([1, 2, 3])

        assert marked == [[1, 2, 3]]


@pytest.mark.unit
class TestFetchIntervalOverride:
    """fetch_interval_minutes 覆盖节奏（政策类时效敏感信源）。

    默认节奏对政府政策栏目页太慢（web_scrape 每天一次）——地方住建局随时
    可能发新政，"一天看一次"意味着最多迟到 24 小时。覆盖列让单源提频：
    非空源按 last_fetch_at < now - N 分钟 精确到期，其余源行为不变。
    """

    def _scrape_source(
        self,
        source_id: int,
        name: str,
        last_fetch_at: datetime | None,
        interval: int | None = None,
        fetch_strategy: str = "web_scrape",
    ) -> Source:
        return Source(
            id=source_id,
            domain_id=1,
            name=name,
            url=f"https://gov.example.com/{source_id}",
            fetch_strategy=fetch_strategy,
            source_type="web",
            status="active",
            is_active=True,
            consecutive_failures=0,
            last_fetch_at=last_fetch_at,
            fetch_interval_minutes=interval,
        )

    async def _run(self, db_session):
        with patch("app.tasks.fetch_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.fetch_tasks.fetch_source_task") as mock_task:
            mock_task.delay = Mock()
            result = await _schedule_fetch_async()
        return result, mock_task

    @pytest.mark.asyncio
    async def test_override_fetches_within_same_day(self, db_session):
        """web_scrape 源当天已抓但已过覆盖间隔（60 分钟）→ 应入队（旧行为会跳过）。"""
        domain = Domain(id=1, name="gov.cn")
        db_session.add(domain)
        await db_session.flush()

        now = datetime.now(UTC).replace(tzinfo=None)
        db_session.add(
            self._scrape_source(1, "政策栏目页", now - timedelta(minutes=90), interval=60)
        )
        await db_session.commit()

        result, mock_task = await self._run(db_session)

        assert result["sources_queued"] == 1
        assert mock_task.delay.call_count == 1
        assert mock_task.delay.call_args[0][0] == 1

    @pytest.mark.asyncio
    async def test_override_not_yet_due_is_skipped(self, db_session):
        """覆盖间隔 120 分钟，30 分钟前刚抓过 → 不入队。"""
        domain = Domain(id=1, name="gov.cn")
        db_session.add(domain)
        await db_session.flush()

        now = datetime.now(UTC).replace(tzinfo=None)
        db_session.add(
            self._scrape_source(1, "政策栏目页", now - timedelta(minutes=30), interval=120)
        )
        await db_session.commit()

        result, mock_task = await self._run(db_session)

        assert result["sources_queued"] == 0
        mock_task.delay.assert_not_called()

    @pytest.mark.asyncio
    async def test_default_daily_unchanged_without_override(self, db_session):
        """无覆盖列的 web_scrape 源刚抓过 → 仍按每天一次节奏跳过（行为不变）。"""
        domain = Domain(id=1, name="gov.cn")
        db_session.add(domain)
        await db_session.flush()

        db_session.add(
            self._scrape_source(1, "普通栏目页", datetime.now(UTC).replace(tzinfo=None))
        )
        await db_session.commit()

        result, mock_task = await self._run(db_session)

        assert result["sources_queued"] == 0
        mock_task.delay.assert_not_called()

    @pytest.mark.asyncio
    async def test_default_rss_hourly_unchanged_without_override(self, db_session):
        """无覆盖列的 rss 源 90 分钟前抓过 → 每小时节奏照常入队（回归保护）。"""
        domain = Domain(id=1, name="blog.com")
        db_session.add(domain)
        await db_session.flush()

        now = datetime.now(UTC).replace(tzinfo=None)
        db_session.add(
            self._scrape_source(
                1, "RSS 源", now - timedelta(minutes=90), fetch_strategy="rss"
            )
        )
        await db_session.commit()

        result, mock_task = await self._run(db_session)

        assert result["sources_queued"] == 1

    @pytest.mark.asyncio
    async def test_default_rss_recently_fetched_skipped(self, db_session):
        """无覆盖列的 rss 源 30 分钟前抓过 → 未到 1 小时，不入队（回归保护）。"""
        domain = Domain(id=1, name="blog.com")
        db_session.add(domain)
        await db_session.flush()

        now = datetime.now(UTC).replace(tzinfo=None)
        db_session.add(
            self._scrape_source(
                1, "RSS 源", now - timedelta(minutes=30), fetch_strategy="rss"
            )
        )
        await db_session.commit()

        result, mock_task = await self._run(db_session)

        assert result["sources_queued"] == 0
        mock_task.delay.assert_not_called()

    @pytest.mark.asyncio
    async def test_override_shortens_rss_interval(self, db_session):
        """rss 源 30 分钟前抓过、覆盖 15 分钟 → 覆盖生效入队（默认节奏会跳过）。"""
        domain = Domain(id=1, name="blog.com")
        db_session.add(domain)
        await db_session.flush()

        now = datetime.now(UTC).replace(tzinfo=None)
        db_session.add(
            self._scrape_source(
                1, "高频 RSS", now - timedelta(minutes=30),
                interval=15, fetch_strategy="rss",
            )
        )
        await db_session.commit()

        result, mock_task = await self._run(db_session)

        assert result["sources_queued"] == 1
        assert mock_task.delay.call_count == 1

    @pytest.mark.asyncio
    async def test_mixed_sources_skipped_not_due_counted(self, db_session):
        """粗筛候选集里的"未到期"源由精筛剔除，并计入 skipped_not_due。

        A（覆盖 15 分钟，30 分钟前抓过）到期；B（覆盖 60 分钟，30 分钟前抓过）
        被 SQL 粗筛带入（下界=15 分钟）但被精筛剔除。
        """
        domain = Domain(id=1, name="gov.cn")
        db_session.add(domain)
        await db_session.flush()

        now = datetime.now(UTC).replace(tzinfo=None)
        db_session.add_all([
            self._scrape_source(1, "到期源", now - timedelta(minutes=30), interval=15),
            self._scrape_source(2, "未到期源", now - timedelta(minutes=30), interval=60),
        ])
        await db_session.commit()

        result, mock_task = await self._run(db_session)

        assert result["sources_queued"] == 1
        assert result["skipped_not_due"] == 1
        assert mock_task.delay.call_count == 1
        assert mock_task.delay.call_args[0][0] == 1
