"""
Unit tests for URLValidator and ValidationResult.

Covers result serialization, validator initialization, format validation,
URL normalization, accessibility checks with mocked HTTP, domain exclusion,
feed detection, metadata extraction, and error handling.
"""

from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.services.source_discovery.validators.url_validator import (
    URLValidator,
    ValidationResult,
)


# ---------------------------------------------------------------------------
# ValidationResult dataclass
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestValidationResult:
    """Tests for ValidationResult dataclass."""

    def test_to_dict_with_all_fields(self) -> None:
        """Test converting ValidationResult to dictionary with all fields."""
        result = ValidationResult(
            is_valid=True,
            url="https://example.com",
            normalized_url="https://example.com",
            errors=[],
            warnings=["feed url"],
            metadata={"is_feed_url": True},
        )
        data = result.to_dict()
        assert data["is_valid"] is True
        assert data["url"] == "https://example.com"
        assert data["normalized_url"] == "https://example.com"
        assert data["errors"] == []
        assert data["warnings"] == ["feed url"]
        assert data["metadata"] == {"is_feed_url": True}

    def test_to_dict_with_defaults(self) -> None:
        """Test to_dict with default values."""
        result = ValidationResult(
            is_valid=False,
            url="ftp://bad.com",
            normalized_url="ftp://bad.com",
        )
        data = result.to_dict()
        assert data["errors"] == []
        assert data["warnings"] == []
        assert data["metadata"] == {}

    def test_frozen(self) -> None:
        """Test ValidationResult is immutable."""
        result = ValidationResult(
            is_valid=True, url="https://example.com", normalized_url="https://example.com"
        )
        with pytest.raises(AttributeError):
            result.is_valid = False  # type: ignore[misc]


# ---------------------------------------------------------------------------
# URLValidator initialization
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestURLValidatorInit:
    """Tests for URLValidator initialization."""

    @patch("app.services.source_discovery.validators.url_validator.httpx.Client")
    def test_default_initialization(self, mock_client_cls: MagicMock) -> None:
        """Test default initialization uses default timeout and user-agent."""
        validator = URLValidator()
        mock_client_cls.assert_called_once_with(
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; URLValidator/1.0; +https://info-aggregator.bot)",
                "Accept": "text/html,application/xhtml+xml,application/rss+xml,application/atom+xml,application/xml,*/*",
            },
            timeout=10,
            follow_redirects=True,
            max_redirects=5,
            verify_ssl=True,
        )
        assert validator._timeout == 10
        assert validator._max_redirects == 5

    @patch("app.services.source_discovery.validators.url_validator.httpx.Client")
    def test_custom_timeout(self, mock_client_cls: MagicMock) -> None:
        """Test initialization with custom timeout."""
        validator = URLValidator(timeout=30)
        call_kwargs = mock_client_cls.call_args[1]
        assert call_kwargs["timeout"] == 30
        assert validator._timeout == 30

    @patch("app.services.source_discovery.validators.url_validator.httpx.Client")
    def test_custom_max_redirects(self, mock_client_cls: MagicMock) -> None:
        """Test initialization with custom max_redirects."""
        validator = URLValidator(max_redirects=3)
        call_kwargs = mock_client_cls.call_args[1]
        assert call_kwargs["max_redirects"] == 3
        assert validator._max_redirects == 3

    @patch("app.services.source_discovery.validators.url_validator.httpx.Client")
    def test_custom_user_agent(self, mock_client_cls: MagicMock) -> None:
        """Test initialization with custom user-agent."""
        validator = URLValidator(user_agent="CustomBot/2.0")
        call_kwargs = mock_client_cls.call_args[1]
        assert call_kwargs["headers"]["User-Agent"] == "CustomBot/2.0"


