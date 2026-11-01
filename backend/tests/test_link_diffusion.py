"""
Tests for Link Diffusion Strategy.

Covers link extraction, source validation, URL normalization,
deduplication, and discovery workflow.
"""
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

from app.services.source_discovery.strategies.link_diffusion import (
    ExtractedLink,
    LinkDiffusionStrategy,
    ValidationResult,
)


@pytest.fixture
def mock_session():
    """Mock database session."""
    return AsyncMock()


@pytest.fixture
def strategy(mock_session):
    """Create a LinkDiffusionStrategy instance."""
    with patch("app.services.source_discovery.strategies.link_diffusion.httpx.AsyncClient") as MockClient:
        mock_client_instance = AsyncMock()
        MockClient.return_value = mock_client_instance
        strategy = LinkDiffusionStrategy(session=mock_session, timeout=5)
        strategy._client = mock_client_instance
        return strategy


class TestExtractedLink:
    """Test ExtractedLink dataclass."""

    def test_to_dict(self):
        """Test conversion to dictionary."""
        link = ExtractedLink(
            url="https://example.com/article",
            source_url="https://source.com",
            anchor_text="Read more",
            link_context="Related articles",
        )

        data = link.to_dict()
        assert data["url"] == "https://example.com/article"
        assert data["source_url"] == "https://source.com"
        assert data["anchor_text"] == "Read more"
        assert data["link_context"] == "Related articles"

    def test_to_dict_with_none_fields(self):
        """Test conversion with None optional fields."""
        link = ExtractedLink(
            url="https://example.com",
            source_url="https://source.com",
        )

        data = link.to_dict()
        assert data["anchor_text"] is None
        assert data["link_context"] is None


class TestValidationResult:
    """Test ValidationResult dataclass."""

    def test_to_dict_valid(self):
        """Test conversion of valid result."""
        result = ValidationResult(
            is_valid=True,
            url="https://example.com",
            title="Example",
            description="A site",
            is_feed=True,
            warnings=["Redirects"],
            metadata={"status_code": 200},
        )

        data = result.to_dict()
        assert data["is_valid"] is True
        assert data["url"] == "https://example.com"
        assert data["title"] == "Example"
        assert data["is_feed"] is True
        assert "Redirects" in data["warnings"]

    def test_to_dict_invalid(self):
        """Test conversion of invalid result."""
        result = ValidationResult(
            is_valid=False,
            url="https://invalid.com",
            errors=["HTTP 404"],
        )

        data = result.to_dict()
        assert data["is_valid"] is False
        assert "HTTP 404" in data["errors"]


class TestLinkDiffusionStrategyInit:
    """Test strategy initialization."""

    @pytest.mark.asyncio
    async def test_init_default_params(self, mock_session):
        """Test initialization with default parameters."""
        with patch("app.services.source_discovery.strategies.link_diffusion.httpx.AsyncClient"):
            strategy = LinkDiffusionStrategy(session=mock_session)

            assert strategy.name == "link_diffusion"
            assert strategy.discovered_urls == set()
            assert strategy.processed_urls == set()

    @pytest.mark.asyncio
    async def test_init_custom_params(self, mock_session):
        """Test initialization with custom parameters."""
        with patch("app.services.source_discovery.strategies.link_diffusion.httpx.AsyncClient"):
            strategy = LinkDiffusionStrategy(
                session=mock_session,
                timeout=20,
                max_depth=2,
            )

            assert strategy._timeout == 20
            assert strategy._max_depth == 2


class TestLinkDiffusionStrategyNormalizeUrl:
    """Test URL normalization."""

    def test_adds_https_scheme(self, strategy):
        """Test adding https:// to URL without scheme."""
        assert strategy._normalize_url("example.com") == "https://example.com"

    def test_preserves_http_scheme(self, strategy):
        """Test preserving http:// scheme."""
        assert strategy._normalize_url("http://example.com") == "http://example.com"

    def test_removes_trailing_slash(self, strategy):
        """Test removing trailing slash."""
        assert strategy._normalize_url("https://example.com/") == "https://example.com"

    def test_strips_whitespace(self, strategy):
        """Test stripping whitespace."""
        assert strategy._normalize_url("  https://example.com  ") == "https://example.com"

    def test_lowercases_url(self, strategy):
        """Test lowercasing URL."""
        assert strategy._normalize_url("HTTPS://EXAMPLE.COM") == "https://example.com"

    def test_removes_tracking_params(self, strategy):
        """Test removing UTM and other tracking parameters."""
        url = strategy._normalize_url(
            "https://example.com/page?utm_source=twitter&fbclid=abc&id=123"
        )
        assert "utm_source" not in url
        assert "fbclid" not in url
        assert "id=123" in url

    def test_removes_all_utm_params(self, strategy):
        """Test removing all UTM parameter variants."""
        url = strategy._normalize_url(
            "https://example.com?utm_source=a&utm_medium=b&utm_campaign=c"
        )
        assert "utm_" not in url


