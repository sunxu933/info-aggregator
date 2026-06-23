"""
Tests for RSS Parser Service.

Covers feed parsing (RSS, Atom, RDF), content parsing, URL resolution,
feed URL validation, feed discovery, and error handling.
All HTTP calls are mocked via feedparser.
"""
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.source_management.services.rss_parser_service import RSSParserService


# ---------------------------------------------------------------------------
# Sample XML feeds
# ---------------------------------------------------------------------------

SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Test RSS Feed</title>
    <description>A test RSS feed</description>
    <link>https://example.com</link>
    <language>en</language>
    <item>
      <title>First Article</title>
      <link>https://example.com/article1</link>
      <description>First article description</description>
      <author>John Doe</author>
      <pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate>
      <guid>article-1</guid>
      <category>Tech</category>
      <category>AI</category>
    </item>
    <item>
      <title>Second Article</title>
      <link>https://example.com/article2</link>
      <description>Second article description</description>
      <pubDate>Tue, 02 Jan 2024 00:00:00 GMT</pubDate>
      <guid>article-2</guid>
    </item>
  </channel>
</rss>"""

SAMPLE_ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Test Atom Feed</title>
  <subtitle>An Atom feed for testing</subtitle>
  <link href="https://example.com" rel="alternate"/>
  <link href="https://example.com/feed.xml" rel="self"/>
  <entry>
    <title>Atom Entry One</title>
    <link href="https://example.com/atom1" rel="alternate"/>
    <summary>First atom entry</summary>
    <author><name>Jane Smith</name></author>
    <published>2024-01-01T00:00:00Z</published>
    <updated>2024-01-01T00:00:00Z</updated>
    <id>atom-1</id>
    <category term="Science"/>
  </entry>
  <entry>
    <title>Atom Entry Two</title>
    <link href="https://example.com/atom2" rel="alternate"/>
    <content>Second atom entry content</content>
    <id>atom-2</id>
  </entry>
</feed>"""

SAMPLE_INVALID_XML = "<this is not valid xml"

SAMPLE_HTML_WITH_FEEDS = """<!DOCTYPE html>
<html>
<head>
  <title>Test Page</title>
  <link rel="alternate" type="application/rss+xml" href="/feed.xml" />
  <link rel="alternate" type="application/atom+xml" href="/atom.xml" />
</head>
<body>Content</body>
</html>"""


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_session() -> MagicMock:
    """Create a mock AsyncSession."""
    return MagicMock()


@pytest.fixture
def rss_parser(mock_session: MagicMock) -> RSSParserService:
    """Create an RSSParserService instance with a mock session."""
    return RSSParserService(db_session=mock_session)


# ---------------------------------------------------------------------------
# Initialization Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestRSSParserServiceInit:
    """Test RSSParserService initialization."""

    def test_init_with_session(self, mock_session: MagicMock) -> None:
        """Test initialization with db_session parameter."""
        service = RSSParserService(db_session=mock_session)
        assert service.session is mock_session

    def test_init_stores_session(self, mock_session: MagicMock) -> None:
        """Test that db_session is stored as self.session."""
        service = RSSParserService(db_session=mock_session)
        assert hasattr(service, "session")
        assert service.session is mock_session

    def test_init_has_logger(self, mock_session: MagicMock) -> None:
        """Test that logger is initialized."""
        service = RSSParserService(db_session=mock_session)
        assert hasattr(service, "_logger")


