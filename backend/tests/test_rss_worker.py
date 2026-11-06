"""
Unit tests for RSSWorker.

Covers feed fetching, parsing, article extraction, retry logic,
error handling, date parsing, and feed update tracking.
"""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.services.content_fetcher.models import ArticleData
from app.services.content_fetcher.workers.rss_worker import (
    FeedError,
    FeedUpdate,
    RSSWorker,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class FeedDict(dict):
    """Dict subclass that also supports attribute access (like FeedParserDict)."""

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name)

    def __setattr__(self, name, value):
        self[name] = value

    def __delattr__(self, name):
        try:
            del self[name]
        except KeyError:
            raise AttributeError(name)


def _make_source(
    source_id: int = 1,
    url: str = "https://www.example.com",
    rss_url: str = "https://www.example.com/feed.xml",
    domain_id: int = 10,
) -> MagicMock:
    """Create a mock Source object."""
    source = MagicMock(spec=["id", "url", "rss_url", "domain_id"])
    source.id = source_id
    source.url = url
    source.rss_url = rss_url
    source.domain_id = domain_id
    return source


def _make_feed_entry(
    title: str = "Test Entry",
    link: str = "https://www.example.com/article/1",
    summary: str = "Summary of the article",
    author: str = "Author Name",
    published_parsed: tuple | None = (2024, 1, 15, 12, 0, 0, 0, 0, 0),
    content_value: str | None = None,
) -> FeedDict:
    """Create a mock feedparser entry."""
    entry = FeedDict()
    entry["title"] = title
    entry["link"] = link
    entry["summary"] = summary
    entry["author"] = author
    entry["published_parsed"] = published_parsed
    entry["updated_parsed"] = None
    entry["id"] = f"entry-{title}"
    entry["tags"] = []
    entry["enclosures"] = []
    entry["comments"] = None

    if content_value:
        entry["content"] = [FeedDict(value=content_value, type="text/html")]

    return entry


def _make_feed_data(
    entries: list | None = None,
    feed_title: str = "Test Feed",
    feed_link: str = "https://www.example.com",
    etag: str | None = None,
    last_modified: str | None = None,
    bozo: bool = False,
) -> dict:
    """Create mock feed_data dict as returned by fetch_feed."""
    if entries is None:
        entries = [_make_feed_entry()]

    feed_info = FeedDict()
    feed_info["title"] = feed_title
    feed_info["link"] = feed_link
    feed_info["description"] = "A test feed"
    feed_info["language"] = "en"
    feed_info["updated_parsed"] = (2024, 1, 15, 12, 0, 0, 0, 0, 0)
    feed_info["links"] = []
    feed_info["author"] = None
    feed_info["tags"] = []

    return {
        "feed": feed_info,
        "entries": entries,
        "url": feed_link,
        "etag": etag,
        "last_modified": last_modified,
        "status": 200,
    }


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


class TestFeedError:
    """Tests for FeedError dataclass."""

    def test_default_values(self) -> None:
        error = FeedError(message="test error")
        assert error.message == "test error"
        assert error.error_type == "general"
        assert error.retryable is True
        assert error.timestamp is not None

    def test_custom_values(self) -> None:
        error = FeedError(
            message="http error",
            error_type="http_error",
            retryable=False,
        )
        assert error.error_type == "http_error"
        assert error.retryable is False


class TestFeedUpdate:
    """Tests for FeedUpdate dataclass."""

    def test_default_values(self) -> None:
        update = FeedUpdate(feed_url="https://example.com/feed", entry_count=5, new_entries=3)
        assert update.feed_url == "https://example.com/feed"
        assert update.entry_count == 5
        assert update.new_entries == 3
        assert update.last_build_date is None
        assert update.update_timestamp is not None


# ---------------------------------------------------------------------------
# RSSWorker init and lifecycle
# ---------------------------------------------------------------------------


class TestRSSWorkerInit:
    """Tests for RSSWorker initialization and lifecycle."""

    def test_init_default_values(self) -> None:
        worker = RSSWorker()
        assert worker.timeout == RSSWorker.DEFAULT_TIMEOUT
        assert worker.max_retries == RSSWorker.MAX_RETRIES
        assert worker.user_agent == RSSWorker.DEFAULT_USER_AGENT

    def test_init_custom_values(self) -> None:
        worker = RSSWorker(timeout=60.0, max_retries=5, user_agent="CustomBot/1.0")
        assert worker.timeout == 60.0
        assert worker.max_retries == 5
        assert worker.user_agent == "CustomBot/1.0"

    def test_init_client_is_none(self) -> None:
        worker = RSSWorker()
        assert worker._client is None

    @pytest.mark.asyncio
    async def test_get_client_creates_client(self) -> None:
        worker = RSSWorker()
        client = await worker._get_client()
        assert isinstance(client, httpx.AsyncClient)
        await worker.close()

    @pytest.mark.asyncio
    async def test_close_sets_client_none(self) -> None:
        worker = RSSWorker()
        await worker._get_client()
        await worker.close()
        assert worker._client is None

    @pytest.mark.asyncio
    async def test_close_clears_fetch_times(self) -> None:
        worker = RSSWorker()
        worker._last_fetch_times["key"] = datetime.now(UTC)
        await worker.close()
        assert len(worker._last_fetch_times) == 0

    @pytest.mark.asyncio
    async def test_close_when_no_client(self) -> None:
        worker = RSSWorker()
        # Should not raise
        await worker.close()


# ---------------------------------------------------------------------------
# fetch_feed
# ---------------------------------------------------------------------------