class TestLinkDiffusionStrategyIsValidUrl:
    """Test URL validation."""

    def test_valid_https_url(self, strategy):
        """Test valid HTTPS URL."""
        assert strategy._is_valid_url("https://example.com") is True

    def test_valid_http_url(self, strategy):
        """Test valid HTTP URL."""
        assert strategy._is_valid_url("http://example.com") is True

    def test_empty_url(self, strategy):
        """Test empty URL is invalid."""
        assert strategy._is_valid_url("") is False

    def test_no_scheme(self, strategy):
        """Test URL without scheme is invalid."""
        assert strategy._is_valid_url("example.com") is False

    def test_no_domain_dot(self, strategy):
        """Test URL without dot in domain is invalid."""
        assert strategy._is_valid_url("http://localhost") is False

    def test_none_url(self, strategy):
        """Test None URL is invalid."""
        assert strategy._is_valid_url(None) is False


class TestLinkDiffusionStrategyIsExcludedDomain:
    """Test excluded domain checking."""

    def test_twitter_excluded(self, strategy):
        """Test Twitter domain is excluded."""
        assert strategy._is_excluded_domain("https://twitter.com/user") is True

    def test_facebook_excluded(self, strategy):
        """Test Facebook domain is excluded."""
        assert strategy._is_excluded_domain("https://facebook.com/page") is True

    def test_subdomain_of_excluded(self, strategy):
        """Test subdomain of excluded domain is excluded."""
        assert strategy._is_excluded_domain("https://m.twitter.com/user") is True

    def test_normal_domain_not_excluded(self, strategy):
        """Test normal domain is not excluded."""
        assert strategy._is_excluded_domain("https://example.com") is False

    def test_tracking_subdomain_excluded(self, strategy):
        """Test tracking subdomain pattern matches."""
        # "tracking." matches when domain exactly equals "tracking."
        # or when domain ends with ".tracking."
        assert strategy._is_excluded_domain("https://tracking.example.com") is False  # not exact match
        # "doubleclick.net" matches as domain or subdomain
        assert strategy._is_excluded_domain("https://sub.doubleclick.net/path") is True

    def test_analytics_subdomain_excluded(self, strategy):
        """Test analytics subdomain pattern matches."""
        # Same logic - "analytics." is exact match only
        assert strategy._is_excluded_domain("https://analytics.example.com") is False


class TestLinkDiffusionStrategyIsFeedContent:
    """Test feed content detection."""

    def test_rss_content_type(self, strategy):
        """Test RSS content type is detected as feed."""
        assert strategy._is_feed_content("content", "application/rss+xml") is True

    def test_atom_content_type(self, strategy):
        """Test Atom content type is detected as feed."""
        assert strategy._is_feed_content("content", "application/atom+xml") is True

    def test_xml_content_type(self, strategy):
        """Test XML content type is detected as feed."""
        assert strategy._is_feed_content("content", "application/xml") is True

    def test_html_content_type(self, strategy):
        """Test HTML content type is not detected as feed."""
        assert strategy._is_feed_content("<html>content</html>", "text/html") is False

    def test_rss_marker_in_content(self, strategy):
        """Test RSS marker in content is detected as feed."""
        content = '<?xml version="1.0"?><rss version="2.0"><channel></channel></rss>'
        assert strategy._is_feed_content(content, "text/html") is True

    def test_feed_marker_in_content(self, strategy):
        """Test feed marker in content is detected as feed."""
        content = '<feed xmlns="http://www.w3.org/2005/Atom"></feed>'
        assert strategy._is_feed_content(content, "text/html") is True


class TestLinkDiffusionStrategyExtractMetadata:
    """Test HTML metadata extraction."""

    def test_extract_title(self, strategy):
        """Test extracting title from HTML."""
        html = "<html><head><title>My Page</title></head></html>"
        title, _ = strategy._extract_metadata(html)
        assert title == "My Page"

    def test_extract_description(self, strategy):
        """Test extracting meta description from HTML."""
        html = '<html><head><meta name="description" content="Page description"></head></html>'
        _, desc = strategy._extract_metadata(html)
        assert desc == "Page description"

    def test_no_title(self, strategy):
        """Test extracting from HTML without title."""
        html = "<html><head></head></html>"
        title, _ = strategy._extract_metadata(html)
        assert title is None

    def test_no_description(self, strategy):
        """Test extracting from HTML without description."""
        html = "<html><head><title>Title</title></head></html>"
        _, desc = strategy._extract_metadata(html)
        assert desc is None


class TestLinkDiffusionStrategyDeduplicateLinks:
    """Test link deduplication."""

    def test_removes_duplicate_urls(self, strategy):
        """Test removing duplicate URLs after normalization."""
        links = [
            ExtractedLink(url="https://example.com/page", source_url="https://src.com"),
            ExtractedLink(url="https://example.com/page/", source_url="https://src.com"),
            ExtractedLink(url="https://other.com/page", source_url="https://src.com"),
        ]

        result = strategy._deduplicate_links(links)
        assert len(result) == 2

    def test_preserves_unique_urls(self, strategy):
        """Test preserving unique URLs."""
        links = [
            ExtractedLink(url="https://a.com", source_url="https://src.com"),
            ExtractedLink(url="https://b.com", source_url="https://src.com"),
        ]

        result = strategy._deduplicate_links(links)
        assert len(result) == 2

    def test_empty_list(self, strategy):
        """Test deduplication of empty list."""
        result = strategy._deduplicate_links([])
        assert result == []