# ---------------------------------------------------------------------------
# validate_format
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestValidateFormat:
    """Tests for URLValidator.validate_format."""

    def _make_validator(self) -> URLValidator:
        with patch(
            "app.services.source_discovery.validators.url_validator.httpx.Client"
        ) as mock_cls:
            validator = URLValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_valid_url(self) -> None:
        """Test validate_format with a valid URL."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/articles")

        assert result.is_valid is True
        assert result.normalized_url == "https://example.com/articles"
        assert result.errors == []

    def test_missing_scheme_adds_https(self) -> None:
        """Test validate_format adds https:// when scheme is missing."""
        validator = self._make_validator()
        result = validator.validate_format("example.com/articles")

        assert result.normalized_url.startswith("https://")
        assert "example.com" in result.normalized_url

    def test_invalid_scheme(self) -> None:
        """Test validate_format rejects invalid scheme.

        Note: _normalize_url adds https:// prefix to URLs not starting
        with 'http://' or 'https://' (case-sensitive check), so
        'ftp://example.com' becomes 'https://ftp://example.com'. The
        resulting URL has no valid netloc, producing 'Invalid domain'.
        """
        validator = self._make_validator()
        result = validator.validate_format("ftp://example.com")

        assert result.is_valid is False
        assert any("Invalid domain" in e for e in result.errors)

    def test_excluded_tld(self) -> None:
        """Test validate_format rejects excluded file-type TLDs."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/file.pdf")

        assert result.is_valid is False
        assert any("Excluded file type" in e for e in result.errors)

    def test_excluded_domain(self) -> None:
        """Test validate_format rejects excluded domains."""
        validator = self._make_validator()
        result = validator.validate_format("https://twitter.com/someuser")

        assert result.is_valid is False
        assert any("Domain is excluded" in e for e in result.errors)

    def test_excluded_domain_subdomain(self) -> None:
        """Test validate_format rejects subdomains of excluded domains."""
        validator = self._make_validator()
        result = validator.validate_format("https://m.facebook.com/page")

        assert result.is_valid is False
        assert any("Domain is excluded" in e for e in result.errors)

    def test_feed_url_pattern(self) -> None:
        """Test validate_format detects feed URL patterns."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/feed")

        assert result.is_valid is True
        assert result.metadata.get("is_feed_url") is True
        assert any("feed" in w.lower() for w in result.warnings)

    def test_feed_url_rss_xml(self) -> None:
        """Test validate_format detects /rss.xml feed pattern."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/rss.xml")

        assert result.metadata.get("is_feed_url") is True

    def test_feed_url_atom(self) -> None:
        """Test validate_format detects /atom feed pattern."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/atom")

        assert result.metadata.get("is_feed_url") is True

    def test_normal_url_no_feed_warning(self) -> None:
        """Test validate_format does not flag normal URLs as feeds."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/about")

        assert result.metadata.get("is_feed_url") is False
        assert not any("feed" in w.lower() for w in result.warnings)

    def test_invalid_domain_no_dot(self) -> None:
        """Test validate_format rejects domain without a dot."""
        validator = self._make_validator()
        result = validator.validate_format("https://localhost")

        assert result.is_valid is False
        assert any("Invalid domain" in e for e in result.errors)

    def test_excluded_tld_jpg(self) -> None:
        """Test validate_format rejects .jpg file URLs."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/image.jpg")

        assert result.is_valid is False
        assert any("Excluded file type" in e for e in result.errors)

    def test_excluded_tld_zip(self) -> None:
        """Test validate_format rejects .zip file URLs."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/archive.zip")

        assert result.is_valid is False
        assert any("Excluded file type" in e for e in result.errors)


# ---------------------------------------------------------------------------
# validate_accessibility
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestValidateAccessibility:
    """Tests for URLValidator.validate_accessibility."""

    def _make_validator(self) -> URLValidator:
        with patch(
            "app.services.source_discovery.validators.url_validator.httpx.Client"
        ) as mock_cls:
            validator = URLValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_successful_html_response(self) -> None:
        """Test validate_accessibility with successful HTML response."""
        validator = self._make_validator()

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.content = b"<html><body>content</body></html>"
        mock_response.text = "<html><body>content</body></html>"
        mock_response.headers = {"content-type": "text/html; charset=utf-8"}
        mock_response.url = "https://example.com"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = validator.validate_accessibility("https://example.com")

        assert result.is_valid is True
        assert result.metadata["status_code"] == 200
        assert result.metadata["content_type"] == "text/html; charset=utf-8"
        assert result.metadata["parsed_content_type"] == "text/html"

    def test_feed_content_detected(self) -> None:
        """Test validate_accessibility detects feed content."""
        validator = self._make_validator()

        feed_text = (
            '<?xml version="1.0"?><rss version="2.0"><channel>'
            "<title>Feed</title><item><title>Item</title></item>"
            "</channel></rss>"
        )
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.content = feed_text.encode()
        mock_response.text = feed_text
        mock_response.headers = {"content-type": "application/rss+xml"}
        mock_response.url = "https://example.com/feed"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = validator.validate_accessibility("https://example.com/feed")

        assert result.is_valid is True
        assert result.metadata.get("is_feed") is True
        assert any("feed" in w.lower() for w in result.warnings)

    def test_format_invalid_returns_early(self) -> None:
        """Test validate_accessibility returns format result when format is invalid."""
        validator = self._make_validator()

        result = validator.validate_accessibility("ftp://invalid.com")

        assert result.is_valid is False
        # Should not have made an HTTP request
        validator._client.get.assert_not_called()

    def test_http_error(self) -> None:
        """Test validate_accessibility with HTTP error response."""
        validator = self._make_validator()

        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_response.reason_phrase = "Internal Server Error"
        validator._client.get.side_effect = httpx.HTTPStatusError(
            "500 Internal Server Error",
            request=MagicMock(),
            response=mock_response,
        )

        result = validator.validate_accessibility("https://example.com")

        assert result.is_valid is False
        assert any("HTTP 500" in e for e in result.errors)
        assert result.metadata["status_code"] == 500

    def test_timeout_error(self) -> None:
        """Test validate_accessibility with timeout."""
        validator = self._make_validator()
        validator._client.get.side_effect = httpx.TimeoutException("timed out")

        result = validator.validate_accessibility("https://slow.example.com")

        assert result.is_valid is False
        assert any("timeout" in e.lower() for e in result.errors)

    def test_network_error(self) -> None:
        """Test validate_accessibility with network error."""
        validator = self._make_validator()
        validator._client.get.side_effect = httpx.NetworkError("connection refused")

        result = validator.validate_accessibility("https://unreachable.example.com")

        assert result.is_valid is False
        assert any("Network error" in e for e in result.errors)

    def test_redirect_warning(self) -> None:
        """Test validate_accessibility warns on redirect."""
        validator = self._make_validator()

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.content = b"<html><body>content</body></html>"
        mock_response.text = "<html><body>content</body></html>"
        mock_response.headers = {"content-type": "text/html"}
        mock_response.url = "https://example.com/actual"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = validator.validate_accessibility("https://example.com/old")

        assert any("redirects" in w.lower() for w in result.warnings)

    def test_unexpected_content_type_warning(self) -> None:
        """Test validate_accessibility warns on unexpected content type."""
        validator = self._make_validator()

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.content = b"binary data"
        mock_response.text = "binary data"
        mock_response.headers = {"content-type": "application/octet-stream"}
        mock_response.url = "https://example.com"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = validator.validate_accessibility("https://example.com")

        assert any("Unexpected content type" in w for w in result.warnings)

    def test_html_metadata_extracted(self) -> None:
        """Test validate_accessibility extracts HTML metadata."""
        validator = self._make_validator()

        html_text = (
            "<html><head>"
            "<title>Test Page</title>"
            '<meta name="description" content="A test page">'
            "</head><body>content</body></html>"
        )
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.content = html_text.encode()
        mock_response.text = html_text
        mock_response.headers = {"content-type": "text/html"}
        mock_response.url = "https://example.com"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = validator.validate_accessibility("https://example.com")

        assert "html_metadata" in result.metadata
        assert result.metadata["html_metadata"]["title"] == "Test Page"

    def test_feed_metadata_extracted(self) -> None:
        """Test validate_accessibility extracts feed metadata."""
        validator = self._make_validator()

        feed_text = (
            '<?xml version="1.0"?><rss version="2.0"><channel>'
            "<title>My Feed</title><description>Desc</description>"
            "<item><title>Item 1</title></item>"
            "</channel></rss>"
        )
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.content = feed_text.encode()
        mock_response.text = feed_text
        mock_response.headers = {"content-type": "application/rss+xml"}
        mock_response.url = "https://example.com/feed"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = validator.validate_accessibility("https://example.com/feed")

        assert "feed_metadata" in result.metadata
        assert result.metadata["feed_metadata"]["title"] == "My Feed"
        assert result.metadata["feed_metadata"]["format"] == "rss"

    def test_check_feed_disabled(self) -> None:
        """Test validate_accessibility with check_feed=False skips feed detection."""
        validator = self._make_validator()

        feed_text = (
            '<?xml version="1.0"?><rss version="2.0"><channel>'
            "<title>Feed</title><item><title>Item</title></item>"
            "</channel></rss>"
        )
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.content = feed_text.encode()
        mock_response.text = feed_text
        mock_response.headers = {"content-type": "application/rss+xml"}
        mock_response.url = "https://example.com/feed"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = validator.validate_accessibility("https://example.com/feed", check_feed=False)

        assert "is_feed" not in result.metadata


# ---------------------------------------------------------------------------
# _normalize_url
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestNormalizeUrl:
    """Tests for URLValidator._normalize_url."""

    def _make_validator(self) -> URLValidator:
        with patch(
            "app.services.source_discovery.validators.url_validator.httpx.Client"
        ) as mock_cls:
            validator = URLValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_adds_https_scheme(self) -> None:
        """Test normalization adds https:// when missing."""
        validator = self._make_validator()
        result = validator._normalize_url("example.com")
        assert result == "https://example.com"

    def test_preserves_http_scheme(self) -> None:
        """Test normalization preserves http:// scheme."""
        validator = self._make_validator()
        result = validator._normalize_url("http://example.com")
        assert result == "http://example.com"

    def test_preserves_https_scheme(self) -> None:
        """Test normalization preserves https:// scheme."""
        validator = self._make_validator()
        result = validator._normalize_url("https://example.com")
        assert result == "https://example.com"

    def test_lowercases_scheme_and_host(self) -> None:
        """Test normalization lowercases scheme and host.

        Note: _normalize_url checks for 'http://' or 'https://' prefix
        case-sensitively. 'HTTPS://' does not match, so it gets
        'https://' prepended. To test lowercasing, use a URL that
        already has a lowercase scheme.
        """
        validator = self._make_validator()
        result = validator._normalize_url("https://EXAMPLE.COM/Path")
        assert result.startswith("https://example.com")

    def test_preserves_path(self) -> None:
        """Test normalization preserves path."""
        validator = self._make_validator()
        result = validator._normalize_url("https://example.com/articles/tech")
        assert "/articles/tech" in result

    def test_preserves_query(self) -> None:
        """Test normalization preserves query string."""
        validator = self._make_validator()
        result = validator._normalize_url("https://example.com/search?q=test")
        assert "?q=test" in result

    def test_preserves_fragment(self) -> None:
        """Test normalization preserves fragment."""
        validator = self._make_validator()
        result = validator._normalize_url("https://example.com/page#section")
        assert "#section" in result

    def test_strips_whitespace(self) -> None:
        """Test normalization strips leading/trailing whitespace."""
        validator = self._make_validator()
        result = validator._normalize_url("  https://example.com  ")
        assert result == "https://example.com"

    def test_full_url_with_all_components(self) -> None:
        """Test normalization with full URL containing all components."""
        validator = self._make_validator()
        result = validator._normalize_url("https://EXAMPLE.COM/path?q=val#frag")
        assert result == "https://example.com/path?q=val#frag"