class TestFetchFeed:
    """Tests for RSSWorker.fetch_feed."""

    @pytest.mark.asyncio
    async def test_fetch_feed_success(self) -> None:
        worker = RSSWorker()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.headers = {"ETag": "abc123", "Last-Modified": "Mon, 15 Jan 2024 12:00:00 GMT"}
        mock_response.content = b"<rss><channel><title>Test</title></channel></rss>"
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        with patch.object(worker, "_get_client", return_value=mock_client), patch("app.services.content_fetcher.workers.rss_worker.feedparser") as mock_fp:
            mock_feed = FeedDict(title="Test")

            mock_fp.parse.return_value = FeedDict(

                feed=mock_feed,

                entries=[],

                bozo=False,

            )

            result, error = await worker.fetch_feed("https://example.com/feed.xml")


        assert error is None
        assert result is not None
        assert result["status"] == 200

    @pytest.mark.asyncio
    async def test_fetch_feed_not_modified_304(self) -> None:
        worker = RSSWorker()
        mock_response = MagicMock()
        mock_response.status_code = 304

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        with patch.object(worker, "_get_client", return_value=mock_client):
            result, error = await worker.fetch_feed("https://example.com/feed.xml")

        assert result is None
        assert error is None

    @pytest.mark.asyncio
    async def test_fetch_feed_with_conditional_headers(self) -> None:
        worker = RSSWorker()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.headers = {}
        mock_response.content = b"<rss></rss>"
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        with patch.object(worker, "_get_client", return_value=mock_client), patch("app.services.content_fetcher.workers.rss_worker.feedparser") as mock_fp:
            mock_fp.parse.return_value = FeedDict(

                feed=FeedDict(title="Test"), entries=[], bozo=False,

            )

            await worker.fetch_feed(

                "https://example.com/feed.xml",

                etag="etag-value",

                last_modified="Mon, 15 Jan 2024 12:00:00 GMT",

            )


        call_kwargs = mock_client.get.call_args
        headers = call_kwargs.kwargs.get("headers") or call_kwargs[1].get("headers", {})
        assert headers.get("If-None-Match") == "etag-value"
        assert headers.get("If-Modified-Since") == "Mon, 15 Jan 2024 12:00:00 GMT"

    @pytest.mark.asyncio
    async def test_fetch_feed_timeout_with_retries(self) -> None:
        worker = RSSWorker(max_retries=2)
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=httpx.TimeoutException("timeout"))

        with patch.object(worker, "_get_client", return_value=mock_client), patch("app.services.content_fetcher.workers.rss_worker.asyncio.sleep", new_callable=AsyncMock):
            result, error = await worker.fetch_feed("https://example.com/feed.xml")


        assert result is None
        assert error is not None
        assert error.error_type == "timeout"
        assert error.retryable is True

    @pytest.mark.asyncio
    async def test_fetch_feed_http_4xx_no_retry(self) -> None:
        worker = RSSWorker(max_retries=3)
        mock_response = MagicMock()
        mock_response.status_code = 404

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(
            side_effect=httpx.HTTPStatusError(
                "Not Found", request=MagicMock(), response=mock_response,
            )
        )

        with patch.object(worker, "_get_client", return_value=mock_client):
            result, error = await worker.fetch_feed("https://example.com/feed.xml")

        assert result is None
        assert error is not None
        assert error.error_type == "http_error"
        assert error.retryable is False

    @pytest.mark.asyncio
    async def test_fetch_feed_http_5xx_retries(self) -> None:
        worker = RSSWorker(max_retries=2)
        mock_response = MagicMock()
        mock_response.status_code = 500

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(
            side_effect=httpx.HTTPStatusError(
                "Server Error", request=MagicMock(), response=mock_response,
            )
        )

        with patch.object(worker, "_get_client", return_value=mock_client), patch("app.services.content_fetcher.workers.rss_worker.asyncio.sleep", new_callable=AsyncMock):
            result, error = await worker.fetch_feed("https://example.com/feed.xml")


        assert result is None
        assert error is not None
        assert error.error_type == "http_error"
        assert error.retryable is True

    @pytest.mark.asyncio
    async def test_fetch_feed_generic_http_error_retries(self) -> None:
        worker = RSSWorker(max_retries=2)
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=httpx.HTTPError("connection error"))

        with patch.object(worker, "_get_client", return_value=mock_client), patch("app.services.content_fetcher.workers.rss_worker.asyncio.sleep", new_callable=AsyncMock):
            result, error = await worker.fetch_feed("https://example.com/feed.xml")


        assert result is None
        assert error is not None
        assert error.error_type == "http_error"

    @pytest.mark.asyncio
    async def test_fetch_feed_unexpected_error(self) -> None:
        worker = RSSWorker()
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=RuntimeError("unexpected"))

        with patch.object(worker, "_get_client", return_value=mock_client):
            result, error = await worker.fetch_feed("https://example.com/feed.xml")

        assert result is None
        assert error is not None
        assert error.error_type == "unknown"
        assert error.retryable is False

    @pytest.mark.asyncio
    async def test_fetch_feed_with_bozo_warning(self) -> None:
        """Bozo (malformed) feeds should still return results if parseable."""
        worker = RSSWorker()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.headers = {}
        mock_response.content = b"<rss>malformed"
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        with patch.object(worker, "_get_client", return_value=mock_client), patch("app.services.content_fetcher.workers.rss_worker.feedparser") as mock_fp:
            mock_fp.parse.return_value = FeedDict(

                feed=FeedDict(title="Partial Feed"),

                entries=[],

                bozo=True,

                bozo_exception="XML parse error",

            )

            result, error = await worker.fetch_feed("https://example.com/feed.xml")


        # Should still return results despite bozo warning
        assert result is not None
        assert error is None


# ---------------------------------------------------------------------------
# parse_feed
# ---------------------------------------------------------------------------