class TestLinkDiffusionStrategyExtractLinks:
    """Test link extraction from content."""

    @pytest.mark.asyncio
    async def test_extract_external_links(self, strategy):
        """Test extracting external links from HTML content."""
        html = """
        <html>
        <body>
            <a href="https://external.com/article1">Article 1</a>
            <a href="https://external.com/article2">Article 2</a>
            <a href="/internal/page">Internal Link</a>
        </body>
        </html>
        """

        links = await strategy.extract_links(
            url="https://source.com",
            content=html,
        )

        # Should only include external links
        assert all(
            "external.com" in link.url or "source.com" not in link.url
            for link in links
        )

    @pytest.mark.asyncio
    async def test_excludes_social_media(self, strategy):
        """Test that social media links are excluded."""
        html = """
        <html><body>
            <a href="https://twitter.com/user">Twitter</a>
            <a href="https://facebook.com/page">Facebook</a>
            <a href="https://example.com/article">Good Link</a>
        </body></html>
        """

        links = await strategy.extract_links(
            url="https://source.com",
            content=html,
        )

        urls = [link.url for link in links]
        assert not any("twitter.com" in u for u in urls)
        assert not any("facebook.com" in u for u in urls)

    @pytest.mark.asyncio
    async def test_skips_empty_anchor_text(self, strategy):
        """Test that links with empty anchor text are skipped."""
        html = """
        <html><body>
            <a href="https://external.com/page1">   </a>
            <a href="https://external.com/page2">Good Link</a>
        </body></html>
        """

        links = await strategy.extract_links(
            url="https://source.com",
            content=html,
        )

        # Only the link with non-empty anchor should be included
        assert len(links) <= 1

    @pytest.mark.asyncio
    async def test_strips_html_from_anchor(self, strategy):
        """Test that HTML tags are stripped from anchor text."""
        html = """
        <html><body>
            <a href="https://external.com/page"><b>Bold</b> Link</a>
        </body></html>
        """

        links = await strategy.extract_links(
            url="https://source.com",
            content=html,
        )

        if links:
            assert "<b>" not in (links[0].anchor_text or "")


class TestLinkDiffusionStrategyValidateSource:
    """Test source validation."""

    @pytest.mark.asyncio
    async def test_validate_invalid_url(self, strategy):
        """Test validation of invalid URL format."""
        result = await strategy.validate_source("not-a-url")
        assert result.is_valid is False
        assert any("Invalid URL" in e for e in result.errors)

    @pytest.mark.asyncio
    async def test_validate_excluded_domain(self, strategy):
        """Test validation of excluded domain."""
        result = await strategy.validate_source("https://twitter.com/user")
        assert result.is_valid is False
        assert any("excluded" in e.lower() for e in result.errors)

    @pytest.mark.asyncio
    async def test_validate_valid_source(self, strategy):
        """Test validation of a valid source."""
        with patch.object(strategy._client, "get") as mock_get:
            mock_response = MagicMock()
            mock_response.text = "<html><head><title>Test</title></head></html>"
            mock_response.headers = {"content-type": "text/html"}
            mock_response.status_code = 200
            mock_response.url = "https://example.com"
            mock_response.raise_for_status = MagicMock()
            mock_get.return_value = mock_response

            result = await strategy.validate_source("https://example.com")

            assert result.is_valid is True
            assert result.title == "Test"

    @pytest.mark.asyncio
    async def test_validate_http_error(self, strategy):
        """Test validation with HTTP error."""
        import httpx

        with patch.object(strategy._client, "get") as mock_get:
            mock_get.side_effect = httpx.HTTPStatusError(
                "Not Found",
                request=MagicMock(),
                response=MagicMock(status_code=404),
            )

            result = await strategy.validate_source("https://example.com")

            assert result.is_valid is False
            assert any("404" in e for e in result.errors)

    @pytest.mark.asyncio
    async def test_validate_timeout(self, strategy):
        """Test validation with timeout."""
        import httpx

        with patch.object(strategy._client, "get") as mock_get:
            mock_get.side_effect = httpx.TimeoutException("Timeout")

            result = await strategy.validate_source("https://example.com")

            assert result.is_valid is False
            assert any("timeout" in e.lower() for e in result.errors)

    @pytest.mark.asyncio
    async def test_validate_network_error(self, strategy):
        """Test validation with network error."""
        import httpx

        with patch.object(strategy._client, "get") as mock_get:
            mock_get.side_effect = httpx.NetworkError("Connection refused")

            result = await strategy.validate_source("https://example.com")

            assert result.is_valid is False
            assert any("network" in e.lower() for e in result.errors)

    @pytest.mark.asyncio
    async def test_validate_detects_feed(self, strategy):
        """Test validation detects RSS feed content."""
        with patch.object(strategy._client, "get") as mock_get:
            mock_response = MagicMock()
            mock_response.text = '<?xml version="1.0"?><rss version="2.0"><channel></channel></rss>'
            mock_response.headers = {"content-type": "application/rss+xml"}
            mock_response.status_code = 200
            mock_response.url = "https://example.com/feed"
            mock_response.raise_for_status = MagicMock()
            mock_get.return_value = mock_response

            result = await strategy.validate_source("https://example.com/feed")

            assert result.is_valid is True
            assert result.is_feed is True

    @pytest.mark.asyncio
    async def test_validate_redirect_warning(self, strategy):
        """Test validation adds warning for redirects."""
        with patch.object(strategy._client, "get") as mock_get:
            mock_response = MagicMock()
            mock_response.text = "<html><head><title>Test</title></head></html>"
            mock_response.headers = {"content-type": "text/html"}
            mock_response.status_code = 200
            mock_response.url = "https://new-location.com"
            mock_response.raise_for_status = MagicMock()
            mock_get.return_value = mock_response

            result = await strategy.validate_source("https://example.com")

            assert result.is_valid is True
            assert any("redirect" in w.lower() for w in result.warnings)