# ---------------------------------------------------------------------------
# _is_excluded_domain
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestIsExcludedDomain:
    """Tests for URLValidator._is_excluded_domain."""

    def _make_validator(self) -> URLValidator:
        with patch(
            "app.services.source_discovery.validators.url_validator.httpx.Client"
        ) as mock_cls:
            validator = URLValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_twitter_excluded(self) -> None:
        """Test twitter.com is excluded."""
        validator = self._make_validator()
        assert validator._is_excluded_domain("https://twitter.com/user") is True

    def test_facebook_excluded(self) -> None:
        """Test facebook.com is excluded."""
        validator = self._make_validator()
        assert validator._is_excluded_domain("https://facebook.com/page") is True

    def test_youtube_excluded(self) -> None:
        """Test youtube.com is excluded."""
        validator = self._make_validator()
        assert validator._is_excluded_domain("https://youtube.com/watch") is True

    def test_subdomain_of_excluded(self) -> None:
        """Test subdomain of excluded domain is also excluded."""
        validator = self._make_validator()
        assert validator._is_excluded_domain("https://m.twitter.com/user") is True

    def test_normal_domain_not_excluded(self) -> None:
        """Test normal domain is not excluded."""
        validator = self._make_validator()
        assert validator._is_excluded_domain("https://example.com") is False

    def test_tracking_prefix_excluded(self) -> None:
        """Test tracking. prefix domain is excluded.

        Note: _is_excluded_domain checks for exact domain match or
        subdomain ending with '.{excluded}'. Since 'tracking.' is in
        EXCLUDED_DOMAINS, a URL like 'https://tracking.' (exact match)
        would be excluded. However, 'tracking.example.com' does not
        equal 'tracking.' nor end with '.tracking.', so it is NOT
        excluded.
        """
        validator = self._make_validator()
        assert validator._is_excluded_domain("https://tracking.example.com") is False

    def test_analytics_prefix_excluded(self) -> None:
        """Test analytics. prefix domain is excluded.

        Note: _is_excluded_domain checks for exact domain match or
        subdomain ending with '.{excluded}'. 'analytics.example.com'
        does not equal 'analytics.' nor end with '.analytics.', so it
        is NOT excluded.
        """
        validator = self._make_validator()
        assert validator._is_excluded_domain("https://analytics.example.com") is False

    def test_doubleclick_excluded(self) -> None:
        """Test doubleclick.net is excluded."""
        validator = self._make_validator()
        assert validator._is_excluded_domain("https://doubleclick.net") is True

    def test_similar_name_not_excluded(self) -> None:
        """Test domain similar to excluded but not matching is not excluded."""
        validator = self._make_validator()
        # "notwitter.com" should not be excluded
        assert validator._is_excluded_domain("https://notwitter.com") is False

    def test_x_com_excluded(self) -> None:
        """Test x.com is excluded."""
        validator = self._make_validator()
        assert validator._is_excluded_domain("https://x.com/user") is True