class TestParseFeed:
    """Tests for RSSWorker.parse_feed."""

    def test_parse_valid_feed(self) -> None:
        worker = RSSWorker()
        feed_data = _make_feed_data()

        result = worker.parse_feed(feed_data)

        assert result["title"] == "Test Feed"
        assert result["link"] == "https://www.example.com"
        assert result["entry_count"] == 1

    def test_parse_feed_raises_on_invalid_data(self) -> None:
        worker = RSSWorker()

        with pytest.raises(ValueError, match="Invalid feed data"):
            worker.parse_feed({})

    def test_parse_feed_raises_on_missing_feed(self) -> None:
        worker = RSSWorker()

        with pytest.raises(ValueError, match="Invalid feed data"):
            worker.parse_feed({"entries": []})

    def test_parse_feed_extracts_metadata(self) -> None:
        worker = RSSWorker()
        feed_data = _make_feed_data()

        result = worker.parse_feed(feed_data)

        assert result["description"] == "A test feed"
        assert result["language"] == "en"
        assert result["etag"] is None
        assert result["last_modified"] is None

    def test_parse_feed_extracts_etag_and_last_modified(self) -> None:
        worker = RSSWorker()
        feed_data = _make_feed_data(etag="abc", last_modified="Mon, 15 Jan 2024 12:00:00 GMT")

        result = worker.parse_feed(feed_data)

        assert result["etag"] == "abc"
        assert result["last_modified"] == "Mon, 15 Jan 2024 12:00:00 GMT"

    def test_parse_feed_with_no_title(self) -> None:
        worker = RSSWorker()
        feed_info = FeedDict(title=None, link="https://example.com", description=None,
                             language=None, updated_parsed=None, links=[], author=None, tags=[])
        feed_data = {"feed": feed_info, "entries": []}

        result = worker.parse_feed(feed_data)

        assert result["title"] == "Untitled Feed"

    def test_parse_feed_extracts_html_link(self) -> None:
        worker = RSSWorker()
        feed_info = FeedDict(
            title="Feed",
            link=None,
            description=None,
            language=None,
            updated_parsed=None,
            links=[FeedDict(type="text/html", href="https://example.com")],
            author=None,
            tags=[],
        )
        feed_data = {"feed": feed_info, "entries": []}

        result = worker.parse_feed(feed_data)

        assert result["link"] == "https://example.com"

    def test_parse_feed_extracts_tags(self) -> None:
        worker = RSSWorker()
        feed_info = FeedDict(
            title="Feed", link="https://example.com", description=None,
            language=None, updated_parsed=None, links=[], author=None,
            tags=[FeedDict(term="python"), FeedDict(term="ai")],
        )
        feed_data = {"feed": feed_info, "entries": []}

        result = worker.parse_feed(feed_data)

        assert "python" in result["tags"]
        assert "ai" in result["tags"]

    def test_parse_feed_extracts_string_tags(self) -> None:
        worker = RSSWorker()
        feed_info = FeedDict(
            title="Feed", link="https://example.com", description=None,
            language=None, updated_parsed=None, links=[], author=None,
            tags=["python", "ai"],
        )
        feed_data = {"feed": feed_info, "entries": []}

        result = worker.parse_feed(feed_data)

        assert "python" in result["tags"]

    def test_parse_feed_extracts_author_from_author_detail(self) -> None:
        worker = RSSWorker()
        feed_info = FeedDict(
            title="Feed", link="https://example.com", description=None,
            language=None, updated_parsed=None, links=[],
            author_detail=FeedDict(name="John Doe"), author=None, tags=[],
        )
        feed_data = {"feed": feed_info, "entries": []}

        result = worker.parse_feed(feed_data)

        assert result["author"] == "John Doe"

    def test_parse_feed_extracts_author_from_field(self) -> None:
        worker = RSSWorker()
        feed_info = FeedDict(
            title="Feed", link="https://example.com", description=None,
            language=None, updated_parsed=None, links=[], tags=[],
            author="Jane Doe",
        )
        feed_data = {"feed": feed_info, "entries": []}

        result = worker.parse_feed(feed_data)

        assert result["author"] == "Jane Doe"

    def test_parse_feed_extracts_updated_date(self) -> None:
        worker = RSSWorker()
        feed_data = _make_feed_data()

        result = worker.parse_feed(feed_data)

        assert result["updated"] is not None
        assert result["updated"].year == 2024


# ---------------------------------------------------------------------------
# extract_articles
# ---------------------------------------------------------------------------