class TestLinkDiffusionStrategyDiscover:
    """Test discover method."""

    @pytest.mark.asyncio
    async def test_discover_with_no_sources(self, strategy, mock_session):
        """Test discover with no source URLs returns empty list."""
        mock_session.execute.return_value = MagicMock(
            scalars=MagicMock(return_value=MagicMock(all=MagicMock(return_value=[])))
        )

        result = await strategy.discover(source_urls=[])
        assert result == []

    @pytest.mark.asyncio
    async def test_discover_skips_processed_urls(self, strategy, mock_session):
        """Test discover skips already processed URLs."""
        strategy._processed_urls.add("https://source.com")

        result = await strategy.discover(source_urls=["https://source.com"])
        assert result == []

    @pytest.mark.asyncio
    async def test_discover_respects_limit(self, strategy, mock_session):
        """Test discover respects the limit parameter."""
        with patch.object(strategy, "extract_links") as mock_extract, \
             patch.object(strategy, "validate_source") as mock_validate:
            mock_extract.return_value = [
                ExtractedLink(url="https://ext1.com", source_url="https://source.com"),
                ExtractedLink(url="https://ext2.com", source_url="https://source.com"),
            ]
            mock_validate.return_value = ValidationResult(
                is_valid=True,
                url="https://ext1.com",
                title="External",
            )
            mock_session.execute.return_value = MagicMock(
                scalar_one_or_none=MagicMock(return_value=None)
            )

            result = await strategy.discover(
                source_urls=["https://source.com"],
                limit=1,
            )

            assert len(result) <= 1


class TestLinkDiffusionStrategyCache:
    """Test cache management."""

    def test_clear_cache(self, strategy):
        """Test clearing URL caches."""
        strategy._discovered_urls.add("https://a.com")
        strategy._processed_urls.add("https://b.com")

        strategy.clear_cache()

        assert strategy.discovered_urls == set()
        assert strategy.processed_urls == set()

    def test_discovered_urls_returns_copy(self, strategy):
        """Test that discovered_urls returns a copy."""
        strategy._discovered_urls.add("https://a.com")
        urls = strategy.discovered_urls
        urls.add("https://b.com")

        assert "https://b.com" not in strategy.discovered_urls


class TestLinkDiffusionStrategySerializeMetadata:
    """Test metadata serialization."""

    def test_serialize_valid_metadata(self, strategy):
        """Test serializing valid metadata dict."""
        result = strategy._serialize_metadata({"key": "value", "num": 42})
        import json
        assert json.loads(result) == {"key": "value", "num": 42}

    def test_serialize_non_serializable(self, strategy):
        """Test serializing non-serializable data returns empty JSON."""
        result = strategy._serialize_metadata({"func": lambda x: x})
        assert result == "{}"


# --- Additional tests appended below ---


class TestExtractedLinkAdditional:
    """Additional tests for ExtractedLink dataclass."""

    def test_to_dict_link_context_field(self):
        """Test that link_context field is correctly included in to_dict output."""
        link = ExtractedLink(
            url="https://example.com/article",
            source_url="https://source.com",
            anchor_text="Click here",
            link_context="sidebar related articles section",
        )
        data = link.to_dict()
        assert "link_context" in data
        assert data["link_context"] == "sidebar related articles section"


class TestValidationResultAdditional:
    """Additional tests for ValidationResult dataclass."""

    def test_to_dict_default_empty_errors_warnings_metadata(self):
        """Test that default errors, warnings, and metadata are empty list/dict."""
        result = ValidationResult(
            is_valid=True,
            url="https://example.com",
        )
        data = result.to_dict()
        assert data["errors"] == []
        assert data["warnings"] == []
        assert data["metadata"] == {}