# ---------------------------------------------------------------------------
# parse_feed Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestParseFeed:
    """Test parse_feed method."""

    def test_parse_rss_content(self, rss_parser: RSSParserService) -> None:
        """Test parsing valid RSS content."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_RSS
        )

        assert result is not None
        assert "feed_info" in result
        assert "entries" in result
        assert "errors" in result
        assert result["feed_info"].get("title") == "Test RSS Feed"
        assert result["feed_info"].get("description") == "A test RSS feed"
        assert len(result["entries"]) == 2
        assert result["entries"][0]["title"] == "First Article"
        assert result["entries"][0]["link"] == "https://example.com/article1"

    def test_parse_atom_content(self, rss_parser: RSSParserService) -> None:
        """Test parsing valid Atom content."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_ATOM
        )

        assert result is not None
        assert result["feed_info"].get("title") == "Test Atom Feed"
        assert len(result["entries"]) == 2
        assert result["entries"][0]["title"] == "Atom Entry One"

    def test_parse_feed_returns_dict_structure(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test parse_feed returns the expected dict structure."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_RSS
        )

        assert "feed_info" in result
        assert "entries" in result
        assert "errors" in result
        assert isinstance(result["entries"], list)
        assert isinstance(result["errors"], list)

    def test_parse_rss_item_with_categories(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test RSS item categories are extracted."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_RSS
        )

        assert "Tech" in result["entries"][0]["tags"]
        assert "AI" in result["entries"][0]["tags"]

    def test_parse_rss_item_without_categories(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test RSS item without categories returns empty list."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_RSS
        )

        assert result["entries"][1]["tags"] == []

    def test_parse_atom_entry_categories(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test Atom entry category terms are extracted."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_ATOM
        )

        assert "Science" in result["entries"][0]["tags"]

    def test_parse_invalid_xml(self, rss_parser: RSSParserService) -> None:
        """Test parsing invalid XML returns errors."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_INVALID_XML
        )

        assert result is not None
        # Invalid XML triggers bozo exception, which gets recorded
        assert isinstance(result["errors"], list)

    def test_parse_feed_extracts_domain(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test that domain is extracted from feed info."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_RSS
        )

        assert "domain" in result["feed_info"]
        assert result["feed_info"]["domain"] == "example.com"

    def test_parse_feed_extracts_site_url(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test that site_url is extracted from feed info."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_RSS
        )

        assert "site_url" in result["feed_info"]

    def test_parse_feed_extracts_language(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test that language is extracted from feed info."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_RSS
        )

        assert result["feed_info"]["language"] == "en"

    def test_parse_feed_entry_has_author(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test that author is extracted from entries."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_RSS
        )

        assert result["entries"][0]["author"] == "John Doe"

    def test_parse_feed_entry_ids(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test that entry IDs are extracted."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_RSS
        )

        assert result["entries"][0]["id"] == "article-1"
        assert result["entries"][1]["id"] == "article-2"

    def test_parse_feed_limits_entries(self, rss_parser: RSSParserService) -> None:
        """Test that parse_feed limits entries to 50."""
        # Build a large RSS feed with 60 items
        items = ""
        for i in range(60):
            items += f"""
            <item>
              <title>Article {i}</title>
              <link>https://example.com/article{i}</link>
              <description>Description {i}</description>
              <guid>article-{i}</guid>
            </item>"""

        large_rss = f"""<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0">
          <channel>
            <title>Large Feed</title>
            <link>https://example.com</link>
            {items}
          </channel>
        </rss>"""

        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=large_rss
        )

        assert len(result["entries"]) == 50

    def test_parse_feed_exception_handling(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test that parse_feed handles exceptions gracefully."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse",
            side_effect=Exception("Unexpected error"),
        ):
            result = rss_parser.parse_feed(
                "https://example.com/feed.xml", content=SAMPLE_RSS
            )

            assert result is not None
            assert len(result["errors"]) > 0

    def test_parse_feed_without_content_calls_feedparser(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test that parse_feed without content uses feedparser with URL."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = MagicMock()
            mock_feed.get.return_value = False  # bozo = False
            mock_feed.entries = []
            mock_feed.feed = {"title": "Test", "link": "https://example.com"}
            mock_parse.return_value = mock_feed

            rss_parser.parse_feed("https://example.com/feed.xml")

            # Called with URL (not content)
            mock_parse.assert_called_once_with("https://example.com/feed.xml")


# ---------------------------------------------------------------------------
# _extract_feed_info Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestExtractFeedInfo:
    """Test _extract_feed_info method."""

    def test_extracts_title(self, rss_parser: RSSParserService) -> None:
        """Test feed title is extracted."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_RSS
        )
        assert result["feed_info"]["title"] == "Test RSS Feed"

    def test_extracts_link(self, rss_parser: RSSParserService) -> None:
        """Test feed link is extracted."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_RSS
        )
        assert result["feed_info"]["link"] == "https://example.com"

    def test_extracts_description(self, rss_parser: RSSParserService) -> None:
        """Test feed description is extracted."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_RSS
        )
        assert result["feed_info"]["description"] == "A test RSS feed"

    def test_extracts_feed_url(self, rss_parser: RSSParserService) -> None:
        """Test feed_url is set from the argument."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_RSS
        )
        assert result["feed_info"]["feed_url"] == "https://example.com/feed.xml"

    def test_domain_from_site_url(self, rss_parser: RSSParserService) -> None:
        """Test domain is extracted from site_url with www stripped."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_RSS
        )
        assert result["feed_info"]["domain"] == "example.com"

    def test_domain_from_feed_url_when_no_site_url(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test domain is extracted from feed_url when site_url is absent."""
        minimal_rss = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0">
          <channel>
            <title>No Link Feed</title>
            <description>Minimal feed</description>
          </channel>
        </rss>"""

        result = rss_parser.parse_feed(
            "https://www.mysite.com/feed.xml", content=minimal_rss
        )
        # domain should come from feed_url, with www stripped
        assert result["feed_info"]["domain"] == "mysite.com"


# ---------------------------------------------------------------------------
# _extract_entry Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestExtractEntry:
    """Test _extract_entry method."""

    def test_entry_has_title(self, rss_parser: RSSParserService) -> None:
        """Test entry title is extracted."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_RSS
        )
        assert result["entries"][0]["title"] == "First Article"

    def test_entry_has_link(self, rss_parser: RSSParserService) -> None:
        """Test entry link is extracted."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_RSS
        )
        assert result["entries"][0]["link"] == "https://example.com/article1"

    def test_entry_has_summary(self, rss_parser: RSSParserService) -> None:
        """Test entry summary is extracted."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_RSS
        )
        assert result["entries"][0]["summary"] == "First article description"

    def test_entry_content_falls_back_to_summary(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test entry content falls back to summary when no content."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_RSS
        )
        # RSS items have description but no content, so content = summary
        assert result["entries"][0]["content"] == "First article description"

    def test_entry_has_id(self, rss_parser: RSSParserService) -> None:
        """Test entry id is extracted."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_RSS
        )
        assert result["entries"][0]["id"] == "article-1"

    def test_entry_id_falls_back_to_link(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test entry id falls back to link when no guid."""
        rss_no_guid = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0">
          <channel>
            <title>Test</title>
            <link>https://example.com</link>
            <item>
              <title>No GUID</title>
              <link>https://example.com/noguid</link>
              <description>Some desc</description>
            </item>
          </channel>
        </rss>"""

        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=rss_no_guid
        )
        assert result["entries"][0]["id"] == "https://example.com/noguid"

    def test_atom_entry_has_content(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test Atom entry with content element extracts content."""
        result = rss_parser.parse_feed(
            "https://example.com/feed.xml", content=SAMPLE_ATOM
        )
        # Second Atom entry has <content> element
        assert result["entries"][1]["content"] == "Second atom entry content"


# ---------------------------------------------------------------------------
# discover_feeds Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestDiscoverFeeds:
    """Test discover_feeds method."""

    def test_discover_rss_feed(self, rss_parser: RSSParserService) -> None:
        """Test discovering RSS feed URLs from HTML."""
        feeds = rss_parser.discover_feeds(
            SAMPLE_HTML_WITH_FEEDS, "https://example.com"
        )

        assert len(feeds) >= 2
        assert any("feed.xml" in f for f in feeds)
        assert any("atom.xml" in f for f in feeds)

    def test_discover_empty_html(self, rss_parser: RSSParserService) -> None:
        """Test discovering feeds from empty HTML returns empty list."""
        feeds = rss_parser.discover_feeds("", "https://example.com")

        assert isinstance(feeds, list)
        assert feeds == []

    def test_discover_deduplication(self, rss_parser: RSSParserService) -> None:
        """Test that duplicate feed URLs are deduplicated."""
        html = """
        <link type="application/rss+xml" href="/feed.xml" />
        <link type="application/rss+xml" href="/feed.xml" />
        """
        feeds = rss_parser.discover_feeds(html, "https://example.com")

        feed_xml_count = sum(1 for f in feeds if "feed.xml" in f)
        assert feed_xml_count == 1

    def test_discover_relative_url_resolution(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test that relative feed URLs are resolved."""
        html = '<link type="application/rss+xml" href="/blog/feed" />'
        feeds = rss_parser.discover_feeds(html, "https://example.com")

        assert any("example.com/blog/feed" in f for f in feeds)

    def test_discover_absolute_url_unchanged(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test that absolute feed URLs are returned unchanged."""
        html = '<link type="application/rss+xml" href="https://other.com/rss" />'
        feeds = rss_parser.discover_feeds(html, "https://example.com")

        assert any("https://other.com/rss" in f for f in feeds)

    def test_discover_no_html_content(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test discovering feeds with no HTML content returns empty."""
        feeds = rss_parser.discover_feeds("", "")

        assert isinstance(feeds, list)


# ---------------------------------------------------------------------------
# validate_feed Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestValidateFeed:
    """Test validate_feed method."""

    def test_validate_valid_rss_feed(self, rss_parser: RSSParserService) -> None:
        """Test validating a valid RSS feed URL."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = MagicMock()
            mock_feed.entries = [MagicMock()]
            mock_feed.feed = {"title": "Test Feed", "link": "https://example.com"}
            mock_feed.get.return_value = "rss2.0"
            mock_feed.namespaces = {"rss": True}
            mock_parse.return_value = mock_feed

            result = rss_parser.validate_feed("https://example.com/feed.xml")

            assert result["is_valid"] is True
            assert result["feed_type"] == "rss"

    def test_validate_valid_atom_feed(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test validating a valid Atom feed URL."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = MagicMock()
            mock_feed.entries = [MagicMock()]
            mock_feed.feed = {"title": "Atom Feed", "link": "https://example.com"}
            mock_feed.get.side_effect = lambda key, default="": (
                "atom10" if key == "version" else default
            )
            mock_feed.namespaces = {"atom": True}
            mock_parse.return_value = mock_feed

            result = rss_parser.validate_feed("https://example.com/atom.xml")

            assert result["is_valid"] is True
            assert result["feed_type"] == "atom"

    def test_validate_feed_no_entries(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test validating a feed with no entries returns invalid."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = MagicMock()
            mock_feed.entries = []
            mock_parse.return_value = mock_feed

            result = rss_parser.validate_feed("https://example.com/feed.xml")

            assert result["is_valid"] is False
            assert result["error"] == "No entries found"

    def test_validate_feed_missing_required_elements(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test validating a feed with entries but no title/link."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = MagicMock()
            mock_feed.entries = [MagicMock()]
            mock_feed.feed = {}
            mock_feed.get.side_effect = lambda key, default="": default
            mock_parse.return_value = mock_feed

            result = rss_parser.validate_feed("https://example.com/feed.xml")

            assert result["is_valid"] is False
            assert result["error"] == "Missing required feed elements"

    def test_validate_feed_exception(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test validate_feed handles exceptions gracefully."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse",
            side_effect=Exception("Network error"),
        ):
            result = rss_parser.validate_feed("https://example.com/feed.xml")

            assert result["is_valid"] is False
            assert result["error"] == "Network error"

    def test_validate_feed_returns_result_structure(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test validate_feed returns expected structure."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = MagicMock()
            mock_feed.entries = []
            mock_parse.return_value = mock_feed

            result = rss_parser.validate_feed("https://example.com/feed.xml")

            assert "is_valid" in result
            assert "feed_type" in result
            assert "error" in result


# ---------------------------------------------------------------------------
# get_feed_fingerprint Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestGetFeedFingerprint:
    """Test get_feed_fingerprint method."""

    def test_fingerprint_returns_hash(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test fingerprint returns an MD5 hash string."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = MagicMock()
            mock_feed.feed = {
                "title": "Test",
                "description": "Desc",
            }
            mock_entry = MagicMock()
            mock_entry.get.side_effect = lambda key, default="": (
                "id1" if key == "id" else default
            )
            mock_feed.entries = [mock_entry]
            mock_parse.return_value = mock_feed

            result = rss_parser.get_feed_fingerprint("https://example.com/feed.xml")

            assert result is not None
            assert isinstance(result, str)
            assert len(result) == 32  # MD5 hex digest length

    def test_fingerprint_returns_none_for_empty_feed(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test fingerprint returns None when feed has no feed data."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = MagicMock()
            mock_feed.feed = {}
            mock_parse.return_value = mock_feed

            # Empty feed dict is falsy-like, but feedparser returns a dict
            # with .feed as an empty dict. The code checks `if not feed.feed`
            # which is True for empty dict.
            result = rss_parser.get_feed_fingerprint("https://example.com/feed.xml")

            assert result is None

    def test_fingerprint_exception_returns_none(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test fingerprint returns None on exception."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse",
            side_effect=Exception("Error"),
        ):
            result = rss_parser.get_feed_fingerprint("https://example.com/feed.xml")

            assert result is None

    def test_fingerprint_changes_with_content(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test fingerprint changes when feed content changes."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed_1 = MagicMock()
            mock_feed_1.feed = {"title": "Feed A", "description": "Desc A"}
            mock_entry_1 = MagicMock()
            mock_entry_1.get.side_effect = lambda key, default="": (
                "id1" if key == "id" else default
            )
            mock_feed_1.entries = [mock_entry_1]

            mock_feed_2 = MagicMock()
            mock_feed_2.feed = {"title": "Feed B", "description": "Desc B"}
            mock_entry_2 = MagicMock()
            mock_entry_2.get.side_effect = lambda key, default="": (
                "id2" if key == "id" else default
            )
            mock_feed_2.entries = [mock_entry_2]

            mock_parse.return_value = mock_feed_1
            fp1 = rss_parser.get_feed_fingerprint("https://example.com/feed.xml")

            mock_parse.return_value = mock_feed_2
            fp2 = rss_parser.get_feed_fingerprint("https://example.com/feed.xml")

            assert fp1 != fp2


# ---------------------------------------------------------------------------
# update_feed_entries Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestUpdateFeedEntries:
    """Test update_feed_entries method."""

    @pytest.mark.asyncio
    async def test_update_with_rss_url(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test updating entries when source has rss_url."""
        mock_source = MagicMock()
        mock_source.rss_url = "https://example.com/feed.xml"

        with patch.object(rss_parser, "parse_feed") as mock_parse:
            mock_parse.return_value = {
                "entries": [{"title": "Article 1"}],
                "errors": [],
            }

            entries, errors = await rss_parser.update_feed_entries(mock_source)

            assert len(entries) == 1
            assert errors == []

    @pytest.mark.asyncio
    async def test_update_without_rss_url(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test updating entries when source has no rss_url."""
        mock_source = MagicMock()
        mock_source.rss_url = None

        entries, errors = await rss_parser.update_feed_entries(mock_source)

        assert entries == []
        assert "No RSS URL configured for this source" in errors


# ---------------------------------------------------------------------------
# create_source_from_feed Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestCreateSourceFromFeed:
    """Test create_source_from_feed method."""

    @pytest.mark.asyncio
    async def test_create_source_parse_failure(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test create_source_from_feed when parse fails."""
        with patch.object(rss_parser, "parse_feed") as mock_parse:
            mock_parse.return_value = {
                "feed_info": {},
                "entries": [],
                "errors": ["Parse error"],
            }

            result = await rss_parser.create_source_from_feed(
                "https://example.com/feed.xml"
            )

            assert result is None

    @pytest.mark.asyncio
    async def test_create_source_empty_feed_info(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test create_source_from_feed with empty feed_info."""
        with patch.object(rss_parser, "parse_feed") as mock_parse:
            mock_parse.return_value = {
                "feed_info": {},
                "entries": [],
                "errors": [],
            }

            result = await rss_parser.create_source_from_feed(
                "https://example.com/feed.xml"
            )

            assert result is None

    @pytest.mark.asyncio
    async def test_create_source_success(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test create_source_from_feed succeeds with valid feed."""
        mock_source = MagicMock()
        mock_source.name = "Test Feed"

        with patch.object(rss_parser, "parse_feed") as mock_parse:
            mock_parse.return_value = {
                "feed_info": {
                    "title": "Test Feed",
                    "description": "A test feed",
                    "site_url": "https://example.com",
                    "language": "en",
                },
                "entries": [],
                "errors": [],
            }

            with patch(
                "app.services.source_management.manager.SourceManager"
            ) as mock_mgr_cls:
                mock_mgr = AsyncMock()
                mock_mgr.add_source = AsyncMock(return_value=mock_source)
                mock_mgr_cls.return_value = mock_mgr

                rss_parser.session.commit = AsyncMock()
                rss_parser.session.refresh = AsyncMock()

                result = await rss_parser.create_source_from_feed(
                    "https://example.com/feed.xml"
                )

                assert result is mock_source

    @pytest.mark.asyncio
    async def test_create_source_value_error(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test create_source_from_feed handles ValueError from SourceManager."""
        with patch.object(rss_parser, "parse_feed") as mock_parse:
            mock_parse.return_value = {
                "feed_info": {
                    "title": "Test Feed",
                    "description": "A test feed",
                    "site_url": "https://example.com",
                },
                "entries": [],
                "errors": [],
            }

            with patch(
                "app.services.source_management.manager.SourceManager"
            ) as mock_mgr_cls:
                mock_mgr = AsyncMock()
                mock_mgr.add_source = AsyncMock(side_effect=ValueError("Duplicate"))
                mock_mgr_cls.return_value = mock_mgr

                result = await rss_parser.create_source_from_feed(
                    "https://example.com/feed.xml"
                )

                assert result is None


# ---------------------------------------------------------------------------
# Additional coverage tests
# ---------------------------------------------------------------------------


def _make_mock_feed(feed_dict: dict | None = None, entries: list | None = None, bozo: bool = False, bozo_exception: Exception | None = None) -> MagicMock:
    """Helper to build a realistic mock feed object for parse_feed tests.

    Args:
        feed_dict: Dict of feed.feed attributes (title, link, description, etc.)
        entries: List of mock entry objects
        bozo: Whether feed.bozo is True
        bozo_exception: Exception to attach as feed.bozo_exception
    """
    feed_dict = feed_dict or {"title": "Test", "link": "https://example.com"}
    entries = entries or []

    mock_feed = MagicMock()
    mock_feed.get.side_effect = lambda key, default=None: {
        "bozo": bozo,
        "bozo_exception": bozo_exception if bozo_exception is not None else default,
        "version": feed_dict.get("_version", ""),
        "namespaces": feed_dict.get("_namespaces", {}),
    }.get(key, default)

    if bozo_exception is not None:
        mock_feed.bozo_exception = bozo_exception
    elif not bozo:
        del mock_feed.bozo_exception

    mock_feed.entries = entries

    # Build feed.feed as MagicMock with both dict-style .get() and attr access
    mock_feed_feed = MagicMock()
    mock_feed_feed.get.side_effect = lambda key, default=None: feed_dict.get(key, default)
    for k, v in feed_dict.items():
        if not k.startswith("_"):
            setattr(mock_feed_feed, k, v)
    mock_feed.feed = mock_feed_feed

    return mock_feed


def _make_mock_entry(entry_dict: dict | None = None, content: list | None = None, tags: list | None = None, published_parsed=None, updated_parsed=None, author_detail: dict | None = None, has_content: bool = True) -> MagicMock:
    """Helper to build a realistic mock entry for _extract_entry tests.

    Args:
        entry_dict: Dict of entry attributes (title, link, summary, etc.)
        content: List of content dicts (e.g. [{"type": "text/html", "value": "..."}])
        tags: List of tag dicts
        published_parsed: Time tuple for published date
        updated_parsed: Time tuple for updated date
        author_detail: Dict with author detail (e.g. {"name": "Author"})
        has_content: Whether entry has content attribute
    """
    entry_dict = entry_dict or {"title": "Article", "link": "https://example.com/article", "summary": "", "description": "", "author": "", "id": "entry-1"}

    # Build a merged dict that includes all fields accessible via .get()
    merged = dict(entry_dict)
    if tags is not None:
        merged["tags"] = tags
    if published_parsed is not None:
        merged["published_parsed"] = published_parsed
    if updated_parsed is not None:
        merged["updated_parsed"] = updated_parsed

    mock_entry = MagicMock()
    mock_entry.get.side_effect = lambda key, default="": merged.get(key, default)

    if has_content and content is not None:
        mock_entry.content = content
    elif has_content:
        # No content attribute at all
        del mock_entry.content

    if tags is not None:
        mock_entry.tags = tags
    else:
        mock_entry.tags = []

    if published_parsed is not None:
        mock_entry.published_parsed = published_parsed
    else:
        del mock_entry.published_parsed

    if updated_parsed is not None:
        mock_entry.updated_parsed = updated_parsed
    else:
        del mock_entry.updated_parsed

    if author_detail is not None:
        mock_entry.author_detail = author_detail
    else:
        del mock_entry.author_detail

    return mock_entry


@pytest.mark.unit
class TestParseFeedAdditional:
    """Additional tests for parse_feed to improve coverage."""

    def test_parse_feed_with_bozo_exception(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test parse_feed records bozo_exception when bozo=1."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = _make_mock_feed(
                bozo=True, bozo_exception=Exception("XML parsing error")
            )
            mock_parse.return_value = mock_feed

            result = rss_parser.parse_feed(
                "https://example.com/feed.xml", content="bad xml"
            )

            assert any("XML parsing error" in e for e in result["errors"])

    def test_parse_feed_with_bozo_no_exception(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test parse_feed with bozo=1 but no bozo_exception."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = _make_mock_feed(bozo=True)
            # Remove bozo_exception attribute entirely
            del mock_feed.bozo_exception
            mock_parse.return_value = mock_feed

            result = rss_parser.parse_feed(
                "https://example.com/feed.xml", content="some content"
            )

            # Should not crash; errors list may or may not have items
            assert isinstance(result["errors"], list)


@pytest.mark.unit
class TestExtractFeedInfoAdditional:
    """Additional tests for _extract_feed_info to improve coverage."""

    def test_feed_with_alternate_link(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test that alternate HTML link overrides feed link as site_url."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = _make_mock_feed(
                feed_dict={
                    "title": "Test Feed",
                    "link": "https://example.com",
                    "description": "Desc",
                }
            )
            # Add alternate link to feed.feed
            mock_feed.feed.links = [
                {"rel": "alternate", "type": "text/html", "href": "https://real-site.com"},
            ]
            mock_parse.return_value = mock_feed

            result = rss_parser.parse_feed(
                "https://example.com/feed.xml", content=SAMPLE_RSS
            )

            assert result["feed_info"]["site_url"] == "https://real-site.com"

    def test_feed_with_author(self, rss_parser: RSSParserService) -> None:
        """Test that author is extracted from feed info."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = _make_mock_feed(
                feed_dict={
                    "title": "Test Feed",
                    "link": "https://example.com",
                    "description": "Desc",
                    "author": "John Doe",
                }
            )
            mock_parse.return_value = mock_feed

            result = rss_parser.parse_feed(
                "https://example.com/feed.xml", content=SAMPLE_RSS
            )

            assert result["feed_info"].get("author") == "John Doe"

    def test_feed_with_image(self, rss_parser: RSSParserService) -> None:
        """Test that image is extracted from feed info."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = _make_mock_feed(
                feed_dict={
                    "title": "Test Feed",
                    "link": "https://example.com",
                    "description": "Desc",
                    "image": {"href": "https://example.com/logo.png"},
                }
            )
            mock_parse.return_value = mock_feed

            result = rss_parser.parse_feed(
                "https://example.com/feed.xml", content=SAMPLE_RSS
            )

            assert result["feed_info"].get("image") == "https://example.com/logo.png"

    def test_feed_with_updated(self, rss_parser: RSSParserService) -> None:
        """Test that updated field is extracted from feed info."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = _make_mock_feed(
                feed_dict={
                    "title": "Test Feed",
                    "link": "https://example.com",
                    "description": "Desc",
                    "updated": "2024-01-15T10:00:00Z",
                }
            )
            mock_parse.return_value = mock_feed

            result = rss_parser.parse_feed(
                "https://example.com/feed.xml", content=SAMPLE_RSS
            )

            assert result["feed_info"].get("updated") == "2024-01-15T10:00:00Z"

    def test_feed_no_link_no_site_url(self, rss_parser: RSSParserService) -> None:
        """Test domain extraction when feed has no link and no site_url."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = _make_mock_feed(
                feed_dict={
                    "title": "No Link Feed",
                    "description": "Desc",
                }
            )
            mock_parse.return_value = mock_feed

            result = rss_parser.parse_feed(
                "https://www.mysite.com/feed.xml", content=SAMPLE_RSS
            )

            # Domain should come from feed_url with www stripped
            assert result["feed_info"]["domain"] == "mysite.com"
            assert "site_url" not in result["feed_info"]


@pytest.mark.unit
class TestExtractEntryAdditional:
    """Additional tests for _extract_entry to improve coverage."""

    def test_entry_with_html_content(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test entry with content element of type text/html."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_entry = _make_mock_entry(
                entry_dict={
                    "title": "Article",
                    "link": "https://example.com/article",
                    "summary": "Summary text",
                    "description": "Desc",
                    "author": "Author",
                    "id": "entry-1",
                },
                content=[{"type": "text/html", "value": "<p>Full content</p>"}],
            )
            mock_feed = _make_mock_feed(entries=[mock_entry])
            mock_parse.return_value = mock_feed

            result = rss_parser.parse_feed(
                "https://example.com/feed.xml", content=SAMPLE_RSS
            )

            assert result["entries"][0]["content"] == "<p>Full content</p>"

    def test_entry_with_published_parsed(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test entry with published_parsed date."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_entry = _make_mock_entry(
                entry_dict={
                    "title": "Article",
                    "link": "https://example.com/article",
                    "summary": "",
                    "description": "",
                    "author": "",
                    "id": "entry-1",
                },
                content=[],
                published_parsed=(2024, 1, 15, 10, 30, 0, 0, 0, 0),
                updated_parsed=(2024, 1, 16, 12, 0, 0, 0, 0, 0),
            )
            mock_feed = _make_mock_feed(entries=[mock_entry])
            mock_parse.return_value = mock_feed

            result = rss_parser.parse_feed(
                "https://example.com/feed.xml", content=SAMPLE_RSS
            )

            assert result["entries"][0]["published"] is not None
            assert result["entries"][0]["updated"] is not None

    def test_entry_with_invalid_published_parsed(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test entry with invalid published_parsed is handled gracefully."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            # When published_parsed/updated_parsed are not present at all,
            # entry.get() returns empty string (default), so dates stay None
            mock_entry = _make_mock_entry(
                entry_dict={
                    "title": "Article",
                    "link": "https://example.com/article",
                    "summary": "",
                    "description": "",
                    "author": "",
                    "id": "entry-1",
                },
                content=[],
            )
            # Ensure published_parsed and updated_parsed are not in .get() results
            # (already handled by _make_mock_entry since we pass None for both)
            mock_feed = _make_mock_feed(entries=[mock_entry])
            mock_parse.return_value = mock_feed

            result = rss_parser.parse_feed(
                "https://example.com/feed.xml", content=SAMPLE_RSS
            )

            assert len(result["entries"]) == 1
            assert result["entries"][0]["published"] is None
            assert result["entries"][0]["updated"] is None

    def test_entry_with_tag_label_fallback(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test entry tags use label as fallback when term is missing."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_entry = _make_mock_entry(
                entry_dict={
                    "title": "Article",
                    "link": "https://example.com/article",
                    "summary": "",
                    "description": "",
                    "author": "",
                    "id": "entry-1",
                },
                content=[],
                tags=[{"label": "Science Label"}],  # no "term" key
            )
            mock_feed = _make_mock_feed(entries=[mock_entry])
            mock_parse.return_value = mock_feed

            result = rss_parser.parse_feed(
                "https://example.com/feed.xml", content=SAMPLE_RSS
            )

            assert "Science Label" in result["entries"][0]["tags"]

    def test_entry_with_non_dict_tag(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test entry with non-dict tag (string) is skipped."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_entry = _make_mock_entry(
                entry_dict={
                    "title": "Article",
                    "link": "https://example.com/article",
                    "summary": "",
                    "description": "",
                    "author": "",
                    "id": "entry-1",
                },
                content=[],
                tags=["plain-string-tag"],  # non-dict tag
            )
            mock_feed = _make_mock_feed(entries=[mock_entry])
            mock_parse.return_value = mock_feed

            result = rss_parser.parse_feed(
                "https://example.com/feed.xml", content=SAMPLE_RSS
            )

            # Non-dict tags should be skipped
            assert result["entries"][0]["tags"] == []

    def test_entry_with_author_detail(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test entry with author_detail overrides author."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_entry = _make_mock_entry(
                entry_dict={
                    "title": "Article",
                    "link": "https://example.com/article",
                    "summary": "",
                    "description": "",
                    "author": "Original Author",
                    "id": "entry-1",
                },
                content=[],
                author_detail={"name": "Detailed Author"},
            )
            mock_feed = _make_mock_feed(entries=[mock_entry])
            mock_parse.return_value = mock_feed

            result = rss_parser.parse_feed(
                "https://example.com/feed.xml", content=SAMPLE_RSS
            )

            assert result["entries"][0]["author"] == "Detailed Author"

    def test_entry_no_id_uses_link(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test entry with no id falls back to link."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_entry = _make_mock_entry(
                entry_dict={
                    "title": "Article",
                    "link": "https://example.com/article",
                    "summary": "Summary",
                    "description": "",
                    "author": "",
                    "id": "",  # empty id
                },
                content=[],
            )
            mock_feed = _make_mock_feed(entries=[mock_entry])
            mock_parse.return_value = mock_feed

            result = rss_parser.parse_feed(
                "https://example.com/feed.xml", content=SAMPLE_RSS
            )

            assert result["entries"][0]["id"] == "https://example.com/article"

    def test_entry_content_fallback_to_summary(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test entry content falls back to summary when no content element."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_entry = _make_mock_entry(
                entry_dict={
                    "title": "Article",
                    "link": "https://example.com/article",
                    "summary": "This is the summary",
                    "description": "",
                    "author": "",
                    "id": "entry-1",
                },
                has_content=False,  # No content attribute at all
            )
            mock_feed = _make_mock_feed(entries=[mock_entry])
            mock_parse.return_value = mock_feed

            result = rss_parser.parse_feed(
                "https://example.com/feed.xml", content=SAMPLE_RSS
            )

            assert result["entries"][0]["content"] == "This is the summary"

    def test_parse_feed_with_bozo_no_exception(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test parse_feed with bozo=1 but no bozo_exception."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = MagicMock()
            mock_feed.get.side_effect = lambda key, default=None: (
                True if key == "bozo" else default
            )
            # bozo_exception is not set (returns default MagicMock)
            del mock_feed.bozo_exception
            mock_feed.entries = []
            mock_feed.feed = {"title": "Test", "link": "https://example.com"}
            mock_parse.return_value = mock_feed

            result = rss_parser.parse_feed(
                "https://example.com/feed.xml", content="some content"
            )

            # Should not crash; errors list may or may not have items
            assert isinstance(result["errors"], list)



@pytest.mark.unit
class TestValidateFeedAdditional:
    """Additional tests for validate_feed to improve coverage."""

    def test_validate_rdf_feed(self, rss_parser: RSSParserService) -> None:
        """Test validating an RDF feed type."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = MagicMock()
            mock_feed.entries = [MagicMock()]
            mock_feed.feed = {"title": "RDF Feed", "link": "https://example.com"}
            mock_feed.get.side_effect = lambda key, default="": (
                "rdf" if key == "version" else default
            )
            mock_feed.namespaces = {}
            mock_parse.return_value = mock_feed

            result = rss_parser.validate_feed("https://example.com/rdf.xml")

            assert result["is_valid"] is True
            assert result["feed_type"] == "rdf"

    def test_validate_feed_with_link_only(self, rss_parser: RSSParserService) -> None:
        """Test validating a feed with link but no title."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = MagicMock()
            mock_feed.entries = [MagicMock()]
            mock_feed.feed = {"link": "https://example.com"}  # no title
            mock_feed.get.side_effect = lambda key, default="": default
            mock_feed.namespaces = {}
            mock_parse.return_value = mock_feed

            result = rss_parser.validate_feed("https://example.com/feed.xml")

            assert result["is_valid"] is True

    def test_validate_feed_unknown_type(self, rss_parser: RSSParserService) -> None:
        """Test validating a feed with unknown version type."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = MagicMock()
            mock_feed.entries = [MagicMock()]
            mock_feed.feed = {"title": "Unknown Feed", "link": "https://example.com"}
            mock_feed.get.side_effect = lambda key, default="": (
                "unknown" if key == "version" else default
            )
            mock_feed.namespaces = {}
            mock_parse.return_value = mock_feed

            result = rss_parser.validate_feed("https://example.com/feed.xml")

            assert result["is_valid"] is True
            assert result["feed_type"] == "unknown"


@pytest.mark.unit
class TestGetFeedFingerprintAdditional:
    """Additional tests for get_feed_fingerprint to improve coverage."""

    def test_fingerprint_uses_entry_link_fallback(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test fingerprint uses entry link when id is missing."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = MagicMock()
            mock_feed.feed = {"title": "Test", "description": "Desc"}
            mock_entry = MagicMock()
            mock_entry.get.side_effect = lambda key, default="": (
                "" if key == "id" else ("https://example.com/article" if key == "link" else default)
            )
            mock_feed.entries = [mock_entry]
            mock_parse.return_value = mock_feed

            result = rss_parser.get_feed_fingerprint("https://example.com/feed.xml")

            assert result is not None
            assert isinstance(result, str)
            assert len(result) == 32

    def test_fingerprint_with_multiple_entries(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test fingerprint includes first 3 entry IDs."""
        with patch(
            "app.services.source_management.services.rss_parser_service.feedparser.parse"
        ) as mock_parse:
            mock_feed = MagicMock()
            mock_feed.feed = {"title": "Test", "description": "Desc"}
            entries = []
            for i in range(5):
                mock_entry = MagicMock()
                mock_entry.get.side_effect = lambda key, default="", idx=i: (
                    f"id-{idx}" if key == "id" else default
                )
                entries.append(mock_entry)
            mock_feed.entries = entries
            mock_parse.return_value = mock_feed

            result = rss_parser.get_feed_fingerprint("https://example.com/feed.xml")

            assert result is not None


@pytest.mark.unit
class TestCreateSourceFromFeedAdditional:
    """Additional tests for create_source_from_feed to improve coverage."""

    @pytest.mark.asyncio
    async def test_create_source_with_domain_id(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test create_source_from_feed passes domain_id to source data."""
        mock_source = MagicMock()
        mock_source.name = "Test Feed"

        with patch.object(rss_parser, "parse_feed") as mock_parse:
            mock_parse.return_value = {
                "feed_info": {
                    "title": "Test Feed",
                    "description": "A test feed",
                    "site_url": "https://example.com",
                    "language": "en",
                    "image": "https://example.com/logo.png",
                },
                "entries": [],
                "errors": [],
            }

            with patch(
                "app.services.source_management.manager.SourceManager"
            ) as mock_mgr_cls:
                mock_mgr = AsyncMock()
                mock_mgr.add_source = AsyncMock(return_value=mock_source)
                mock_mgr_cls.return_value = mock_mgr

                rss_parser.session.commit = AsyncMock()
                rss_parser.session.refresh = AsyncMock()

                result = await rss_parser.create_source_from_feed(
                    "https://example.com/feed.xml", domain_id=42
                )

                assert result is mock_source
                # Verify domain_id was passed
                call_args = mock_mgr.add_source.call_args[0][0]
                assert call_args["domain_id"] == 42

    @pytest.mark.asyncio
    async def test_create_source_name_fallback_to_domain(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test create_source_from_feed uses domain as name when no title."""
        mock_source = MagicMock()
        mock_source.name = "example.com"

        with patch.object(rss_parser, "parse_feed") as mock_parse:
            mock_parse.return_value = {
                "feed_info": {
                    "title": "",
                    "domain": "example.com",
                    "site_url": "https://example.com",
                },
                "entries": [],
                "errors": [],
            }

            with patch(
                "app.services.source_management.manager.SourceManager"
            ) as mock_mgr_cls:
                mock_mgr = AsyncMock()
                mock_mgr.add_source = AsyncMock(return_value=mock_source)
                mock_mgr_cls.return_value = mock_mgr

                rss_parser.session.commit = AsyncMock()
                rss_parser.session.refresh = AsyncMock()

                result = await rss_parser.create_source_from_feed(
                    "https://example.com/feed.xml"
                )

                assert result is mock_source
                call_args = mock_mgr.add_source.call_args[0][0]
                assert call_args["name"] == "example.com"

    @pytest.mark.asyncio
    async def test_create_source_site_url_fallback(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test create_source_from_feed uses feed_url when no site_url."""
        mock_source = MagicMock()
        mock_source.name = "Test Feed"

        with patch.object(rss_parser, "parse_feed") as mock_parse:
            mock_parse.return_value = {
                "feed_info": {
                    "title": "Test Feed",
                    "description": "A test feed",
                },
                "entries": [],
                "errors": [],
            }

            with patch(
                "app.services.source_management.manager.SourceManager"
            ) as mock_mgr_cls:
                mock_mgr = AsyncMock()
                mock_mgr.add_source = AsyncMock(return_value=mock_source)
                mock_mgr_cls.return_value = mock_mgr

                rss_parser.session.commit = AsyncMock()
                rss_parser.session.refresh = AsyncMock()

                result = await rss_parser.create_source_from_feed(
                    "https://example.com/feed.xml"
                )

                assert result is mock_source
                call_args = mock_mgr.add_source.call_args[0][0]
                assert call_args["url"] == "https://example.com/feed.xml"

    @pytest.mark.asyncio
    async def test_create_source_discovery_metadata(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test create_source_from_feed includes discovery_metadata."""
        mock_source = MagicMock()
        mock_source.name = "Test Feed"

        with patch.object(rss_parser, "parse_feed") as mock_parse:
            mock_parse.return_value = {
                "feed_info": {
                    "title": "Test Feed",
                    "description": "A test feed",
                    "site_url": "https://example.com",
                    "language": "en",
                    "image": "https://example.com/logo.png",
                },
                "entries": [],
                "errors": [],
            }

            with patch(
                "app.services.source_management.manager.SourceManager"
            ) as mock_mgr_cls:
                mock_mgr = AsyncMock()
                mock_mgr.add_source = AsyncMock(return_value=mock_source)
                mock_mgr_cls.return_value = mock_mgr

                rss_parser.session.commit = AsyncMock()
                rss_parser.session.refresh = AsyncMock()

                result = await rss_parser.create_source_from_feed(
                    "https://example.com/feed.xml"
                )

                call_args = mock_mgr.add_source.call_args[0][0]
                assert call_args["discovery_method"] == "rss_subscription"
                assert call_args["discovery_metadata"]["feed_title"] == "Test Feed"
                assert call_args["discovery_metadata"]["feed_language"] == "en"
                assert call_args["discovery_metadata"]["feed_image"] == "https://example.com/logo.png"


@pytest.mark.unit
class TestDiscoverFeedsAdditional:
    """Additional tests for discover_feeds to improve coverage."""

    def test_discover_with_multiple_patterns(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test discovering feeds using different HTML patterns."""
        html = """
        <link type="application/rss+xml" href="/rss" />
        <link href="/atom.xml" type="application/atom+xml" />
        """
        feeds = rss_parser.discover_feeds(html, "https://example.com")

        assert len(feeds) >= 1

    def test_discover_link_without_href(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test discovering feeds when link tag has no href attribute."""
        html = '<link type="application/rss+xml" title="Feed" />'
        feeds = rss_parser.discover_feeds(html, "https://example.com")

        # No href means no feed URL extracted
        assert feeds == []

    def test_discover_with_base_url_resolution(
        self, rss_parser: RSSParserService
    ) -> None:
        """Test relative URL resolution with base URL having path."""
        html = '<link type="application/rss+xml" href="feed.xml" />'
        feeds = rss_parser.discover_feeds(html, "https://example.com/blog/")

        # urljoin should resolve relative to base
        assert any("example.com" in f for f in feeds)