class TestExtractArticles:
    """Tests for RSSWorker.extract_articles."""

    def test_extracts_articles_from_entries(self) -> None:
        worker = RSSWorker()
        entries = [_make_feed_entry()]
        feed_data = _make_feed_data(entries=entries)
        parsed = worker.parse_feed(feed_data)

        source = _make_source()
        articles = worker.extract_articles(parsed, source)

        assert len(articles) == 1
        assert articles[0].title == "Test Entry"

    def test_skips_entries_without_link(self) -> None:
        worker = RSSWorker()
        entry = _make_feed_entry()
        entry.link = None
        feed_data = _make_feed_data(entries=[entry])
        parsed = worker.parse_feed(feed_data)

        source = _make_source()
        articles = worker.extract_articles(parsed, source)

        assert len(articles) == 0

    def test_resolves_relative_urls(self) -> None:
        worker = RSSWorker()
        entry = _make_feed_entry(link="/article/relative")
        feed_data = _make_feed_data(entries=[entry])
        parsed = worker.parse_feed(feed_data)

        source = _make_source()
        articles = worker.extract_articles(parsed, source)

        assert len(articles) == 1
        assert articles[0].url.startswith("https://")

    def test_uses_summary_as_title_when_no_title(self) -> None:
        worker = RSSWorker()
        entry = _make_feed_entry(title="", summary="This is a summary that serves as a fallback title")
        feed_data = _make_feed_data(entries=[entry])
        parsed = worker.parse_feed(feed_data)

        source = _make_source()
        articles = worker.extract_articles(parsed, source)

        assert len(articles) == 1
        assert articles[0].title != ""

    def test_uses_untitled_when_no_title_or_summary(self) -> None:
        worker = RSSWorker()
        entry = _make_feed_entry(title="", summary="")
        feed_data = _make_feed_data(entries=[entry])
        parsed = worker.parse_feed(feed_data)

        source = _make_source()
        articles = worker.extract_articles(parsed, source)

        assert len(articles) == 1
        assert articles[0].title == "Untitled"

    def test_filters_entries_older_than_since(self) -> None:
        worker = RSSWorker()
        old_entry = _make_feed_entry(
            title="Old Article",
            published_parsed=(2020, 1, 15, 12, 0, 0, 0, 0, 0),
        )
        new_entry = _make_feed_entry(
            title="New Article",
            link="https://www.example.com/article/new",
            published_parsed=(2024, 6, 15, 12, 0, 0, 0, 0, 0),
        )
        feed_data = _make_feed_data(entries=[old_entry, new_entry])
        parsed = worker.parse_feed(feed_data)

        source = _make_source()
        since = datetime(2023, 1, 1, tzinfo=UTC)
        articles = worker.extract_articles(parsed, source, since=since)

        assert len(articles) == 1
        assert articles[0].title == "New Article"

    def test_extracts_content_from_entry(self) -> None:
        worker = RSSWorker()
        entry = _make_feed_entry(content_value="<p>Full article content</p>")
        feed_data = _make_feed_data(entries=[entry])
        parsed = worker.parse_feed(feed_data)

        source = _make_source()
        articles = worker.extract_articles(parsed, source)

        assert len(articles) == 1
        assert articles[0].content is not None

    def test_article_metadata_includes_source_type(self) -> None:
        worker = RSSWorker()
        entry = _make_feed_entry()
        feed_data = _make_feed_data(entries=[entry])
        parsed = worker.parse_feed(feed_data)

        source = _make_source()
        articles = worker.extract_articles(parsed, source)

        assert articles[0].metadata["source_type"] == "rss"

    def test_article_metadata_includes_entry_id(self) -> None:
        worker = RSSWorker()
        entry = _make_feed_entry()
        feed_data = _make_feed_data(entries=[entry])
        parsed = worker.parse_feed(feed_data)

        source = _make_source()
        articles = worker.extract_articles(parsed, source)

        assert articles[0].metadata["entry_id"] == "entry-Test Entry"

    def test_article_metadata_includes_comments(self) -> None:
        worker = RSSWorker()
        entry = _make_feed_entry()
        entry.comments = "https://www.example.com/article/1/comments"
        feed_data = _make_feed_data(entries=[entry])
        parsed = worker.parse_feed(feed_data)

        source = _make_source()
        articles = worker.extract_articles(parsed, source)

        assert articles[0].metadata["comments_url"] == "https://www.example.com/article/1/comments"

    def test_extracts_tags_from_entry(self) -> None:
        worker = RSSWorker()
        entry = _make_feed_entry()
        entry.tags = [{"term": "python"}, {"term": "ai"}]
        feed_data = _make_feed_data(entries=[entry])
        parsed = worker.parse_feed(feed_data)

        source = _make_source()
        articles = worker.extract_articles(parsed, source)

        assert "python" in articles[0].metadata["tags"]

    def test_handles_entry_extraction_error(self) -> None:
        worker = RSSWorker()
        # Create an entry that causes an error during extraction
        entry = _make_feed_entry()
        entry.link = None  # This will cause _extract_entry to return None
        feed_data = _make_feed_data(entries=[entry])
        parsed = worker.parse_feed(feed_data)

        source = _make_source()
        articles = worker.extract_articles(parsed, source)

        assert len(articles) == 0

    def test_extracts_enclosures(self) -> None:
        worker = RSSWorker()
        entry = _make_feed_entry()
        entry.enclosures = [{"href": "https://example.com/audio.mp3", "type": "audio/mpeg", "length": "12345"}]
        feed_data = _make_feed_data(entries=[entry])
        parsed = worker.parse_feed(feed_data)

        source = _make_source()
        articles = worker.extract_articles(parsed, source)

        assert len(articles[0].metadata["enclosures"]) == 1
        assert articles[0].metadata["enclosures"][0]["url"] == "https://example.com/audio.mp3"


# ---------------------------------------------------------------------------
# process_feed
# ---------------------------------------------------------------------------