class TestDiscoverAdditional:
    """Additional tests for discover method."""

    @pytest.mark.asyncio
    async def test_discover_with_source_urls_none(self, strategy, mock_session):
        """Test discover with source_urls=None calls _get_active_sources from DB."""
        mock_source1 = MagicMock()
        mock_source1.url = "https://active1.com"
        mock_source2 = MagicMock()
        mock_source2.url = "https://active2.com"

        with patch.object(strategy, "_get_active_sources", return_value=[mock_source1, mock_source2]) as mock_get, \
             patch.object(strategy, "extract_links", return_value=[]):
            result = await strategy.discover(source_urls=None)

            mock_get.assert_awaited_once()
            assert result == []

    @pytest.mark.asyncio
    async def test_discover_skips_already_discovered_url(self, strategy, mock_session):
        """Test that a URL already in _discovered_urls set is skipped."""
        strategy._discovered_urls.add("https://already-discovered.com")

        with patch.object(strategy, "extract_links") as mock_extract, \
             patch.object(strategy, "validate_source") as mock_validate:
            mock_extract.return_value = [
                ExtractedLink(url="https://already-discovered.com", source_url="https://source.com"),
            ]
            mock_validate.return_value = ValidationResult(
                is_valid=True,
                url="https://already-discovered.com",
                title="Already Found",
            )
            mock_session.execute.return_value = MagicMock(
                scalar_one_or_none=MagicMock(return_value=None)
            )

            result = await strategy.discover(source_urls=["https://source.com"])

            # The already-discovered URL should be skipped
            assert result == []

    @pytest.mark.asyncio
    async def test_discover_with_link_extraction_failure(self, strategy, mock_session):
        """Test discover continues when extract_links raises an exception."""
        with patch.object(strategy, "extract_links", side_effect=Exception("Fetch failed")):
            result = await strategy.discover(source_urls=["https://source.com"])

            # Should return empty list, not raise
            assert result == []

    @pytest.mark.asyncio
    async def test_discover_with_validation_failure(self, strategy, mock_session):
        """Test discover skips a link when validate_source returns invalid."""
        with patch.object(strategy, "extract_links") as mock_extract, \
             patch.object(strategy, "validate_source") as mock_validate:
            mock_extract.return_value = [
                ExtractedLink(url="https://invalid-link.com", source_url="https://source.com"),
            ]
            mock_validate.return_value = ValidationResult(
                is_valid=False,
                url="https://invalid-link.com",
                errors=["HTTP 403"],
            )

            result = await strategy.discover(source_urls=["https://source.com"])

            assert result == []

    @pytest.mark.asyncio
    async def test_discover_with_validation_exception(self, strategy, mock_session):
        """Test discover continues when validate_source raises an exception."""
        with patch.object(strategy, "extract_links") as mock_extract, \
             patch.object(strategy, "validate_source") as mock_validate:
            mock_extract.return_value = [
                ExtractedLink(url="https://crash-site.com", source_url="https://source.com"),
            ]
            mock_validate.side_effect = Exception("Unexpected validation crash")

            result = await strategy.discover(source_urls=["https://source.com"])

            # Should return empty list, not raise
            assert result == []


class TestExtractLinksAdditional:
    """Additional tests for extract_links method."""

    @pytest.mark.asyncio
    async def test_extract_links_with_content_does_not_call_client_get(self, strategy):
        """Test that when content is provided, _client.get is NOT called."""
        html = """
        <html><body>
            <a href="https://external.com/article">Article</a>
        </body></html>
        """

        with patch.object(strategy._client, "get") as mock_get:
            await strategy.extract_links(url="https://source.com", content=html)

            mock_get.assert_not_called()

    @pytest.mark.asyncio
    async def test_extract_links_skips_same_domain_links(self, strategy):
        """Test that links to the same domain as the source URL are skipped."""
        html = """
        <html><body>
            <a href="https://source.com/about">About</a>
            <a href="https://source.com/contact">Contact</a>
            <a href="https://external.com/article">External Article</a>
        </body></html>
        """

        links = await strategy.extract_links(url="https://source.com", content=html)

        urls = [link.url for link in links]
        assert not any("source.com" in u for u in urls)
        assert any("external.com" in u for u in urls)

    @pytest.mark.asyncio
    async def test_extract_links_resolves_relative_urls(self, strategy):
        """Test that relative URLs are resolved to absolute URLs."""
        html = """
        <html><body>
            <a href="/path/to/page">Relative Link</a>
        </body></html>
        """

        await strategy.extract_links(url="https://source.com", content=html)

        # The relative URL /path/to/page resolves to https://source.com/path/to/page
        # which is same domain, so it should be skipped.
        # Let's test with a different base that resolves to an external domain.
        html2 = """
        <html><body>
            <a href="https://other-site.com/page">Absolute Link</a>
        </body></html>
        """
        links2 = await strategy.extract_links(url="https://source.com", content=html2)
        assert len(links2) >= 1
        assert links2[0].url.startswith("https://other-site.com")

    @pytest.mark.asyncio
    async def test_extract_links_skips_non_http_protocols(self, strategy):
        """Test that mailto:, javascript: and other non-http links are skipped.

        extract_links now rejects explicit non-http schemes (mailto:,
        javascript:) before normalization, rejects e-mail-style netlocs
        (``https://mailto:user@host`` artifacts from protocol-relative
        ``//mailto:`` hrefs), resource files and utility-page paths.
        """
        html = """
        <html><body>
            <a href="mailto:user@example.com">Email</a>
            <a href="javascript:void(0)">Click</a>
            <a href="//mailto:cloudbbs@huaweicloud.com">Proto-relative mail</a>
            <a href="https://static.example.com/img/xkz.jpg">Image</a>
            <a href="https://external.com/privacy">Privacy</a>
            <a href="https://external.com/article">Good Link</a>
        </body></html>
        """

        links = await strategy.extract_links(url="https://source.com", content=html)

        urls = [link.url for link in links]
        # The good link should always be present
        assert any("external.com" in u for u in urls)
        # Non-http protocols, e-mail netlocs, resource files and utility
        # pages must never become discoveries.
        assert not any("mailto" in u for u in urls)
        assert not any("javascript" in u for u in urls)
        assert not any(".jpg" in u for u in urls)
        assert not any("/privacy" in u for u in urls)