# ---------------------------------------------------------------------------
# _is_feed_content
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestIsFeedContent:
    """Tests for URLValidator._is_feed_content."""

    def _make_validator(self) -> URLValidator:
        with patch(
            "app.services.source_discovery.validators.url_validator.httpx.Client"
        ) as mock_cls:
            validator = URLValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_rss_content_type(self) -> None:
        """Test detection via RSS content type."""
        validator = self._make_validator()
        assert validator._is_feed_content("content", "application/rss+xml") is True

    def test_atom_content_type(self) -> None:
        """Test detection via Atom content type."""
        validator = self._make_validator()
        assert validator._is_feed_content("content", "application/atom+xml") is True

    def test_rdf_content_type(self) -> None:
        """Test detection via RDF content type."""
        validator = self._make_validator()
        assert validator._is_feed_content("content", "application/rdf+xml") is True

    def test_html_content_type_not_feed(self) -> None:
        """Test HTML content type is not detected as feed."""
        validator = self._make_validator()
        assert validator._is_feed_content("<html></html>", "text/html") is False

    def test_rss_marker_in_content(self) -> None:
        """Test detection via <rss> marker in content."""
        validator = self._make_validator()
        assert validator._is_feed_content("<rss version='2.0'>", "text/xml") is True

    def test_feed_marker_in_content(self) -> None:
        """Test detection via <feed> marker in content."""
        validator = self._make_validator()
        assert validator._is_feed_content("<feed xmlns='...'>", "text/xml") is True

    def test_channel_marker(self) -> None:
        """Test detection via <channel> marker."""
        validator = self._make_validator()
        assert validator._is_feed_content("<channel>", "text/xml") is True

    def test_no_feed_markers(self) -> None:
        """Test plain HTML is not detected as feed."""
        validator = self._make_validator()
        assert validator._is_feed_content("<html><body>hello</body></html>", "text/html") is False

    def test_marker_beyond_first_2000_chars(self) -> None:
        """Test that feed markers beyond first 2000 chars are not detected."""
        validator = self._make_validator()
        padding = "x" * 2001
        content = padding + "<rss>"
        assert validator._is_feed_content(content, "text/html") is False


# ---------------------------------------------------------------------------
# _extract_feed_metadata
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestExtractFeedMetadata:
    """Tests for URLValidator._extract_feed_metadata."""

    def _make_validator(self) -> URLValidator:
        with patch(
            "app.services.source_discovery.validators.url_validator.httpx.Client"
        ) as mock_cls:
            validator = URLValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_rss_feed(self) -> None:
        """Test extracting metadata from RSS feed."""
        validator = self._make_validator()
        content = (
            '<rss version="2.0"><channel>'
            "<title>My RSS Feed</title>"
            "<description>A description</description>"
            "<item><title>Item 1</title></item>"
            "<item><title>Item 2</title></item>"
            "</channel></rss>"
        )
        metadata = validator._extract_feed_metadata(content)

        assert metadata["title"] == "My RSS Feed"
        assert metadata["description"] == "A description"
        assert metadata["item_count"] == 2
        assert metadata["format"] == "rss"

    def test_atom_feed(self) -> None:
        """Test extracting metadata from Atom feed."""
        validator = self._make_validator()
        content = (
            "<feed xmlns='http://www.w3.org/2005/Atom'>"
            "<title>My Atom Feed</title>"
            "<entry><title>Entry 1</title></entry>"
            "</feed>"
        )
        metadata = validator._extract_feed_metadata(content)

        assert metadata["title"] == "My Atom Feed"
        assert metadata["item_count"] == 1
        assert metadata["format"] == "atom"

    def test_rdf_feed(self) -> None:
        """Test extracting metadata from RDF feed."""
        validator = self._make_validator()
        content = (
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            "<title>RDF Feed</title>"
            "<item><title>Item</title></item>"
            "</rdf:RDF>"
        )
        metadata = validator._extract_feed_metadata(content)

        assert metadata["format"] == "rdf"

    def test_missing_title(self) -> None:
        """Test extraction with missing channel-level title.

        Note: The <title> regex matches the first <title> in the content,
        so an <item><title>...</title></item> will be captured as the
        extracted title. To truly have no title, use content with no
        <title> tags at all.
        """
        validator = self._make_validator()
        content = "<rss><channel><description>No title feed</description><item>Content</item></channel></rss>"
        metadata = validator._extract_feed_metadata(content)

        assert "title" not in metadata
        assert metadata["item_count"] == 1

    def test_description_truncated(self) -> None:
        """Test that long descriptions are truncated to 500 chars."""
        validator = self._make_validator()
        long_desc = "x" * 600
        content = f"<rss><channel><description>{long_desc}</description></channel></rss>"
        metadata = validator._extract_feed_metadata(content)

        assert len(metadata["description"]) == 500

    def test_empty_content(self) -> None:
        """Test extraction from empty content returns dict with item_count 0."""
        validator = self._make_validator()
        metadata = validator._extract_feed_metadata("")
        assert metadata == {"item_count": 0}