class TestProcessFeed:
    """Tests for RSSWorker.process_feed."""

    @pytest.mark.asyncio
    async def test_process_feed_success(self) -> None:
        worker = RSSWorker()
        source = _make_source()
        feed_data = _make_feed_data()

        with patch.object(
            worker, "fetch_feed", new_callable=AsyncMock, return_value=(feed_data, None)
        ):
            articles, update, error = await worker.process_feed(source)

        assert error is None
        assert len(articles) >= 1
        assert update is not None
        assert update.feed_url == source.rss_url

    @pytest.mark.asyncio
    async def test_process_feed_no_rss_url(self) -> None:
        worker = RSSWorker()
        source = _make_source(rss_url=None)

        articles, update, error = await worker.process_feed(source)

        assert articles == []
        assert update is None
        assert error is not None
        assert error.error_type == "configuration"
        assert error.retryable is False

    @pytest.mark.asyncio
    async def test_process_feed_fetch_error(self) -> None:
        worker = RSSWorker()
        source = _make_source()
        fetch_error = FeedError(message="Timeout", error_type="timeout")

        with patch.object(
            worker, "fetch_feed", new_callable=AsyncMock,
            return_value=(None, fetch_error),
        ):
            articles, update, error = await worker.process_feed(source)

        assert articles == []
        assert update is None
        assert error is not None
        assert error.error_type == "timeout"

    @pytest.mark.asyncio
    async def test_process_feed_not_modified(self) -> None:
        worker = RSSWorker()
        source = _make_source()

        with patch.object(
            worker, "fetch_feed", new_callable=AsyncMock,
            return_value=(None, None),  # 304 not modified
        ):
            articles, update, error = await worker.process_feed(source)

        assert articles == []
        assert update is not None
        assert update.entry_count == 0
        assert update.new_entries == 0
        assert error is None

    @pytest.mark.asyncio
    async def test_process_feed_caches_etag(self) -> None:
        worker = RSSWorker()
        source = _make_source()
        feed_data = _make_feed_data(etag="test-etag")

        with patch.object(
            worker, "fetch_feed", new_callable=AsyncMock, return_value=(feed_data, None)
        ):
            await worker.process_feed(source)

        # Check that ETag was cached
        etag_key = f"{source.rss_url}:etag"
        assert etag_key in worker._last_fetch_times
        assert worker._last_fetch_times[etag_key] == "test-etag"

    @pytest.mark.asyncio
    async def test_process_feed_caches_last_modified(self) -> None:
        worker = RSSWorker()
        source = _make_source()
        feed_data = _make_feed_data(last_modified="Mon, 15 Jan 2024 12:00:00 GMT")

        with patch.object(
            worker, "fetch_feed", new_callable=AsyncMock, return_value=(feed_data, None)
        ):
            await worker.process_feed(source)

        lm_key = f"{source.rss_url}:modified"
        assert lm_key in worker._last_fetch_times

    @pytest.mark.asyncio
    async def test_process_feed_uses_cached_etag(self) -> None:
        worker = RSSWorker()
        source = _make_source()
        worker._last_fetch_times[f"{source.rss_url}:etag"] = "cached-etag"
        worker._last_fetch_times[f"{source.rss_url}:modified"] = "cached-modified"

        feed_data = _make_feed_data()

        with patch.object(
            worker, "fetch_feed", new_callable=AsyncMock, return_value=(feed_data, None)
        ) as mock_fetch:
            await worker.process_feed(source)

            call_args = mock_fetch.call_args
            assert call_args.kwargs.get("etag") == "cached-etag" or call_args[1].get("etag") == "cached-etag"

    @pytest.mark.asyncio
    async def test_process_feed_handles_processing_error(self) -> None:
        worker = RSSWorker()
        source = _make_source()
        feed_data = _make_feed_data()

        with patch.object(
            worker, "fetch_feed", new_callable=AsyncMock, return_value=(feed_data, None)
        ), patch.object(
            worker, "parse_feed", side_effect=ValueError("bad feed"),
        ):
            articles, update, error = await worker.process_feed(source)

        assert articles == []
        assert update is None
        assert error is not None
        assert error.error_type == "processing"

    @pytest.mark.asyncio
    async def test_process_feed_with_since_filter(self) -> None:
        worker = RSSWorker()
        source = _make_source()
        feed_data = _make_feed_data()
        since = datetime(2023, 1, 1, tzinfo=UTC)

        with patch.object(
            worker, "fetch_feed", new_callable=AsyncMock, return_value=(feed_data, None)
        ):
            articles, update, error = await worker.process_feed(source, since=since)

        assert error is None


# ---------------------------------------------------------------------------
# Helper methods
# ---------------------------------------------------------------------------


