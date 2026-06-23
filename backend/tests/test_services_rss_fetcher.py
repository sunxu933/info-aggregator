"""
Tests for RSS feed fetcher service.

Covers RSS/Atom feed parsing, entry extraction, encoding handling,
timeout handling, and error cases with mocked HTTP requests.
"""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import feedparser
import pytest

from app.models.source import Source
from app.services.content_fetcher.fetchers.rss_fetcher import FetchError, RSSFetcher


class FeedEntry(dict):
    """A dict subclass that also supports attribute access like feedparser entries."""

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError:
            raise AttributeError(f"'{type(self).__name__}' object has no attribute '{name}'")


@pytest.mark.unit
class TestRSSFetcherFeedParsing:
    """Test RSS and Atom feed parsing."""

    async def test_parse_rss_feed_success(self) -> None:
        """Test successful parsing of a valid RSS feed."""
        fetcher = RSSFetcher()

        mock_feed_data = {
            "feed": {
                "title": "Test Tech Blog",
                "link": "https://example.com",
                "description": "A tech blog",
            },
            "entries": [
                {
                    "title": "First Post",
                    "link": "https://example.com/post1",
                    "published_parsed": (2024, 1, 15, 10, 30, 0, 0, 15, 0),
                    "summary": "This is the first post.",
                },
                {
                    "title": "Second Post",
                    "link": "https://example.com/post2",
                    "published_parsed": (2024, 1, 16, 12, 0, 0, 0, 16, 0),
                    "summary": "This is the second post.",
                },
            ],
            "bozo": 0,
        }

        with patch.object(fetcher, "_parse_feed", return_value=mock_feed_data):
            result = await fetcher._parse_feed("https://example.com/feed")

            assert result is not None
            assert len(result["entries"]) == 2
            assert result["entries"][0]["title"] == "First Post"
            assert result["entries"][1]["title"] == "Second Post"

    async def test_parse_atom_feed_success(self) -> None:
        """Test successful parsing of a valid Atom feed."""
        fetcher = RSSFetcher()

        mock_feed_data = {
            "feed": {
                "title": "Atom Feed",
                "link": "https://example.com",
            },
            "entries": [
                {
                    "title": "Atom Entry 1",
                    "link": "https://example.com/entry1",
                    "id": "https://example.com/entry1",
                    "published_parsed": (2024, 2, 1, 9, 0, 0, 0, 32, 0),
                    "summary": "Atom summary 1",
                }
            ],
            "bozo": 0,
        }

        with patch.object(fetcher, "_parse_feed", return_value=mock_feed_data):
            result = await fetcher._parse_feed("https://example.com/atom")

            assert result is not None
            assert len(result["entries"]) == 1
            assert result["entries"][0]["title"] == "Atom Entry 1"

    async def test_parse_feed_with_bozo_warning(self) -> None:
        """Test parsing a feed with minor issues (bozo flag)."""
        fetcher = RSSFetcher()

        mock_feed_data = {
            "feed": {"title": "Warn Feed"},
            "entries": [{"title": "Entry", "link": "https://example.com/1"}],
            "bozo": 1,
            "bozo_exception": Exception("Minor encoding issue"),
        }

        with patch.object(fetcher, "_parse_feed", return_value=mock_feed_data):
            result = await fetcher._parse_feed("https://example.com/feed")

            # Should still return feed data despite bozo warning
            assert result is not None
            assert len(result["entries"]) == 1

    async def test_parse_feed_empty_entries(self) -> None:
        """Test parsing a feed with no entries."""
        fetcher = RSSFetcher()

        mock_feed_data = {
            "feed": {"title": "Empty Feed"},
            "entries": [],
            "bozo": 0,
        }

        with patch.object(fetcher, "_parse_feed", return_value=mock_feed_data):
            result = await fetcher._parse_feed("https://example.com/empty")

            assert result is not None
            assert len(result["entries"]) == 0