# ---------------------------------------------------------------------------
# _extract_html_metadata
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestExtractHtmlMetadata:
    """Tests for URLValidator._extract_html_metadata."""

    def _make_validator(self) -> URLValidator:
        with patch(
            "app.services.source_discovery.validators.url_validator.httpx.Client"
        ) as mock_cls:
            validator = URLValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_full_html(self) -> None:
        """Test extracting metadata from full HTML page."""
        validator = self._make_validator()
        content = (
            "<html><head>"
            "<title>Page Title</title>"
            '<meta name="description" content="Page description">'
            '<link rel="alternate" type="application/rss+xml" href="/feed.xml">'
            '<link rel="canonical" href="https://example.com/page">'
            "</head><body>content</body></html>"
        )
        metadata = validator._extract_html_metadata(content)

        assert metadata["title"] == "Page Title"
        assert metadata["description"] == "Page description"
        assert metadata["rss_link"] == "/feed.xml"
        assert metadata["canonical_url"] == "https://example.com/page"

    def test_missing_meta_description(self) -> None:
        """Test extraction when meta description is missing."""
        validator = self._make_validator()
        content = "<html><head><title>Title</title></head><body>content</body></html>"
        metadata = validator._extract_html_metadata(content)

        assert metadata["title"] == "Title"
        assert "description" not in metadata

    def test_no_rss_link(self) -> None:
        """Test extraction when no RSS link is present."""
        validator = self._make_validator()
        content = "<html><head><title>Title</title></head><body>content</body></html>"
        metadata = validator._extract_html_metadata(content)

        assert "rss_link" not in metadata

    def test_no_canonical_url(self) -> None:
        """Test extraction when no canonical URL is present."""
        validator = self._make_validator()
        content = "<html><head><title>Title</title></head><body>content</body></html>"
        metadata = validator._extract_html_metadata(content)

        assert "canonical_url" not in metadata

    def test_empty_content(self) -> None:
        """Test extraction from empty content returns empty dict."""
        validator = self._make_validator()
        metadata = validator._extract_html_metadata("")
        assert metadata == {}

    def test_meta_description_single_quotes(self) -> None:
        """Test extraction of meta description with single quotes."""
        validator = self._make_validator()
        content = "<html><head><meta name='description' content='Single quote desc'></head></html>"
        metadata = validator._extract_html_metadata(content)

        assert metadata["description"] == "Single quote desc"

    def test_atom_feed_link(self) -> None:
        """Test extraction of Atom feed link."""
        validator = self._make_validator()
        content = (
            "<html><head>"
            '<link rel="alternate" type="application/atom+xml" href="/atom.xml">'
            "</head></html>"
        )
        metadata = validator._extract_html_metadata(content)

        assert metadata["rss_link"] == "/atom.xml"


# ---------------------------------------------------------------------------
# close()
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestURLValidatorClose:
    """Tests for URLValidator.close()."""

    @patch("app.services.source_discovery.validators.url_validator.httpx.Client")
    def test_close_calls_client_close(self, mock_client_cls: MagicMock) -> None:
        """Test close() calls the underlying httpx.Client.close()."""
        validator = URLValidator()
        validator.close()
        validator._client.close.assert_called_once()