class TestHelperMethods:
    """Tests for RSSWorker helper methods."""

    def test_extract_entry_content_html(self) -> None:
        worker = RSSWorker()
        entry = FeedDict(
            content=[FeedDict(value="<p>HTML content</p>", type="text/html")],
        )
        result = worker._extract_entry_content(entry)
        assert result == "<p>HTML content</p>"

    def test_extract_entry_content_plain(self) -> None:
        worker = RSSWorker()
        entry = FeedDict(
            content=[FeedDict(value="Plain text", type="text/plain")],
        )
        result = worker._extract_entry_content(entry)
        assert result == "Plain text"

    def test_extract_entry_content_fallback_summary(self) -> None:
        worker = RSSWorker()
        entry = FeedDict(summary="Summary content")
        result = worker._extract_entry_content(entry)
        assert result == "Summary content"

    def test_extract_entry_content_fallback_description(self) -> None:
        worker = RSSWorker()
        entry = FeedDict(description="Description content")
        result = worker._extract_entry_content(entry)
        assert result == "Description content"

    def test_extract_entry_content_returns_none_when_empty(self) -> None:
        worker = RSSWorker()
        entry = FeedDict()
        result = worker._extract_entry_content(entry)
        assert result is None

    def test_extract_entry_author_from_detail(self) -> None:
        worker = RSSWorker()
        entry = FeedDict(author_detail=FeedDict(name="John"))
        result = worker._extract_entry_author(entry)
        assert result == "John"

    def test_extract_entry_author_from_field(self) -> None:
        worker = RSSWorker()
        entry = FeedDict(author="Jane")
        result = worker._extract_entry_author(entry)
        assert result == "Jane"

    def test_extract_entry_author_from_dc_creator(self) -> None:
        worker = RSSWorker()
        entry = FeedDict(dc_creator="DC Author")
        result = worker._extract_entry_author(entry)
        assert result == "DC Author"

    def test_extract_entry_author_returns_none(self) -> None:
        worker = RSSWorker()
        entry = FeedDict()
        result = worker._extract_entry_author(entry)
        assert result is None

    def test_parse_entry_date_published(self) -> None:
        worker = RSSWorker()
        entry = FeedDict(
            published_parsed=(2024, 1, 15, 12, 0, 0, 0, 0, 0),
            updated_parsed=None,
        )
        result = worker._parse_entry_date(entry)
        assert result is not None
        assert result.year == 2024

    def test_parse_entry_date_updated(self) -> None:
        worker = RSSWorker()
        entry = FeedDict(
            published_parsed=None,
            updated_parsed=(2024, 6, 15, 12, 0, 0, 0, 0, 0),
        )
        result = worker._parse_entry_date(entry)
        assert result is not None
        assert result.month == 6

    def test_parse_entry_date_returns_none(self) -> None:
        worker = RSSWorker()
        entry = FeedDict(published_parsed=None, updated_parsed=None)
        result = worker._parse_entry_date(entry)
        assert result is None

    def test_parse_entry_date_handles_invalid_parsed(self) -> None:
        worker = RSSWorker()
        entry = FeedDict(published_parsed="invalid", updated_parsed=None)
        result = worker._parse_entry_date(entry)
        assert result is None

    def test_strip_html(self) -> None:
        worker = RSSWorker()
        result = worker._strip_html("<p>Hello <b>World</b></p>")
        assert "Hello" in result
        assert "World" in result
        assert "<" not in result

    def test_strip_html_removes_entities(self) -> None:
        worker = RSSWorker()
        result = worker._strip_html("Hello &amp; World &nbsp;")
        assert "&amp;" not in result

    def test_strip_html_normalizes_whitespace(self) -> None:
        worker = RSSWorker()
        result = worker._strip_html("Hello   World\n\nNew line")
        assert "  " not in result

    def test_extract_tags_dict_tags(self) -> None:
        worker = RSSWorker()
        entry = FeedDict(tags=[FeedDict(term="python"), FeedDict(term="ai")])
        result = worker._extract_tags(entry)
        assert "python" in result
        assert "ai" in result

    def test_extract_tags_string_tags(self) -> None:
        worker = RSSWorker()
        entry = FeedDict(tags=["python", "ai"])
        result = worker._extract_tags(entry)
        assert "python" in result

    def test_extract_tags_label_fallback(self) -> None:
        worker = RSSWorker()
        entry = FeedDict(tags=[FeedDict(label="Python")])
        result = worker._extract_tags(entry)
        assert "Python" in result

    def test_extract_enclosures(self) -> None:
        worker = RSSWorker()
        entry = FeedDict(
            enclosures=[FeedDict(href="https://example.com/audio.mp3", type="audio/mpeg", length="12345")]
        )
        result = worker._extract_enclosures(entry)
        assert len(result) == 1
        assert result[0]["url"] == "https://example.com/audio.mp3"

    def test_extract_enclosures_non_dict(self) -> None:
        worker = RSSWorker()
        entry = FeedDict(enclosures=["not-a-dict"])
        result = worker._extract_enclosures(entry)
        assert len(result) == 0

    def test_parse_feed_date_handles_invalid(self) -> None:
        worker = RSSWorker()
        feed_info = FeedDict(updated_parsed="invalid")
        result = worker._parse_feed_date(feed_info)
        assert result is None

    def test_parse_feed_date_handles_none(self) -> None:
        worker = RSSWorker()
        feed_info = FeedDict()
        result = worker._parse_feed_date(feed_info)
        assert result is None

    def test_extract_feed_link_from_links_array(self) -> None:
        worker = RSSWorker()
        feed_info = FeedDict(
            link=None,
            links=[FeedDict(type="text/html", href="https://example.com")],
        )
        result = worker._extract_feed_link(feed_info)
        assert result == "https://example.com"

    def test_extract_feed_link_returns_none_when_no_links(self) -> None:
        worker = RSSWorker()
        feed_info = FeedDict(link=None, links=[])
        result = worker._extract_feed_link(feed_info)
        assert result is None


# ---------------------------------------------------------------------------
# Additional _extract_entry tests
# ---------------------------------------------------------------------------


class TestExtractEntryAdditional:
    """Additional tests for RSSWorker._extract_entry edge cases."""

    def test_entry_with_no_link_returns_none(self) -> None:
        """Entry missing a link should return None."""
        worker = RSSWorker()
        entry = _make_feed_entry()
        entry["link"] = None
        source = _make_source()

        result = worker._extract_entry(entry, source, "https://www.example.com")
        assert result is None

    def test_entry_with_http_absolute_link(self) -> None:
        """Entry with http:// link should not be resolved against base_url."""
        worker = RSSWorker()
        entry = _make_feed_entry(link="http://www.example.com/article/http-link")
        source = _make_source()

        result = worker._extract_entry(entry, source, "https://www.example.com")
        assert result is not None
        assert result.url == "http://www.example.com/article/http-link"

    def test_entry_with_content_unspecified_type(self) -> None:
        """Content with unspecified type (no type key) should still be used."""
        worker = RSSWorker()
        entry = _make_feed_entry()
        # Create content entry without a 'type' key to simulate unspecified type
        entry["content"] = [FeedDict(value="Content with no type attribute")]
        source = _make_source()

        result = worker._extract_entry(entry, source, "https://www.example.com")
        assert result is not None
        assert result.content == "Content with no type attribute"

    def test_entry_with_content_text_plain_type(self) -> None:
        """Content with text/plain type should be extracted correctly."""
        worker = RSSWorker()
        entry = _make_feed_entry()
        entry["content"] = [FeedDict(value="Plain text content", type="text/plain")]
        source = _make_source()

        result = worker._extract_entry(entry, source, "https://www.example.com")
        assert result is not None
        assert result.content == "Plain text content"

    def test_entry_excerpt_from_content_fallback(self) -> None:
        """When no summary, excerpt should fall back to content[:500]."""
        worker = RSSWorker()
        entry = _make_feed_entry(summary="")
        entry["content"] = [FeedDict(value="Fallback content for excerpt", type="text/html")]
        source = _make_source()

        result = worker._extract_entry(entry, source, "https://www.example.com")
        assert result is not None
        assert result.excerpt == "Fallback content for excerpt"

    def test_entry_with_dc_creator_author(self) -> None:
        """Entry with dc_creator should extract author from it."""
        worker = RSSWorker()
        entry = _make_feed_entry(author="")
        entry["dc_creator"] = "DC Author Name"
        source = _make_source()

        result = worker._extract_entry(entry, source, "https://www.example.com")
        assert result is not None
        assert result.author == "DC Author Name"

    def test_entry_with_feed_title_in_metadata(self) -> None:
        """Entry with feed_title should include it in metadata."""
        worker = RSSWorker()
        entry = _make_feed_entry()
        entry["feed_title"] = "My Feed Title"
        source = _make_source()

        result = worker._extract_entry(entry, source, "https://www.example.com")
        assert result is not None
        assert result.metadata["feed_title"] == "My Feed Title"