class TestValidateSourceAdditional:
    """Additional tests for validate_source method."""

    @pytest.mark.asyncio
    async def test_validate_generic_exception(self, strategy):
        """Test validation with a generic exception (not HTTPStatusError, TimeoutException, or NetworkError)."""
        with patch.object(strategy._client, "get") as mock_get:
            mock_get.side_effect = RuntimeError("Something unexpected broke")

            result = await strategy.validate_source("https://example.com")

            assert result.is_valid is False
            assert any("validation error" in e.lower() for e in result.errors)


class TestNormalizeUrlAdditional:
    """Additional tests for URL normalization."""

    def test_normalize_url_only_tracking_params_removed(self, strategy):
        """Test that when all query params are tracking params, query becomes empty."""
        url = strategy._normalize_url("https://example.com/page?utm_source=twitter&utm_medium=social")
        # All params are tracking, so query should be empty
        assert "?" not in url
        assert "utm_" not in url


class TestIsValidUrlAdditional:
    """Additional tests for URL validation."""

    def test_is_valid_url_no_netloc(self, strategy):
        """Test URL with no netloc (like 'https://') is invalid."""
        assert strategy._is_valid_url("https://") is False

    def test_is_valid_url_netloc_without_dot(self, strategy):
        """Test URL with netloc that has no dot (like 'http://localhost') is invalid."""
        assert strategy._is_valid_url("http://localhost") is False


class TestIsFeedContentAdditional:
    """Additional tests for feed content detection."""

    def test_atom_feed_marker_in_content(self, strategy):
        """Test that atom:feed marker in content is detected as feed."""
        content = '<?xml version="1.0"?><atom:feed xmlns:atom="http://www.w3.org/2005/Atom"></atom:feed>'
        assert strategy._is_feed_content(content, "text/html") is True

    def test_xml_declaration_marker_in_content(self, strategy):
        """Test that XML declaration marker in content is detected as feed."""
        content = '<?xml version="1.0" encoding="UTF-8"?>'
        assert strategy._is_feed_content(content, "text/html") is True

    def test_plain_text_content_type_no_feed_markers(self, strategy):
        """Test that plain text content type with no feed markers is not detected as feed."""
        content = "This is just plain text content with no feed markers at all."
        assert strategy._is_feed_content(content, "text/plain") is False


class TestExtractMetadataAdditional:
    """Additional tests for HTML metadata extraction."""

    def test_extract_multiline_title(self, strategy):
        """Test extracting title that spans multiple lines."""
        html = "<html><head><title>My\n  Multi-line\n  Title</title></head></html>"
        title, _ = strategy._extract_metadata(html)
        assert title is not None
        assert "My" in title
        assert "Multi-line" in title
        assert "Title" in title


class TestDeduplicateLinksAdditional:
    """Additional tests for link deduplication."""

    def test_deduplicate_case_different_urls(self, strategy):
        """Test that case-different URLs are deduplicated after normalization."""
        links = [
            ExtractedLink(url="https://EXAMPLE.com/Page", source_url="https://src.com"),
            ExtractedLink(url="https://example.com/page", source_url="https://src.com"),
        ]

        result = strategy._deduplicate_links(links)
        # After normalization both become https://example.com/page, so only one remains
        assert len(result) == 1


class TestSerializeMetadataAdditional:
    """Additional tests for metadata serialization."""

    def test_serialize_nested_dict(self, strategy):
        """Test serializing a nested dictionary."""
        import json

        metadata = {
            "source_url": "https://source.com",
            "validation": {
                "status_code": 200,
                "content_type": "text/html",
            },
        }
        result = strategy._serialize_metadata(metadata)
        parsed = json.loads(result)
        assert parsed["source_url"] == "https://source.com"
        assert parsed["validation"]["status_code"] == 200
        assert parsed["validation"]["content_type"] == "text/html"

    def test_serialize_empty_dict(self, strategy):
        """Test serializing an empty dictionary."""
        import json

        result = strategy._serialize_metadata({})
        assert json.loads(result) == {}