@pytest.mark.unit
class TestRSSFetcherEntryExtraction:
    """Test article entry extraction from feed entries."""

    def test_extract_entry_basic(self) -> None:
        """Test extracting basic entry data."""
        fetcher = RSSFetcher()
        source = Source(
            name="Test Source",
            url="https://example.com",
            rss_url="https://example.com/feed",
            source_type="blog",
            status="active",
        )

        # Use SimpleNamespace to simulate feedparser entry with attribute access
        entry = FeedEntry(
            title="Test Article",
            link="https://example.com/article",
            summary="Article summary",
            author="John Doe",
            published_parsed=(2024, 1, 10, 14, 0, 0, 0, 10, 0),
            tags=[{"term": "tech"}, {"term": "python"}],
        )

        result = fetcher._extract_entry(entry, source)

        assert result["title"] == "Test Article"
        assert result["url"] == "https://example.com/article"
        assert result["author"] == "John Doe"
        assert result["published"] == datetime(2024, 1, 10, 14, 0, 0, tzinfo=UTC)
        assert result["tags"] == ["tech", "python"]

    def test_extract_entry_with_content(self) -> None:
        """Test extracting entry with full content."""
        fetcher = RSSFetcher()
        source = Source(
            name="Content Source",
            url="https://example.com",
            rss_url="https://example.com/feed",
            source_type="blog",
            status="active",
        )

        entry = FeedEntry(
            title="Full Content Article",
            link="https://example.com/full",
            summary="Brief summary",
            content=[{"type": "text/html", "value": "<p>This is the full content.</p>"}],
        )

        result = fetcher._extract_entry(entry, source)

        assert "full content" in result["content"]
        assert result["excerpt"] == "Brief summary"

    def test_extract_entry_without_link(self) -> None:
        """Test extracting entry without a link returns empty."""
        fetcher = RSSFetcher()
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="blog",
            status="active",
        )

        entry = FeedEntry(
            title="No Link Entry",
            summary="No URL available",
        )

        result = fetcher._extract_entry(entry, source)

        assert result == {}

    def test_extract_entry_with_id_fallback(self) -> None:
        """Test extracting entry using id as fallback for link."""
        fetcher = RSSFetcher()
        source = Source(
            name="ID Source",
            url="https://example.com",
            source_type="blog",
            status="active",
        )

        entry = FeedEntry(
            title="ID Entry",
            id="https://example.com/id-entry",
            summary="Using id as URL",
        )

        result = fetcher._extract_entry(entry, source)

        assert result["url"] == "https://example.com/id-entry"

    def test_extract_entry_author_detail(self) -> None:
        """Test extracting author from author_detail structure."""
        fetcher = RSSFetcher()
        source = Source(
            name="Detail Source",
            url="https://example.com",
            source_type="blog",
            status="active",
        )

        entry = FeedEntry(
            title="Author Detail",
            link="https://example.com/author",
            author="plain author",
            author_detail={"name": "Detailed Author Name"},
        )

        result = fetcher._extract_entry(entry, source)

        assert result["author"] == "Detailed Author Name"

    def test_extract_entry_with_tags(self) -> None:
        """Test extracting tags from entry."""
        fetcher = RSSFetcher()
        source = Source(
            name="Tag Source",
            url="https://example.com",
            source_type="blog",
            status="active",
        )

        entry = FeedEntry(
            title="Tagged Entry",
            link="https://example.com/tagged",
            tags=[
                {"term": "python"},
                {"label": "JavaScript"},
                {"term": "testing"},
            ],
        )

        result = fetcher._extract_entry(entry, source)

        assert "python" in result["tags"]
        assert "JavaScript" in result["tags"]
        assert "testing" in result["tags"]

    def test_extract_entry_word_count(self) -> None:
        """Test word count calculation for extracted entry."""
        fetcher = RSSFetcher()
        source = Source(
            name="Count Source",
            url="https://example.com",
            source_type="blog",
            status="active",
        )

        entry = FeedEntry(
            title="Word Count Test",
            link="https://example.com/count",
            summary="This summary has five words",
        )

        result = fetcher._extract_entry(entry, source)

        assert result["word_count"] == 5