# ---------------------------------------------------------------------------
# Additional _extract_entry_content tests
# ---------------------------------------------------------------------------


class TestExtractEntryContentAdditional:
    """Additional tests for _extract_entry_content edge cases."""

    def test_content_multiple_entries_first_has_value(self) -> None:
        """When multiple content entries exist, first with value should be used."""
        worker = RSSWorker()
        entry = FeedDict(
            content=[
                FeedDict(value="First content", type="text/html"),
                FeedDict(value="Second content", type="text/html"),
            ],
        )
        result = worker._extract_entry_content(entry)
        assert result == "First content"

    def test_content_first_no_value_second_has_value(self) -> None:
        """When first content entry has no value, second should be used."""
        worker = RSSWorker()
        entry = FeedDict(
            content=[
                FeedDict(value="", type="text/html"),
                FeedDict(value="Second content value", type="text/html"),
            ],
        )
        result = worker._extract_entry_content(entry)
        assert result == "Second content value"

    def test_content_very_long_truncated(self) -> None:
        """Content exceeding MAX_CONTENT_LENGTH should be truncated."""
        worker = RSSWorker()
        long_content = "A" * (RSSWorker.MAX_CONTENT_LENGTH + 1000)
        entry = FeedDict(
            content=[FeedDict(value=long_content, type="text/html")],
        )
        result = worker._extract_entry_content(entry)
        assert result is not None
        assert len(result) == RSSWorker.MAX_CONTENT_LENGTH


# ---------------------------------------------------------------------------
# Additional _strip_html tests
# ---------------------------------------------------------------------------


class TestStripHtmlAdditional:
    """Additional tests for _strip_html edge cases."""

    def test_strip_html_empty_string(self) -> None:
        """Empty string should return empty string."""
        worker = RSSWorker()
        result = worker._strip_html("")
        assert result == ""

    def test_strip_html_no_html(self) -> None:
        """Plain text with no HTML should pass through unchanged."""
        worker = RSSWorker()
        result = worker._strip_html("Just plain text here")
        assert result == "Just plain text here"

    def test_strip_html_complex_entities(self) -> None:
        """HTML entities like &lt; &gt; &quot; should be replaced with space."""
        worker = RSSWorker()
        result = worker._strip_html("A &lt; B &gt; C &quot;quoted&quot;")
        assert "&lt;" not in result
        assert "&gt;" not in result
        assert "&quot;" not in result
        assert "A" in result
        assert "B" in result
        assert "C" in result


# ---------------------------------------------------------------------------
# Additional process_feed tests
# ---------------------------------------------------------------------------


class TestProcessFeedAdditional:
    """Additional tests for RSSWorker.process_feed edge cases."""

    @pytest.mark.asyncio
    async def test_process_feed_non_string_cached_etag_not_passed(self) -> None:
        """Non-string cached etag (e.g. int) should not be passed to fetch_feed."""
        worker = RSSWorker()
        source = _make_source()
        # Store a non-string value as cached etag
        worker._last_fetch_times[f"{source.rss_url}:etag"] = 12345
        worker._last_fetch_times[f"{source.rss_url}:modified"] = "valid-modified"

        feed_data = _make_feed_data()

        with patch.object(
            worker, "fetch_feed", new_callable=AsyncMock, return_value=(feed_data, None)
        ) as mock_fetch:
            await worker.process_feed(source)

            call_kwargs = mock_fetch.call_args.kwargs
            assert call_kwargs.get("etag") is None
            assert call_kwargs.get("last_modified") == "valid-modified"

    @pytest.mark.asyncio
    async def test_process_feed_non_string_cached_last_modified_not_passed(self) -> None:
        """Non-string cached last_modified should not be passed to fetch_feed."""
        worker = RSSWorker()
        source = _make_source()
        worker._last_fetch_times[f"{source.rss_url}:etag"] = "valid-etag"
        worker._last_fetch_times[f"{source.rss_url}:modified"] = 99999

        feed_data = _make_feed_data()

        with patch.object(
            worker, "fetch_feed", new_callable=AsyncMock, return_value=(feed_data, None)
        ) as mock_fetch:
            await worker.process_feed(source)

            call_kwargs = mock_fetch.call_args.kwargs
            assert call_kwargs.get("etag") == "valid-etag"
            assert call_kwargs.get("last_modified") is None


# ---------------------------------------------------------------------------
# Additional fetch_feed tests
# ---------------------------------------------------------------------------