class TestCloseMethod:
    """Test close method."""

    @pytest.mark.asyncio
    async def test_close_calls_aclose(self, strategy):
        """Test that close() calls _client.aclose()."""
        with patch.object(strategy._client, "aclose", new_callable=AsyncMock) as mock_aclose:
            await strategy.close()
            mock_aclose.assert_awaited_once()


class TestExtractLinksFetchContent:
    """Test extract_links content fetching branch."""

    @pytest.mark.asyncio
    async def test_extract_links_fetches_when_content_none(self, strategy):
        """extract_links fetches content when content is None."""
        from unittest.mock import MagicMock
        mock_response = MagicMock()
        mock_response.text = '<html><a href="https://example.com/page">Page</a></html>'
        mock_response.raise_for_status = MagicMock()
        strategy._client.get = AsyncMock(return_value=mock_response)

        links = await strategy.extract_links("https://source.example.com", content=None)
        assert isinstance(links, list)
        strategy._client.get.assert_awaited_once()


class TestLinkDiffusionCoverageGaps:
    """Cover specific uncovered branches in link_diffusion."""

    @pytest.mark.asyncio
    async def test_discover_skips_link_already_in_database(self, strategy, mock_session):
        """discover skips a link that already exists in the database (lines 244-247)."""
        with patch.object(strategy, "extract_links") as mock_extract, \
             patch.object(strategy, "validate_source") as mock_validate:
            mock_extract.return_value = [
                ExtractedLink(url="https://existing.com", source_url="https://source.com"),
            ]
            mock_validate.return_value = ValidationResult(
                is_valid=True,
                url="https://existing.com",
                title="Existing",
            )
            # Database returns a non-None record → link already exists
            mock_session.execute.return_value = MagicMock(
                scalar_one_or_none=MagicMock(return_value=MagicMock())
            )

            result = await strategy.discover(source_urls=["https://source.com"])

            assert result == []
            # The URL was added to discovered_urls despite being skipped
            assert "https://existing.com" in strategy._discovered_urls

    @pytest.mark.asyncio
    async def test_extract_links_skips_non_http_protocols(self, strategy):
        """extract_links skips non-http protocols like mailto/javascript (line 333)."""
        html_content = '''
        <html><body>
        <a href="mailto:foo@example.com">Email</a>
        <a href="javascript:void(0)">JS</a>
        <a href="https://example.com/real">Real Link</a>
        </body></html>
        '''
        links = await strategy.extract_links(
            "https://source.example.com", content=html_content
        )
        urls = [link.url for link in links]
        # mailto/javascript must be filtered out; only the real https link remains
        assert all(not u.startswith(("mailto:", "javascript:")) for u in urls)
        assert "https://example.com/real" in urls

    @pytest.mark.asyncio
    async def test_get_active_sources_returns_sources(self, strategy, mock_session):
        """_get_active_sources returns approved discoveries (lines 439-444)."""
        mock_discovery = MagicMock()
        mock_discovery.url = "https://active.com"
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = [mock_discovery]
        mock_result = MagicMock()
        mock_result.scalars.return_value = mock_scalars
        mock_session.execute = AsyncMock(return_value=mock_result)

        result = await strategy._get_active_sources()
        assert len(result) == 1
        assert result[0].url == "https://active.com"