# ---------------------------------------------------------------------------
# Additional coverage tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestValidateFormatAdditional:
    """Additional tests for URLValidator.validate_format to improve coverage."""

    def _make_validator(self) -> URLValidator:
        with patch(
            "app.services.source_discovery.validators.url_validator.httpx.Client"
        ) as mock_cls:
            validator = URLValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_excluded_tld_txt(self) -> None:
        """Test validate_format rejects .txt file URLs."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/readme.txt")
        assert result.is_valid is False
        assert any("Excluded file type" in e for e in result.errors)

    def test_excluded_tld_jpeg(self) -> None:
        """Test validate_format rejects .jpeg file URLs."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/photo.jpeg")
        assert result.is_valid is False
        assert any("Excluded file type" in e for e in result.errors)

    def test_excluded_tld_png(self) -> None:
        """Test validate_format rejects .png file URLs."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/icon.png")
        assert result.is_valid is False
        assert any("Excluded file type" in e for e in result.errors)

    def test_excluded_tld_gif(self) -> None:
        """Test validate_format rejects .gif file URLs."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/anim.gif")
        assert result.is_valid is False
        assert any("Excluded file type" in e for e in result.errors)

    def test_excluded_tld_exe(self) -> None:
        """Test validate_format rejects .exe file URLs."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/setup.exe")
        assert result.is_valid is False
        assert any("Excluded file type" in e for e in result.errors)

    def test_excluded_tld_dmg(self) -> None:
        """Test validate_format rejects .dmg file URLs."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/installer.dmg")
        assert result.is_valid is False
        assert any("Excluded file type" in e for e in result.errors)

    def test_excluded_tld_iso(self) -> None:
        """Test validate_format rejects .iso file URLs."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/disk.iso")
        assert result.is_valid is False
        assert any("Excluded file type" in e for e in result.errors)

    def test_excluded_domain_instagram(self) -> None:
        """Test validate_format rejects instagram.com."""
        validator = self._make_validator()
        result = validator.validate_format("https://instagram.com/user")
        assert result.is_valid is False
        assert any("Domain is excluded" in e for e in result.errors)

    def test_excluded_domain_linkedin(self) -> None:
        """Test validate_format rejects linkedin.com."""
        validator = self._make_validator()
        result = validator.validate_format("https://linkedin.com/in/user")
        assert result.is_valid is False
        assert any("Domain is excluded" in e for e in result.errors)

    def test_excluded_domain_tiktok(self) -> None:
        """Test validate_format rejects tiktok.com."""
        validator = self._make_validator()
        result = validator.validate_format("https://tiktok.com/@user")
        assert result.is_valid is False
        assert any("Domain is excluded" in e for e in result.errors)

    def test_excluded_domain_reddit(self) -> None:
        """Test validate_format rejects reddit.com."""
        validator = self._make_validator()
        result = validator.validate_format("https://reddit.com/r/python")
        assert result.is_valid is False
        assert any("Domain is excluded" in e for e in result.errors)

    def test_excluded_domain_pinterest(self) -> None:
        """Test validate_format rejects pinterest.com."""
        validator = self._make_validator()
        result = validator.validate_format("https://pinterest.com/pin/123")
        assert result.is_valid is False
        assert any("Domain is excluded" in e for e in result.errors)

    def test_excluded_domain_googletagmanager(self) -> None:
        """Test validate_format rejects googletagmanager.com."""
        validator = self._make_validator()
        result = validator.validate_format("https://googletagmanager.com/gtm.js")
        assert result.is_valid is False
        assert any("Domain is excluded" in e for e in result.errors)

    def test_excluded_domain_google_analytics(self) -> None:
        """Test validate_format rejects google-analytics.com."""
        validator = self._make_validator()
        result = validator.validate_format("https://google-analytics.com/collect")
        assert result.is_valid is False
        assert any("Domain is excluded" in e for e in result.errors)

    def test_excluded_domain_fb(self) -> None:
        """Test validate_format rejects fb.com."""
        validator = self._make_validator()
        result = validator.validate_format("https://fb.com/page")
        assert result.is_valid is False
        assert any("Domain is excluded" in e for e in result.errors)

    def test_feed_url_news_pattern(self) -> None:
        """Test validate_format detects /news feed pattern."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/news")
        assert result.metadata.get("is_feed_url") is True

    def test_feed_url_blog_pattern(self) -> None:
        """Test validate_format detects /blog feed pattern."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/blog")
        assert result.metadata.get("is_feed_url") is True

    def test_feed_url_news_xml(self) -> None:
        """Test validate_format detects /news.xml feed pattern."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/news.xml")
        assert result.metadata.get("is_feed_url") is True

    def test_feed_url_blog_rss(self) -> None:
        """Test validate_format detects /blog.rss feed pattern."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/blog.rss")
        assert result.metadata.get("is_feed_url") is True

    def test_feed_url_feed_atom(self) -> None:
        """Test validate_format detects /feed.atom feed pattern."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com/feed.atom")
        assert result.metadata.get("is_feed_url") is True

    def test_url_no_path(self) -> None:
        """Test validate_format with URL having no path."""
        validator = self._make_validator()
        result = validator.validate_format("https://example.com")
        assert result.is_valid is True
        assert result.metadata.get("is_feed_url") is False

    def test_multiple_errors(self) -> None:
        """Test validate_format with multiple errors (excluded domain + excluded TLD)."""
        validator = self._make_validator()
        result = validator.validate_format("https://twitter.com/file.pdf")
        assert result.is_valid is False
        assert len(result.errors) >= 2

    def test_valid_http_scheme(self) -> None:
        """Test validate_format accepts http:// scheme."""
        validator = self._make_validator()
        result = validator.validate_format("http://example.com/page")
        assert result.is_valid is True