class TestFetchFeedAdditional:
    """Additional tests for RSSWorker.fetch_feed edge cases."""

    @pytest.mark.asyncio
    async def test_fetch_feed_bozo_exception_none(self) -> None:
        """Bozo feed with bozo_exception=None should still return results."""
        worker = RSSWorker()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.headers = {}
        mock_response.content = b"<rss></rss>"
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        with patch.object(worker, "_get_client", return_value=mock_client), patch("app.services.content_fetcher.workers.rss_worker.feedparser") as mock_fp:
            mock_fp.parse.return_value = FeedDict(

                feed=FeedDict(title="Bozo Feed"),

                entries=[],

                bozo=True,

                bozo_exception=None,

            )

            result, error = await worker.fetch_feed("https://example.com/feed.xml")


        assert result is not None
        assert error is None

    @pytest.mark.asyncio
    async def test_fetch_feed_max_retries_exceeded_fallback(self) -> None:
        """When loop completes without returning, should return max_retries_exceeded error."""
        worker = RSSWorker(max_retries=0)
        # With max_retries=0, the range(0) loop body never executes,
        # so we fall through to the final return statement.
        mock_client = AsyncMock()

        with patch.object(worker, "_get_client", return_value=mock_client):
            result, error = await worker.fetch_feed("https://example.com/feed.xml")

        assert result is None
        assert error is not None
        assert error.error_type == "max_retries_exceeded"
        assert error.retryable is False


# ---------------------------------------------------------------------------
# Additional extract_articles tests
# ---------------------------------------------------------------------------


class TestExtractArticlesAdditional:
    """Additional tests for RSSWorker.extract_articles edge cases."""

    def test_entries_without_date_and_since_filter_included(self) -> None:
        """Entries with no published date should be included even when since is set,
        since date comparison only applies when a date is available."""
        worker = RSSWorker()
        entry_no_date = _make_feed_entry(
            title="No Date Article",
            link="https://www.example.com/article/no-date",
            published_parsed=None,
        )
        feed_data = _make_feed_data(entries=[entry_no_date])
        parsed = worker.parse_feed(feed_data)

        source = _make_source()
        since = datetime(2023, 1, 1, tzinfo=UTC)
        articles = worker.extract_articles(parsed, source, since=since)

        assert len(articles) == 1
        assert articles[0].title == "No Date Article"

    def test_article_with_none_url_after_extraction_skipped(self) -> None:
        """Article where _extract_entry returns ArticleData with url=None should be skipped."""
        worker = RSSWorker()
        # Create an entry that has a link but results in an ArticleData with url=None
        # This is tricky since _extract_entry always sets url from link.
        # We need to mock _extract_entry to return an ArticleData with url=None.
        entry = _make_feed_entry()
        feed_data = _make_feed_data(entries=[entry])
        parsed = worker.parse_feed(feed_data)

        source = _make_source()

        article_with_none_url = ArticleData(
            title="No URL",
            url=None,  # type: ignore[arg-type]
            content=None,
            excerpt=None,
            author=None,
            published_at=None,
            source_id=source.id,
            domain_id=source.domain_id,
            metadata={"source_type": "rss"},
        )

        with patch.object(worker, "_extract_entry", return_value=article_with_none_url):
            articles = worker.extract_articles(parsed, source)

        assert len(articles) == 0


class TestRSSWorkerCoverageGaps:
    """Cover entry extraction exception and date parsing fallback."""

    def test_extract_articles_entry_extraction_raises(self) -> None:
        """extract_articles catches exception from _extract_entry (lines 316-318)."""
        from unittest.mock import patch
        worker = RSSWorker()
        entry = _make_feed_entry()
        feed_data = _make_feed_data(entries=[entry])
        parsed = worker.parse_feed(feed_data)
        source = _make_source()

        # Force _extract_entry to raise for the first entry
        with patch.object(worker, "_extract_entry", side_effect=RuntimeError("extract boom")):
            articles = worker.extract_articles(parsed, source)
        # Exception is caught, entry skipped → empty list
        assert articles == []

    def test_parse_entry_date_updated_parsed_invalid(self) -> None:
        """_parse_entry_date falls back when updated_parsed is invalid (lines 543-544)."""
        worker = RSSWorker()
        entry = FeedDict()
        entry["published_parsed"] = None
        # invalid tuple: too short to unpack into datetime args
        entry["updated_parsed"] = (2024, 1)
        entry["id"] = "x"

        result = worker._parse_entry_date(entry)
        # Both parse attempts fail → returns None
        assert result is None


# ---------------------------------------------------------------------------
# A14: _last_fetch_times 容量上限
# ---------------------------------------------------------------------------


class TestLastFetchTimesBounded:
    """A14: _last_fetch_times 只增不减 → 加容量上限（超限删最旧）。"""

    def test_remember_fetch_info_evicts_oldest_when_full(self) -> None:
        worker = RSSWorker()
        worker.MAX_TRACKED_FEED_KEYS = 3

        worker._remember_fetch_info("a:etag", "1")
        worker._remember_fetch_info("b:etag", "2")
        worker._remember_fetch_info("c:etag", "3")
        # 已满，再写入新键应淘汰最旧的 a
        worker._remember_fetch_info("d:etag", "4")

        assert len(worker._last_fetch_times) == 3
        assert "a:etag" not in worker._last_fetch_times
        assert worker._last_fetch_times["d:etag"] == "4"

    def test_remember_fetch_info_overwrites_existing_without_eviction(self) -> None:
        worker = RSSWorker()
        worker.MAX_TRACKED_FEED_KEYS = 2

        worker._remember_fetch_info("a:etag", "1")
        worker._remember_fetch_info("b:etag", "2")
        # 覆盖已有键不应触发淘汰
        worker._remember_fetch_info("a:etag", "1-updated")

        assert len(worker._last_fetch_times) == 2
        assert worker._last_fetch_times["a:etag"] == "1-updated"