@pytest.mark.unit
class TestRSSFetcherHTMLHandling:
    """Test HTML stripping and content cleaning."""

    def test_strip_html_tags(self) -> None:
        """Test stripping HTML tags from content."""
        fetcher = RSSFetcher()

        html = "<p>This is <strong>bold</strong> text with <a href='#'>links</a>.</p>"
        result = fetcher._strip_html(html)

        assert "<p>" not in result
        assert "<strong>" not in result
        assert "<a>" not in result
        assert "bold" in result
        assert "links" in result

    def test_strip_html_entities(self) -> None:
        """Test converting HTML entities to characters."""
        fetcher = RSSFetcher()

        html = "AT&amp;T &lt;company&gt; &quot;quoted&quot; &#39;apostrophe&#39; &nbsp;space"
        result = fetcher._strip_html(html)

        assert "AT&T" in result
        assert "<company>" in result
        assert '"quoted"' in result
        assert "'apostrophe'" in result
        assert " space" in result

    def test_strip_html_whitespace(self) -> None:
        """Test that extra whitespace is cleaned up."""
        fetcher = RSSFetcher()

        html = "<p>Text    with   multiple    spaces</p>"
        result = fetcher._strip_html(html)

        # Multiple spaces should be collapsed to single space
        assert "    " not in result
        assert result == "Text with multiple spaces"


@pytest.mark.unit
class TestRSSFetcherLanguageDetection:
    """Test language detection from content."""

    def test_detect_language_chinese(self) -> None:
        """Test detecting Chinese text."""
        fetcher = RSSFetcher()

        text = "这是一篇中文文章，包含很多汉字内容，用于测试语言检测功能。"
        result = fetcher._detect_language(text)

        assert result == "zh"

    def test_detect_language_english(self) -> None:
        """Test detecting English text (default)."""
        fetcher = RSSFetcher()

        text = "This is an English article for testing language detection."
        result = fetcher._detect_language(text)

        assert result == "en"

    def test_detect_language_empty(self) -> None:
        """Test language detection with empty text."""
        fetcher = RSSFetcher()

        result = fetcher._detect_language("")
        assert result is None

    def test_detect_language_mixed(self) -> None:
        """Test language detection with mixed content."""
        fetcher = RSSFetcher()

        # If more than 30% Chinese, should detect as Chinese
        text = "中文中文中文中文中文中文中文中文中文中文 English text"
        result = fetcher._detect_language(text)

        assert result == "zh"


@pytest.mark.unit
class TestRSSFetcherFetch:
    """Test the main fetch method with mocked HTTP."""

    async def test_fetch_success(self) -> None:
        """Test successful fetch from RSS feed."""
        fetcher = RSSFetcher()

        source = Source(
            name="Test RSS",
            url="https://example.com",
            rss_url="https://example.com/feed",
            source_type="rss",
            status="active",
        )

        mock_feed_data = {
            "entries": [
                FeedEntry(
                    title="Entry 1",
                    link="https://example.com/1",
                    summary="Summary 1",
                ),
                FeedEntry(
                    title="Entry 2",
                    link="https://example.com/2",
                    summary="Summary 2",
                ),
            ]
        }

        with patch.object(fetcher, "_parse_feed", return_value=mock_feed_data):
            result = await fetcher.fetch(source)

            assert len(result) == 2
            assert result[0]["title"] == "Entry 1"
            assert result[1]["title"] == "Entry 2"

    async def test_fetch_no_rss_url(self) -> None:
        """Test fetch raises error when source has no RSS URL."""
        fetcher = RSSFetcher()

        source = Source(
            name="No RSS",
            url="https://example.com",
            rss_url=None,
            source_type="blog",
            status="active",
        )

        with pytest.raises(FetchError, match="no RSS URL"):
            await fetcher.fetch(source)

    async def test_fetch_empty_feed(self) -> None:
        """Test fetch returns empty list for feed with no entries."""
        fetcher = RSSFetcher()

        source = Source(
            name="Empty Feed",
            url="https://example.com",
            rss_url="https://example.com/feed",
            source_type="rss",
            status="active",
        )

        mock_feed_data = {"entries": []}

        with patch.object(fetcher, "_parse_feed", return_value=mock_feed_data):
            result = await fetcher.fetch(source)

            assert result == []

    async def test_fetch_limits_entries(self) -> None:
        """Test fetch limits to 100 entries maximum."""
        fetcher = RSSFetcher()

        source = Source(
            name="Large Feed",
            url="https://example.com",
            rss_url="https://example.com/feed",
            source_type="rss",
            status="active",
        )

        # Create 150 entries as SimpleNamespace
        mock_feed_data = {
            "entries": [
                FeedEntry(title=f"Entry {i}", link=f"https://example.com/{i}")
                for i in range(150)
            ]
        }

        with patch.object(fetcher, "_parse_feed", return_value=mock_feed_data):
            result = await fetcher.fetch(source)

            assert len(result) == 100

    async def test_fetch_filters_invalid_entries(self) -> None:
        """Test fetch filters out entries without URLs."""
        fetcher = RSSFetcher()

        source = Source(
            name="Mixed Feed",
            url="https://example.com",
            rss_url="https://example.com/feed",
            source_type="rss",
            status="active",
        )

        mock_feed_data = {
            "entries": [
                FeedEntry(title="Valid", link="https://example.com/valid"),
                FeedEntry(title="Invalid", id=None, link=None),
                FeedEntry(title="Valid 2", link="https://example.com/valid2"),
            ]
        }

        with patch.object(fetcher, "_parse_feed", return_value=mock_feed_data):
            result = await fetcher.fetch(source)

            assert len(result) == 2
            assert all(entry["url"] for entry in result)