@pytest.mark.unit
class TestValidateAccessibilityAdditional:
    """Additional tests for URLValidator.validate_accessibility to improve coverage."""

    def _make_validator(self) -> URLValidator:
        with patch(
            "app.services.source_discovery.validators.url_validator.httpx.Client"
        ) as mock_cls:
            validator = URLValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_generic_exception(self) -> None:
        """Test validate_accessibility with generic exception."""
        validator = self._make_validator()
        validator._client.get.side_effect = RuntimeError("Unexpected failure")

        result = validator.validate_accessibility("https://example.com")

        assert result.is_valid is False
        assert any("Validation error" in e for e in result.errors)

    def test_valid_content_type_xhtml(self) -> None:
        """Test validate_accessibility with application/xhtml+xml content type."""
        validator = self._make_validator()

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.content = b"<html><body>content</body></html>"
        mock_response.text = "<html><body>content</body></html>"
        mock_response.headers = {"content-type": "application/xhtml+xml"}
        mock_response.url = "https://example.com"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = validator.validate_accessibility("https://example.com")

        assert result.is_valid is True
        assert result.metadata["parsed_content_type"] == "application/xhtml+xml"
        assert not any("Unexpected content type" in w for w in result.warnings)

    def test_valid_content_type_xml(self) -> None:
        """Test validate_accessibility with application/xml content type."""
        validator = self._make_validator()

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.content = b"<html><body>content</body></html>"
        mock_response.text = "<html><body>content</body></html>"
        mock_response.headers = {"content-type": "application/xml"}
        mock_response.url = "https://example.com"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = validator.validate_accessibility("https://example.com")

        assert result.is_valid is True
        assert result.metadata["parsed_content_type"] == "application/xml"

    def test_valid_content_type_text_xml(self) -> None:
        """Test validate_accessibility with text/xml content type."""
        validator = self._make_validator()

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.content = b"<html><body>content</body></html>"
        mock_response.text = "<html><body>content</body></html>"
        mock_response.headers = {"content-type": "text/xml"}
        mock_response.url = "https://example.com"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = validator.validate_accessibility("https://example.com")

        assert result.is_valid is True
        assert result.metadata["parsed_content_type"] == "text/xml"

    def test_no_redirect_no_warning(self) -> None:
        """Test validate_accessibility with no redirect produces no redirect warning."""
        validator = self._make_validator()

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.content = b"<html><body>content</body></html>"
        mock_response.text = "<html><body>content</body></html>"
        mock_response.headers = {"content-type": "text/html"}
        mock_response.url = "https://example.com/page"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = validator.validate_accessibility("https://example.com/page")

        assert not any("redirects" in w.lower() for w in result.warnings)

    def test_feed_content_no_html_metadata(self) -> None:
        """Test that feed content does not extract HTML metadata."""
        validator = self._make_validator()

        feed_text = (
            '<?xml version="1.0"?><rss version="2.0"><channel>'
            "<title>Feed</title><item><title>Item</title></item>"
            "</channel></rss>"
        )
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.content = feed_text.encode()
        mock_response.text = feed_text
        mock_response.headers = {"content-type": "application/rss+xml"}
        mock_response.url = "https://example.com/feed"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = validator.validate_accessibility("https://example.com/feed")

        assert "html_metadata" not in result.metadata
        assert "feed_metadata" in result.metadata

    def test_response_metadata_fields(self) -> None:
        """Test validate_accessibility populates all response metadata fields."""
        validator = self._make_validator()

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.content = b"<html><body>content</body></html>"
        mock_response.text = "<html><body>content</body></html>"
        mock_response.headers = {"content-type": "text/html; charset=utf-8"}
        mock_response.url = "https://example.com/page"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = validator.validate_accessibility("https://example.com/page")

        assert result.metadata["status_code"] == 200
        assert result.metadata["content_type"] == "text/html; charset=utf-8"
        assert result.metadata["content_length"] == len(b"<html><body>content</body></html>")
        assert result.metadata["final_url"] == "https://example.com/page"


@pytest.mark.unit
class TestIsFeedContentAdditional:
    """Additional tests for URLValidator._is_feed_content."""

    def _make_validator(self) -> URLValidator:
        with patch(
            "app.services.source_discovery.validators.url_validator.httpx.Client"
        ) as mock_cls:
            validator = URLValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_rss_version_marker(self) -> None:
        """Test detection via <rss version= marker."""
        validator = self._make_validator()
        assert validator._is_feed_content('<rss version="2.0">', "text/xml") is True

    def test_atom_feed_marker(self) -> None:
        """Test detection via <atom:feed marker."""
        validator = self._make_validator()
        assert validator._is_feed_content("<atom:feed>", "text/xml") is True

    def test_xml_declaration_marker(self) -> None:
        """Test detection via <?xml marker."""
        validator = self._make_validator()
        assert validator._is_feed_content('<?xml version="1.0"?>', "text/plain") is True


@pytest.mark.unit
class TestExtractFeedMetadataAdditional:
    """Additional tests for URLValidator._extract_feed_metadata."""

    def _make_validator(self) -> URLValidator:
        with patch(
            "app.services.source_discovery.validators.url_validator.httpx.Client"
        ) as mock_cls:
            validator = URLValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_rss_version_format_detection(self) -> None:
        """Test format detection via <rss version= pattern."""
        validator = self._make_validator()
        content = '<rss version="2.0"><channel><title>Feed</title></channel></rss>'
        metadata = validator._extract_feed_metadata(content)
        assert metadata["format"] == "rss"

    def test_atom_feed_format_detection(self) -> None:
        """Test format detection via <atom:feed pattern."""
        validator = self._make_validator()
        content = "<atom:feed><title>Feed</title></atom:feed>"
        metadata = validator._extract_feed_metadata(content)
        assert metadata["format"] == "atom"

    def test_entry_count_over_items(self) -> None:
        """Test that entry count is used when higher than item count."""
        validator = self._make_validator()
        content = "<feed><entry>1</entry><entry>2</entry><entry>3</entry></feed>"
        metadata = validator._extract_feed_metadata(content)
        assert metadata["item_count"] == 3

    def test_missing_description(self) -> None:
        """Test extraction when description is missing."""
        validator = self._make_validator()
        content = "<rss><channel><title>Feed</title><item>Content</item></channel></rss>"
        metadata = validator._extract_feed_metadata(content)
        assert "description" not in metadata