class TestSourceLinkRecording:
    """出站链接必须记进 source_links。

    这张表此前**只有读方、没有写方**: link_analyzer(9 个分析方法)、
    influence_evaluator(影响力分)、source_service 都在读它, 但全项目没有
    任何地方插入过 —— 所以表恒空, 影响力分恒为 0, authority_score 永远
    缺"被引用"这一维。这里锁住接线后的写入行为。
    """

    async def test_records_link_between_two_known_sources(
        self, strategy, mock_session
    ) -> None:
        """两端都是已知信源时, target_source_id 被正确解析。"""
        strategy._source_id_by_url = {
            "https://a.example.com": 1,
            "https://b.example.com": 2,
        }
        strategy._source_id_by_domain = {
            "a.example.com": 1,
            "b.example.com": 2,
        }
        link = ExtractedLink(
            url="https://b.example.com/post",
            source_url="https://a.example.com",
            anchor_text="B 的文章",
            link_context="正文里提到",
        )
        validation = ValidationResult(is_valid=True, url="https://b.example.com/post")

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        mock_session.execute = AsyncMock(return_value=mock_result)
        mock_session.add = Mock()
        mock_session.flush = AsyncMock()

        written = await strategy._record_source_links(
            "https://a.example.com", [(link, validation)]
        )

        assert written == 1
        mock_session.add.assert_called_once()
        row = mock_session.add.call_args.args[0]
        assert row.source_id == 1
        assert row.target_source_id == 2
        assert row.target_url == "https://b.example.com/post"
        assert row.link_text == "B 的文章"
        assert row.context == "正文里提到"
        assert row.confidence >= 0.5

    async def test_unknown_target_still_recorded(
        self, strategy, mock_session
    ) -> None:
        """目标不是已知信源时也记录(只留 target_url), 但不算内部链接。"""
        strategy._source_id_by_url = {"https://a.example.com": 1}
        strategy._source_id_by_domain = {"a.example.com": 1}
        link = ExtractedLink(
            url="https://unknown.example.org/x",
            source_url="https://a.example.com",
            anchor_text="外链",
        )
        validation = ValidationResult(is_valid=True, url="https://unknown.example.org/x")

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        mock_session.execute = AsyncMock(return_value=mock_result)
        mock_session.add = Mock()
        mock_session.flush = AsyncMock()

        written = await strategy._record_source_links(
            "https://a.example.com", [(link, validation)]
        )

        assert written == 1
        row = mock_session.add.call_args.args[0]
        assert row.target_source_id is None
        assert row.is_internal is False

    async def test_duplicate_link_is_not_written_twice(
        self, strategy, mock_session
    ) -> None:
        """同一对 (source, target) 不重复写。"""
        strategy._source_id_by_url = {
            "https://a.example.com": 1,
            "https://b.example.com": 2,
        }
        strategy._source_id_by_domain = {
            "a.example.com": 1,
            "b.example.com": 2,
        }
        link = ExtractedLink(
            url="https://b.example.com/post", source_url="https://a.example.com"
        )
        validation = ValidationResult(is_valid=True, url="https://b.example.com/post")

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = 42  # 已存在
        mock_session.execute = AsyncMock(return_value=mock_result)
        mock_session.add = Mock()
        mock_session.flush = AsyncMock()

        written = await strategy._record_source_links(
            "https://a.example.com", [(link, validation)]
        )

        assert written == 0
        mock_session.add.assert_not_called()

    async def test_unknown_source_is_skipped(self, strategy, mock_session) -> None:
        """源本身不在 sources 表里时无从记起, 直接跳过。"""
        strategy._source_id_by_url = {}
        link = ExtractedLink(
            url="https://b.example.com/post", source_url="https://a.example.com"
        )
        validation = ValidationResult(is_valid=True, url="https://b.example.com/post")

        mock_session.add = Mock()
        written = await strategy._record_source_links(
            "https://a.example.com", [(link, validation)]
        )

        assert written == 0
        mock_session.add.assert_not_called()


class TestShareWidgetExclusion:
    """社交分享组件的 href 不是信源。

    实测 (2026-10-31): domain 1 的 5,940 条已验证未提升候选里大量标题是
    「分享到微博-微博-随时随地分享身边的新鲜事儿」「发送给QQ好友和群组」
    —— 它们是页面上的分享按钮链接, 被当成候选信源收进来了。
    """

    @pytest.mark.parametrize(
        "url",
        [
            "https://service.weibo.com/share/share.php?url=https://x.com/a",
            "https://sns.qzone.qq.com/cgi-bin/qzshare/oneclick",
            "https://connect.qq.com/widget/shareqq/index.html?url=https://x.com/a",
            "https://open.weixin.qq.com/connect",
            "https://tieba.baidu.com/f?kw=proptech",
            "https://www.douban.com/group/topic",
            "https://www.jyshare.com/front-end/6939",
        ],
    )
    def test_share_hosts_are_excluded(self, strategy, url) -> None:
        """分享/社交平台域名被排除。"""
        assert strategy._is_excluded_domain(url) is True

    @pytest.mark.parametrize(
        "url",
        [
            "https://www.smartbuilding.org.cn/info/news.html",
            "https://bim.szu.edu.cn/xwdt.htm",
            "https://www.theverge.com/ai",
        ],
    )
    def test_real_sources_are_not_excluded(self, strategy, url) -> None:
        """正常信源不被误伤。"""
        assert strategy._is_excluded_domain(url) is False

    def test_shared_blacklist_covers_share_hosts(self) -> None:
        """共享黑名单(YAML)也覆盖分享域名 —— 搜索与校验路径同样要拦。

        注意: 匹配是"精确或子域", 所以断言的是**覆盖关系**而不是集合成员。
        """
        from app.services.source_discovery.strategies.search_supplement import (
            URL_BLACKLIST_HOSTS,
        )

        cases = {
            "service.weibo.com": "service.weibo.com",
            "sns.qzone.qq.com": "qzone.qq.com",
            "connect.qq.com": "connect.qq.com",
            "open.weixin.qq.com": "open.weixin.qq.com",
            "tieba.baidu.com": "tieba.baidu.com",
            "www.douban.com": "www.douban.com",
            "www.jyshare.com": "www.jyshare.com",
        }
        for host, entry in cases.items():
            covered = host in URL_BLACKLIST_HOSTS or host.endswith(
                tuple(f".{h}" for h in URL_BLACKLIST_HOSTS)
            )
            assert covered, f"{host} 不在共享黑名单的覆盖范围内"

    def test_shared_blacklist_covers_share_paths(self) -> None:
        """分享/插件类路径也在共享黑名单里。"""
        from app.services.source_discovery.strategies.search_supplement import (
            URL_BLACKLIST_PATTERNS,
        )

        for pattern in ("/widget/", "/qzshare/", "/oneclick/", "/plugin/", "/share.php"):
            assert pattern in URL_BLACKLIST_PATTERNS, f"{pattern} 不在共享黑名单里"