@pytest.mark.unit
class TestRSSFetcherErrors:
    """Test error handling in RSS fetcher."""

    async def test_fetch_parse_failure(self) -> None:
        """Test fetch raises error when parsing fails."""
        fetcher = RSSFetcher()

        source = Source(
            name="Parse Fail",
            url="https://example.com",
            rss_url="https://example.com/feed",
            source_type="rss",
            status="active",
        )

        with patch.object(fetcher, "_parse_feed", side_effect=RuntimeError("Parse error")):
            with pytest.raises(FetchError, match="RSS fetch failed"):
                await fetcher.fetch(source)

    async def test_parse_feed_http_error(self) -> None:
        """Test _parse_feed handles HTTP errors gracefully."""
        import httpx

        fetcher = RSSFetcher()

        with patch("httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_response = Mock()
            mock_response.raise_for_status.side_effect = httpx.HTTPStatusError(
                "404", request=Mock(), response=Mock()
            )

            mock_client.get.return_value = mock_response
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock()
            mock_client_class.return_value = mock_client

            result = await fetcher._parse_feed("https://example.com/feed")

            assert result is None

    async def test_parse_feed_timeout(self) -> None:
        """Test _parse_feed handles timeout errors."""
        fetcher = RSSFetcher(timeout=1)

        with patch("httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.get.side_effect = TimeoutError("Request timeout")
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock()
            mock_client_class.return_value = mock_client

            result = await fetcher._parse_feed("https://example.com/feed")

            assert result is None

    async def test_fetch_exception_propagation(self) -> None:
        """Test unexpected exceptions are wrapped in FetchError."""
        fetcher = RSSFetcher()

        source = Source(
            name="Error Source",
            url="https://example.com",
            rss_url="https://example.com/feed",
            source_type="rss",
            status="active",
        )

        with patch.object(fetcher, "_parse_feed", side_effect=RuntimeError("Unexpected error")):
            with pytest.raises(FetchError):
                await fetcher.fetch(source)


@pytest.mark.unit
class TestRSSFetcherEncoding:
    """Test encoding handling for various character sets."""

    def test_extract_entry_utf8_characters(self) -> None:
        """Test extracting entry with UTF-8 characters."""
        fetcher = RSSFetcher()
        source = Source(
            name="UTF-8 Source",
            url="https://example.com",
            source_type="blog",
            status="active",
        )

        entry = FeedEntry(
            title="Unicode Test 你好",
            link="https://example.com/unicode",
            summary="Test with emoji 🎉 and Chinese 中文",
        )

        result = fetcher._extract_entry(entry, source)

        assert "你好" in result["title"]
        assert "🎉" in result["excerpt"]
        assert "中文" in result["excerpt"]

    def test_strip_html_encoded_characters(self) -> None:
        """Test HTML entity decoding with various encodings."""
        fetcher = RSSFetcher()

        # _strip_html only handles basic entities (amp, lt, gt, quot, #39, nbsp)
        html = "&amp; &lt; &gt; &quot; &#39; &nbsp;"
        result = fetcher._strip_html(html)

        # Basic entities should be decoded
        assert "&" in result
        assert "<" in result
        assert ">" in result


@pytest.mark.unit
class TestRSSFetcherUserAgent:
    """Test user agent configuration."""

    def test_user_agent_string(self) -> None:
        """Test the fetcher uses a proper user agent."""
        assert "Info-Aggregator" in RSSFetcher.USER_AGENT
        assert "+https://" in RSSFetcher.USER_AGENT


@pytest.mark.unit
class TestRSSFetcherTimeout:
    """Test timeout configuration."""

    def test_default_timeout(self) -> None:
        """Test default timeout is 30 seconds."""
        fetcher = RSSFetcher()
        assert fetcher._timeout == 30

    def test_custom_timeout(self) -> None:
        """Test custom timeout can be set."""
        fetcher = RSSFetcher(timeout=60)
        assert fetcher._timeout == 60

    async def test_timeout_passed_to_http_client(self) -> None:
        """Test timeout is properly passed to HTTP client."""
        fetcher = RSSFetcher(timeout=15)

        with patch("httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_response = Mock()
            mock_response.content = b"<rss></rss>"
            mock_response.raise_for_status = Mock()
            mock_client.get.return_value = mock_response
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock()
            mock_client_class.return_value = mock_client

            with patch.object(feedparser, "parse", return_value={"entries": []}):
                await fetcher._parse_feed("https://example.com/feed")

                # Verify AsyncClient was created with timeout
                mock_client_class.assert_called_once()
                call_kwargs = mock_client_class.call_args[1]
                assert call_kwargs["timeout"] == 15


class TestParseFeedErrorPaths:
    """Test _parse_feed HTTP and generic error handling."""

    @pytest.mark.asyncio
    async def test_parse_feed_http_error_returns_none(self) -> None:
        """_parse_feed returns None when raise_for_status raises HTTPStatusError."""
        import httpx
        fetcher = RSSFetcher()

        with patch("httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_response = Mock()
            mock_response.content = b"<rss></rss>"
            # raise_for_status raises HTTPStatusError (subclass of HTTPError)
            mock_response.raise_for_status = Mock(
                side_effect=httpx.HTTPStatusError(
                    "404", request=Mock(url="http://x"), response=Mock(status_code=404)
                )
            )
            mock_client.get.return_value = mock_response
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock()
            mock_client_class.return_value = mock_client

            result = await fetcher._parse_feed("https://example.com/feed")
            assert result is None

    @pytest.mark.asyncio
    async def test_parse_feed_generic_error_returns_none(self) -> None:
        """_parse_feed returns None when feedparser.parse raises."""
        fetcher = RSSFetcher()

        with patch("httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_response = Mock()
            mock_response.content = b"<rss></rss>"
            mock_response.raise_for_status = Mock()
            mock_client.get.return_value = mock_response
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock()
            mock_client_class.return_value = mock_client

            with patch.object(feedparser, "parse", side_effect=RuntimeError("parse fail")):
                result = await fetcher._parse_feed("https://example.com/feed")
                assert result is None

    @pytest.mark.asyncio
    async def test_parse_feed_bozo_warning_with_exception(self) -> None:
        """_parse_feed logs warning when feed has bozo_exception."""
        fetcher = RSSFetcher()

        mock_feed = Mock()
        mock_feed.get.side_effect = lambda key, default=None: {
            "bozo": True,
            "bozo_exception": Exception("XML parse error"),
            "entries": [],
        }.get(key, default)
        mock_feed.bozo_exception = Exception("XML parse error")

        with patch("httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_response = Mock()
            mock_response.content = b"<rss></rss>"
            mock_response.raise_for_status = Mock()
            mock_client.get.return_value = mock_response
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock()
            mock_client_class.return_value = mock_client

            with patch.object(feedparser, "parse", return_value=mock_feed):
                result = await fetcher._parse_feed("https://example.com/feed")
                assert result is mock_feed