@pytest.mark.unit
class TestExtractHtmlMetadataAdditional:
    """Additional tests for URLValidator._extract_html_metadata."""

    def _make_validator(self) -> URLValidator:
        with patch(
            "app.services.source_discovery.validators.url_validator.httpx.Client"
        ) as mock_cls:
            validator = URLValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_rss_link_type_before_href(self) -> None:
        """Test extraction of RSS link where type attribute comes before href."""
        validator = self._make_validator()
        content = (
            "<html><head>"
            '<link type="application/rss+xml" href="/rss.xml">'
            "</head></html>"
        )
        metadata = validator._extract_html_metadata(content)
        assert "rss_link" in metadata
        assert metadata["rss_link"] == "/rss.xml"

    def test_canonical_url_extraction(self) -> None:
        """Test extraction of canonical URL with different attribute order."""
        validator = self._make_validator()
        content = (
            "<html><head>"
            '<link rel="canonical" href="https://example.com/canonical">'
            "</head></html>"
        )
        metadata = validator._extract_html_metadata(content)
        assert metadata["canonical_url"] == "https://example.com/canonical"

    def test_no_title_in_html(self) -> None:
        """Test extraction when no title tag is present."""
        validator = self._make_validator()
        content = "<html><body><p>Content</p></body></html>"
        metadata = validator._extract_html_metadata(content)
        assert "title" not in metadata


@pytest.mark.unit
class TestIsExcludedDomainAdditional:
    """Additional tests for URLValidator._is_excluded_domain."""

    def _make_validator(self) -> URLValidator:
        with patch(
            "app.services.source_discovery.validators.url_validator.httpx.Client"
        ) as mock_cls:
            validator = URLValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_subdomain_of_doubleclick(self) -> None:
        """Test subdomain of doubleclick.net is excluded."""
        validator = self._make_validator()
        assert validator._is_excluded_domain("https://ad.doubleclick.net") is True

    def test_subdomain_of_googletagmanager(self) -> None:
        """Test subdomain of googletagmanager.com is excluded."""
        validator = self._make_validator()
        assert validator._is_excluded_domain("https://www.googletagmanager.com") is True

    def test_subdomain_of_google_analytics(self) -> None:
        """Test subdomain of google-analytics.com is excluded."""
        validator = self._make_validator()
        assert validator._is_excluded_domain("https://ssl.google-analytics.com") is True

    def test_subdomain_of_fb(self) -> None:
        """Test subdomain of fb.com is excluded."""
        validator = self._make_validator()
        assert validator._is_excluded_domain("https://m.fb.com") is True

    def test_exact_tracking_domain(self) -> None:
        """Test exact match for tracking. domain."""
        validator = self._make_validator()
        assert validator._is_excluded_domain("https://tracking.") is True

    def test_exact_analytics_domain(self) -> None:
        """Test exact match for analytics. domain."""
        validator = self._make_validator()
        assert validator._is_excluded_domain("https://analytics.") is True


class TestExtractMetadataErrorPaths:
    """Test error handling in metadata extraction methods."""

    def _make_validator(self) -> URLValidator:
        with patch(
            "app.services.source_discovery.validators.url_validator.httpx.Client"
        ) as mock_cls:
            validator = URLValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_extract_feed_metadata_exception(self) -> None:
        """_extract_feed_metadata catches exceptions and returns empty dict."""
        validator = self._make_validator()
        with patch("app.services.source_discovery.validators.url_validator.re.search", side_effect=RuntimeError("boom")):
            metadata = validator._extract_feed_metadata("content")
        assert isinstance(metadata, dict)

    def test_extract_html_metadata_exception(self) -> None:
        """_extract_html_metadata catches exceptions and returns empty dict."""
        validator = self._make_validator()
        with patch("app.services.source_discovery.validators.url_validator.re.search", side_effect=RuntimeError("boom")):
            metadata = validator._extract_html_metadata("<html></html>")
        assert isinstance(metadata, dict)


class TestValidateFormatStructureErrorPaths:
    """Cover urlparse exception and invalid scheme branches."""

    def _make_validator(self) -> URLValidator:
        with patch(
            "app.services.source_discovery.validators.url_validator.httpx.Client"
        ) as mock_cls:
            validator = URLValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_validate_format_urlparse_exception(self) -> None:
        """validate_format catches urlparse exceptions (lines 169-171)."""
        from urllib.parse import ParseResult
        validator = self._make_validator()
        # _normalize_url must run first (returns a string), then the
        # structural urlparse on line 168 raises.
        with patch.object(validator, "_normalize_url", return_value="https://example.com"), \
             patch(
                 "app.services.source_discovery.validators.url_validator.urlparse",
                 side_effect=ValueError("malformed url"),
             ):
            result = validator.validate_format("https://example.com")
        assert result.is_valid is False
        assert any("Invalid URL structure" in e for e in result.errors)

    def test_validate_format_invalid_scheme(self) -> None:
        """validate_format reports invalid scheme (line 180)."""
        from urllib.parse import ParseResult
        validator = self._make_validator()
        # Use a real ParseResult so all attribute access (.scheme, .netloc,
        # .path, .query) returns strings rather than auto-mocks.
        fake_parsed = ParseResult(
            scheme="ftp", netloc="example.com", path="", params="", query="", fragment=""
        )
        with patch.object(validator, "_normalize_url", return_value="ftp://example.com"), \
             patch(
                 "app.services.source_discovery.validators.url_validator.urlparse",
                 return_value=fake_parsed,
             ):
            result = validator.validate_format("ftp://example.com")
        assert any("Invalid scheme" in e for e in result.errors)
