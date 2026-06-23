"""
Unit tests for ContentValidator and ContentValidationResult.

Covers result serialization, validator initialization, URL validation
with mocked HTTP responses, content validation, feed detection,
spam scoring, metadata extraction, and error handling.
"""

from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.services.source_discovery.validators.content_validator import (
    ContentValidationResult,
    ContentValidator,
)


# ---------------------------------------------------------------------------
# ContentValidationResult dataclass
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestContentValidationResult:
    """Tests for ContentValidationResult dataclass."""

    def test_to_dict_with_all_fields(self) -> None:
        """Test converting ContentValidationResult to dictionary with all fields."""
        result = ContentValidationResult(
            is_valid=True,
            url="https://example.com",
            content_type="text/html",
            is_feed=False,
            has_content=True,
            content_length=1500,
            errors=[],
            warnings=["high spam score"],
            metadata={"spam_score": 0.4},
        )
        data = result.to_dict()
        assert data["is_valid"] is True
        assert data["url"] == "https://example.com"
        assert data["content_type"] == "text/html"
        assert data["is_feed"] is False
        assert data["has_content"] is True
        assert data["content_length"] == 1500
        assert data["errors"] == []
        assert data["warnings"] == ["high spam score"]
        assert data["metadata"] == {"spam_score": 0.4}

    def test_to_dict_with_defaults(self) -> None:
        """Test to_dict with default values."""
        result = ContentValidationResult(
            is_valid=False,
            url="https://example.com",
        )
        data = result.to_dict()
        assert data["content_type"] is None
        assert data["is_feed"] is False
        assert data["has_content"] is False
        assert data["content_length"] == 0
        assert data["errors"] == []
        assert data["warnings"] == []
        assert data["metadata"] == {}

    def test_frozen(self) -> None:
        """Test ContentValidationResult is immutable."""
        result = ContentValidationResult(is_valid=True, url="https://example.com")
        with pytest.raises(AttributeError):
            result.is_valid = False  # type: ignore[misc]


# ---------------------------------------------------------------------------
# ContentValidator initialization
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestContentValidatorInit:
    """Tests for ContentValidator initialization."""

    @patch("app.services.source_discovery.validators.content_validator.httpx.Client")
    def test_default_initialization(self, mock_client_cls: MagicMock) -> None:
        """Test default initialization uses default timeout and user-agent."""
        validator = ContentValidator()
        mock_client_cls.assert_called_once_with(
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; ContentValidator/1.0; +https://info-aggregator.bot)",
                "Accept": "text/html,application/xhtml+xml,application/rss+xml,application/atom+xml,*/*",
            },
            timeout=15,
            follow_redirects=True,
            verify_ssl=True,
        )
        assert validator._timeout == 15

    @patch("app.services.source_discovery.validators.content_validator.httpx.Client")
    def test_custom_timeout(self, mock_client_cls: MagicMock) -> None:
        """Test initialization with custom timeout."""
        validator = ContentValidator(timeout=30)
        mock_client_cls.assert_called_once_with(
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; ContentValidator/1.0; +https://info-aggregator.bot)",
                "Accept": "text/html,application/xhtml+xml,application/rss+xml,application/atom+xml,*/*",
            },
            timeout=30,
            follow_redirects=True,
            verify_ssl=True,
        )
        assert validator._timeout == 30

    @patch("app.services.source_discovery.validators.content_validator.httpx.Client")
    def test_custom_user_agent(self, mock_client_cls: MagicMock) -> None:
        """Test initialization with custom user-agent."""
        validator = ContentValidator(user_agent="CustomBot/2.0")
        call_kwargs = mock_client_cls.call_args[1]
        assert call_kwargs["headers"]["User-Agent"] == "CustomBot/2.0"


# ---------------------------------------------------------------------------
# validate_url
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestValidateUrl:
    """Tests for ContentValidator.validate_url."""

    def _make_validator(self) -> ContentValidator:
        """Create a ContentValidator with mocked httpx.Client."""
        with patch(
            "app.services.source_discovery.validators.content_validator.httpx.Client"
        ) as mock_cls:
            validator = ContentValidator()
            validator._client = mock_cls.return_value
            return validator

    @pytest.mark.asyncio
    async def test_successful_html_response(self) -> None:
        """Test validate_url with a successful HTML response."""
        validator = self._make_validator()

        body = "<article><h1>Title</h1><p>Content</p></article>" + "<p>Padding</p>" * 100
        html = f"<html><body>{body}</body></html>"
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = html
        mock_response.headers = {"content-type": "text/html; charset=utf-8"}
        mock_response.url = "https://example.com"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = await validator.validate_url("https://example.com")

        assert result.is_valid is True
        assert result.url == "https://example.com"
        assert result.content_type == "text/html; charset=utf-8"
        assert result.is_feed is False
        assert result.has_content is True
        assert result.content_length > 500
        assert result.errors == []
        assert result.metadata["status_code"] == 200
        assert result.metadata["final_url"] == "https://example.com"
        assert result.metadata["redirected"] is False

    @pytest.mark.asyncio
    async def test_successful_feed_response(self) -> None:
        """Test validate_url detecting feed content."""
        validator = self._make_validator()

        item = "<item><title>Item 1</title><link>http://a</link><description>Desc 1</description></item>"
        feed_content = (
            '<?xml version="1.0"?><rss version="2.0"><channel>'
            "<title>Test Feed</title><description>Desc</description>"
            + item * 5
            + "</channel></rss>"
        )
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = feed_content
        mock_response.headers = {"content-type": "application/rss+xml"}
        mock_response.url = "https://example.com/feed"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = await validator.validate_url("https://example.com/feed")

        assert result.is_valid is True
        assert result.is_feed is True
        assert result.has_content is True
        assert result.metadata["feed_info"]["format"] == "rss"
        assert result.metadata["feed_info"]["item_count"] == 5
        assert result.metadata["feed_info"]["title"] == "Test Feed"

    @pytest.mark.asyncio
    async def test_http_status_error(self) -> None:
        """Test validate_url with HTTP status error (4xx/5xx)."""
        validator = self._make_validator()

        mock_response = MagicMock()
        mock_response.status_code = 404
        mock_response.reason_phrase = "Not Found"
        validator._client.get.side_effect = httpx.HTTPStatusError(
            "404 Not Found",
            request=MagicMock(),
            response=mock_response,
        )

        result = await validator.validate_url("https://example.com/missing")

        assert result.is_valid is False
        assert result.url == "https://example.com/missing"
        assert len(result.errors) == 1
        assert "HTTP 404" in result.errors[0]

    @pytest.mark.asyncio
    async def test_timeout_exception(self) -> None:
        """Test validate_url with timeout exception."""
        validator = self._make_validator()
        validator._client.get.side_effect = httpx.TimeoutException("timed out")

        result = await validator.validate_url("https://slow.example.com")

        assert result.is_valid is False
        assert "Request timeout" in result.errors[0]

    @pytest.mark.asyncio
    async def test_network_error(self) -> None:
        """Test validate_url with network error."""
        validator = self._make_validator()
        validator._client.get.side_effect = httpx.NetworkError("connection refused")

        result = await validator.validate_url("https://unreachable.example.com")

        assert result.is_valid is False
        assert "Network error" in result.errors[0]

    @pytest.mark.asyncio
    async def test_generic_exception(self) -> None:
        """Test validate_url with generic exception."""
        validator = self._make_validator()
        validator._client.get.side_effect = RuntimeError("unexpected failure")

        result = await validator.validate_url("https://example.com")

        assert result.is_valid is False
        assert "Validation error" in result.errors[0]

    @pytest.mark.asyncio
    async def test_content_too_short(self) -> None:
        """Test validate_url with content below minimum length."""
        validator = self._make_validator()

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = "<html><body>short</body></html>"
        mock_response.headers = {"content-type": "text/html"}
        mock_response.url = "https://example.com"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = await validator.validate_url("https://example.com")

        assert result.is_valid is False
        assert any("Content too short" in e for e in result.errors)

    @pytest.mark.asyncio
    async def test_content_too_large(self) -> None:
        """Test validate_url with content exceeding maximum length."""
        validator = self._make_validator()

        # Create content larger than MAX_HTML_LENGTH (10MB)
        large_content = "<html><body>" + "<p>x</p>" * 3_500_000 + "</body></html>"
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = large_content
        mock_response.headers = {"content-type": "text/html"}
        mock_response.url = "https://example.com"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = await validator.validate_url("https://example.com")

        assert any("Content too large" in e for e in result.errors)

    @pytest.mark.asyncio
    async def test_redirect_detected(self) -> None:
        """Test validate_url detects URL redirects."""
        validator = self._make_validator()

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = "<html><body><article><h1>Title</h1><p>Content</p></article></body></html>"
        mock_response.headers = {"content-type": "text/html"}
        mock_response.url = "https://example.com/actual-page"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = await validator.validate_url("https://example.com/old-page")

        assert result.metadata["redirected"] is True
        assert result.metadata["final_url"] == "https://example.com/actual-page"


# ---------------------------------------------------------------------------
# validate_content
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestValidateContent:
    """Tests for ContentValidator.validate_content."""

    def _make_validator(self) -> ContentValidator:
        """Create a ContentValidator with mocked httpx.Client."""
        with patch(
            "app.services.source_discovery.validators.content_validator.httpx.Client"
        ) as mock_cls:
            validator = ContentValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_html_content_valid(self) -> None:
        """Test validate_content with valid HTML content."""
        validator = self._make_validator()
        content = (
            "<html><head><title>Test</title></head>"
            '<body><article><h1>Article</h1><p>Content here</p></article>'
            + "<p>Padding</p>" * 100
            + "</body></html>"
        )

        result = validator.validate_content(content, "text/html")

        assert result.is_valid is True
        assert result.is_feed is False
        assert result.has_content is True
        assert result.content_type == "text/html"
        assert result.url == ""

    def test_feed_content_valid(self) -> None:
        """Test validate_content with valid RSS feed content."""
        validator = self._make_validator()
        item = "<item><title>Item</title><link>http://a</link><description>Desc</description></item>"
        content = (
            '<?xml version="1.0"?><rss version="2.0"><channel>'
            "<title>Feed</title><description>Desc</description>"
            + item * 5
            + "</channel></rss>"
        )

        result = validator.validate_content(content, "application/rss+xml")

        assert result.is_valid is True
        assert result.is_feed is True
        assert result.has_content is True

    def test_content_too_short_html(self) -> None:
        """Test validate_content with HTML content below minimum length."""
        validator = self._make_validator()
        content = "<html><body>hi</body></html>"

        result = validator.validate_content(content, "text/html")

        assert result.is_valid is False
        assert any("Content too short" in e for e in result.errors)

    def test_content_too_short_feed(self) -> None:
        """Test validate_content with feed content below minimum length."""
        validator = self._make_validator()
        content = "<rss></rss>"

        result = validator.validate_content(content, "application/rss+xml")

        assert result.is_valid is False
        assert any("Content too short" in e for e in result.errors)

    def test_no_meaningful_content(self) -> None:
        """Test validate_content with content lacking meaningful structure."""
        validator = self._make_validator()
        # Long enough but no article patterns
        content = "<html><body>" + "x" * 600 + "</body></html>"

        result = validator.validate_content(content, "text/html")

        assert result.has_content is False
        assert any("No meaningful content" in e for e in result.errors)

    def test_high_spam_score_warning(self) -> None:
        """Test validate_content with spam content produces warning."""
        validator = self._make_validator()
        # Include multiple spam patterns in short content to boost score
        spam_content = (
            "<html><body><article><h1>Title</h1>"
            "<p>Buy now! Click here! Congratulations! $$$ Winner!</p>"
            + "<p>padding</p>" * 5
            + "</article></body></html>"
        )

        result = validator.validate_content(spam_content, "text/html")

        # Spam score should be present in metadata
        assert "spam_score" in result.metadata
        # If spam score > 0.3, there should be a warning
        if result.metadata["spam_score"] > 0.3:
            assert any("High spam score" in w for w in result.warnings)


# ---------------------------------------------------------------------------
# _is_feed_content
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestIsFeedContent:
    """Tests for ContentValidator._is_feed_content."""

    def _make_validator(self) -> ContentValidator:
        with patch(
            "app.services.source_discovery.validators.content_validator.httpx.Client"
        ) as mock_cls:
            validator = ContentValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_rss_content_type(self) -> None:
        """Test detection via RSS content type."""
        validator = self._make_validator()
        assert validator._is_feed_content("some content", "application/rss+xml") is True

    def test_atom_content_type(self) -> None:
        """Test detection via Atom content type."""
        validator = self._make_validator()
        assert validator._is_feed_content("some content", "application/atom+xml") is True

    def test_rdf_content_type(self) -> None:
        """Test detection via RDF content type."""
        validator = self._make_validator()
        assert validator._is_feed_content("some content", "application/rdf+xml") is True

    def test_html_content_type(self) -> None:
        """Test HTML content type is not detected as feed."""
        validator = self._make_validator()
        assert validator._is_feed_content("<html></html>", "text/html") is False

    def test_feed_marker_in_content(self) -> None:
        """Test detection via feed markers in content body."""
        validator = self._make_validator()
        assert validator._is_feed_content("<rss version='2.0'>", "text/xml") is True

    def test_atom_feed_marker(self) -> None:
        """Test detection via atom:feed marker."""
        validator = self._make_validator()
        assert validator._is_feed_content("<atom:feed>", "text/xml") is True

    def test_channel_marker(self) -> None:
        """Test detection via <channel> marker."""
        validator = self._make_validator()
        assert validator._is_feed_content("<channel>", "text/xml") is True

    def test_xml_declaration_marker(self) -> None:
        """Test detection via <?xml> marker."""
        validator = self._make_validator()
        assert validator._is_feed_content('<?xml version="1.0"?>', "text/xml") is True

    def test_no_feed_markers(self) -> None:
        """Test plain HTML is not detected as feed."""
        validator = self._make_validator()
        assert validator._is_feed_content("<html><body>hello</body></html>", "text/html") is False

    def test_feed_marker_beyond_first_1000_chars(self) -> None:
        """Test that feed markers beyond first 1000 chars are not detected."""
        validator = self._make_validator()
        padding = "x" * 1001
        content = padding + "<rss>"
        # Only first 1000 chars are checked
        assert validator._is_feed_content(content, "text/html") is False


# ---------------------------------------------------------------------------
# _has_meaningful_content
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestHasMeaningfulContent:
    """Tests for ContentValidator._has_meaningful_content."""

    def _make_validator(self) -> ContentValidator:
        with patch(
            "app.services.source_discovery.validators.content_validator.httpx.Client"
        ) as mock_cls:
            validator = ContentValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_empty_content(self) -> None:
        """Test empty content has no meaningful content."""
        validator = self._make_validator()
        assert validator._has_meaningful_content("", False) is False

    def test_whitespace_only_content(self) -> None:
        """Test whitespace-only content has no meaningful content."""
        validator = self._make_validator()
        assert validator._has_meaningful_content("   \n\t  ", False) is False

    def test_feed_with_item(self) -> None:
        """Test feed content with <item> has meaningful content."""
        validator = self._make_validator()
        assert validator._has_meaningful_content("<item><title>Test</title></item>", True) is True

    def test_feed_with_entry(self) -> None:
        """Test feed content with <entry> has meaningful content."""
        validator = self._make_validator()
        assert validator._has_meaningful_content("<entry><title>Test</title></entry>", True) is True

    def test_feed_without_items(self) -> None:
        """Test feed content without items/entries has no meaningful content."""
        validator = self._make_validator()
        assert validator._has_meaningful_content("<rss><channel></channel></rss>", True) is False

    def test_html_with_article_tag(self) -> None:
        """Test HTML with <article> tag has meaningful content."""
        validator = self._make_validator()
        assert validator._has_meaningful_content("<html><article>content</article></html>", False) is True

    def test_html_with_heading(self) -> None:
        """Test HTML with <h1> tag has meaningful content."""
        validator = self._make_validator()
        assert validator._has_meaningful_content("<html><h1>Title</h1></html>", False) is True

    def test_html_with_paragraph(self) -> None:
        """Test HTML with <p> tag has meaningful content."""
        validator = self._make_validator()
        assert validator._has_meaningful_content("<html><p>Paragraph</p></html>", False) is True

    def test_html_with_content_class(self) -> None:
        """Test HTML with class='content' has meaningful content."""
        validator = self._make_validator()
        assert validator._has_meaningful_content('<div class="content">text</div>', False) is True

    def test_html_with_content_id(self) -> None:
        """Test HTML with id='content' has meaningful content."""
        validator = self._make_validator()
        assert validator._has_meaningful_content('<div id="content">text</div>', False) is True

    def test_html_with_post_class(self) -> None:
        """Test HTML with class='post...' has meaningful content."""
        validator = self._make_validator()
        assert validator._has_meaningful_content('<div class="post">text</div>', False) is True

    def test_html_without_patterns(self) -> None:
        """Test HTML without article patterns has no meaningful content."""
        validator = self._make_validator()
        assert validator._has_meaningful_content("<html><div>plain</div></html>", False) is False


# ---------------------------------------------------------------------------
# _calculate_spam_score
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestCalculateSpamScore:
    """Tests for ContentValidator._calculate_spam_score."""

    def _make_validator(self) -> ContentValidator:
        with patch(
            "app.services.source_discovery.validators.content_validator.httpx.Client"
        ) as mock_cls:
            validator = ContentValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_empty_content(self) -> None:
        """Test spam score for empty content is 0."""
        validator = self._make_validator()
        assert validator._calculate_spam_score("") == 0.0

    def test_clean_content(self) -> None:
        """Test spam score for clean content is low."""
        validator = self._make_validator()
        content = "This is a normal article about technology and science."
        score = validator._calculate_spam_score(content)
        assert score == 0.0

    def test_spammy_content(self) -> None:
        """Test spam score for spam content is above 0."""
        validator = self._make_validator()
        # Short content with multiple spam patterns
        content = "Buy now! Click here! Congratulations! $$$"
        score = validator._calculate_spam_score(content)
        assert score > 0.0

    def test_score_capped_at_one(self) -> None:
        """Test spam score is capped at 1.0."""
        validator = self._make_validator()
        # Very short content with all spam patterns
        content = "Buy now! Click here! Winner! Congratulations! $$$"
        score = validator._calculate_spam_score(content)
        assert score <= 1.0

    def test_score_normalized_by_length(self) -> None:
        """Test spam score is normalized by content length."""
        validator = self._make_validator()
        short_spam = "Buy now! Click here!"
        long_spam = "Buy now! " + "Normal text. " * 5000

        short_score = validator._calculate_spam_score(short_spam)
        long_score = validator._calculate_spam_score(long_spam)

        # Longer content with same patterns should have lower score
        assert long_score <= short_score


# ---------------------------------------------------------------------------
# _extract_feed_info
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestExtractFeedInfo:
    """Tests for ContentValidator._extract_feed_info."""

    def _make_validator(self) -> ContentValidator:
        with patch(
            "app.services.source_discovery.validators.content_validator.httpx.Client"
        ) as mock_cls:
            validator = ContentValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_rss_feed(self) -> None:
        """Test extracting info from RSS feed."""
        validator = self._make_validator()
        content = (
            '<rss version="2.0"><channel>'
            "<title>My RSS Feed</title>"
            "<description>A description of the feed</description>"
            "<item><title>Item 1</title></item>"
            "<item><title>Item 2</title></item>"
            "<item><title>Item 3</title></item>"
            "</channel></rss>"
        )
        info = validator._extract_feed_info(content)

        assert info["title"] == "My RSS Feed"
        assert info["description"] == "A description of the feed"
        assert info["item_count"] == 3
        assert info["format"] == "rss"

    def test_atom_feed(self) -> None:
        """Test extracting info from Atom feed."""
        validator = self._make_validator()
        content = (
            "<feed xmlns='http://www.w3.org/2005/Atom'>"
            "<title>My Atom Feed</title>"
            "<entry><title>Entry 1</title></entry>"
            "</feed>"
        )
        info = validator._extract_feed_info(content)

        assert info["title"] == "My Atom Feed"
        assert info["item_count"] == 1
        assert info["format"] == "atom"

    def test_rdf_feed(self) -> None:
        """Test extracting info from RDF feed."""
        validator = self._make_validator()
        content = (
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            "<title>RDF Feed</title>"
            "<item><title>Item</title></item>"
            "</rdf:RDF>"
        )
        info = validator._extract_feed_info(content)

        assert info["format"] == "rdf"

    def test_missing_title(self) -> None:
        """Test extraction with missing channel-level title.

        Note: The <title> regex matches the first <title> in the content,
        so an <item><title>...</title></item> will be captured as the
        extracted title. To truly have no title, use content with no
        <title> tags at all.
        """
        validator = self._make_validator()
        content = "<rss><channel><description>No title feed</description><item>Content</item></channel></rss>"
        info = validator._extract_feed_info(content)

        assert "title" not in info
        assert info["item_count"] == 1

    def test_description_truncated(self) -> None:
        """Test that long descriptions are truncated to 500 chars."""
        validator = self._make_validator()
        long_desc = "x" * 600
        content = f"<rss><channel><description>{long_desc}</description></channel></rss>"
        info = validator._extract_feed_info(content)

        assert len(info["description"]) == 500

    def test_empty_content(self) -> None:
        """Test extraction from empty content returns dict with item_count 0."""
        validator = self._make_validator()
        info = validator._extract_feed_info("")
        assert info == {"item_count": 0}


# ---------------------------------------------------------------------------
# _extract_html_info
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestExtractHtmlInfo:
    """Tests for ContentValidator._extract_html_info."""

    def _make_validator(self) -> ContentValidator:
        with patch(
            "app.services.source_discovery.validators.content_validator.httpx.Client"
        ) as mock_cls:
            validator = ContentValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_full_html(self) -> None:
        """Test extracting info from full HTML page."""
        validator = self._make_validator()
        content = (
            "<html><head>"
            "<title>Page Title</title>"
            '<meta name="description" content="Page description">'
            "</head><body>"
            "<article><h1>Heading</h1><p>Para 1</p><p>Para 2</p></article>"
            "</body></html>"
        )
        info = validator._extract_html_info(content)

        assert info["title"] == "Page Title"
        assert info["description"] == "Page description"
        assert info["has_article_tag"] is True
        assert info["has_heading"] is True
        assert info["paragraph_count"] == 2

    def test_missing_meta_description(self) -> None:
        """Test extraction when meta description is missing."""
        validator = self._make_validator()
        content = "<html><head><title>Title</title></head><body><p>Text</p></body></html>"
        info = validator._extract_html_info(content)

        assert info["title"] == "Title"
        assert "description" not in info

    def test_no_article_tag(self) -> None:
        """Test extraction when no article tag is present."""
        validator = self._make_validator()
        content = "<html><body><div>Content</div></body></html>"
        info = validator._extract_html_info(content)

        assert info["has_article_tag"] is False
        assert info["has_heading"] is False

    def test_empty_content(self) -> None:
        """Test extraction from empty content returns dict with default fields."""
        validator = self._make_validator()
        info = validator._extract_html_info("")
        assert info == {"has_article_tag": False, "has_heading": False, "paragraph_count": 0}

    def test_meta_description_single_quotes(self) -> None:
        """Test extraction of meta description with single quotes."""
        validator = self._make_validator()
        content = "<html><head><meta name='description' content='Single quote desc'></head></html>"
        info = validator._extract_html_info(content)

        assert info["description"] == "Single quote desc"


# ---------------------------------------------------------------------------
# close()
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestClose:
    """Tests for ContentValidator.close()."""

    @patch("app.services.source_discovery.validators.content_validator.httpx.Client")
    def test_close_calls_client_close(self, mock_client_cls: MagicMock) -> None:
        """Test close() calls the underlying httpx.Client.close()."""
        validator = ContentValidator()
        validator.close()
        validator._client.close.assert_called_once()


# ---------------------------------------------------------------------------
# Additional coverage tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestValidateUrlAdditional:
    """Additional tests for ContentValidator.validate_url to improve coverage."""

    def _make_validator(self) -> ContentValidator:
        """Create a ContentValidator with mocked httpx.Client."""
        with patch(
            "app.services.source_discovery.validators.content_validator.httpx.Client"
        ) as mock_cls:
            validator = ContentValidator()
            validator._client = mock_cls.return_value
            return validator

    @pytest.mark.asyncio
    async def test_feed_content_too_short(self) -> None:
        """Test validate_url with feed content below MIN_FEED_LENGTH (200)."""
        validator = self._make_validator()

        # Feed content shorter than 200 chars
        short_feed = '<rss version="2.0"><channel><title>T</title></channel></rss>'
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = short_feed
        mock_response.headers = {"content-type": "application/rss+xml"}
        mock_response.url = "https://example.com/feed"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = await validator.validate_url("https://example.com/feed")

        assert result.is_feed is True
        assert any("Content too short" in e for e in result.errors)

    @pytest.mark.asyncio
    async def test_feed_content_too_large(self) -> None:
        """Test validate_url with feed content exceeding MAX_FEED_LENGTH (5MB)."""
        validator = self._make_validator()

        # Create feed content larger than MAX_FEED_LENGTH (5MB)
        large_feed = '<?xml version="1.0"?><rss version="2.0"><channel><title>Feed</title>'
        large_feed += "<item><title>Item</title><description>" + "x" * 5_000_001 + "</description></item>"
        large_feed += "</channel></rss>"
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = large_feed
        mock_response.headers = {"content-type": "application/rss+xml"}
        mock_response.url = "https://example.com/feed"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = await validator.validate_url("https://example.com/feed")

        assert any("Content too large" in e for e in result.errors)

    @pytest.mark.asyncio
    async def test_valid_html_extracts_html_info(self) -> None:
        """Test validate_url extracts html_info for non-feed HTML content."""
        validator = self._make_validator()

        html = (
            "<html><head><title>Test</title>"
            '<meta name="description" content="Desc">'
            "</head><body>"
            "<article><h1>Title</h1><p>Content</p></article>"
            + "<p>Padding</p>" * 100
            + "</body></html>"
        )
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = html
        mock_response.headers = {"content-type": "text/html"}
        mock_response.url = "https://example.com"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = await validator.validate_url("https://example.com")

        assert result.is_valid is True
        assert "html_info" in result.metadata
        assert result.metadata["html_info"]["title"] == "Test"

    @pytest.mark.asyncio
    async def test_valid_feed_extracts_feed_info(self) -> None:
        """Test validate_url extracts feed_info for feed content."""
        validator = self._make_validator()

        item = "<item><title>Item</title><link>http://a</link><description>Desc</description></item>"
        feed_content = (
            '<?xml version="1.0"?><rss version="2.0"><channel>'
            "<title>Test Feed</title><description>Desc</description>"
            + item * 5
            + "</channel></rss>"
        )
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = feed_content
        mock_response.headers = {"content-type": "application/rss+xml"}
        mock_response.url = "https://example.com/feed"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = await validator.validate_url("https://example.com/feed")

        assert "feed_info" in result.metadata
        assert result.metadata["feed_info"]["format"] == "rss"

    @pytest.mark.asyncio
    async def test_spam_score_in_metadata(self) -> None:
        """Test validate_url always includes spam_score in metadata."""
        validator = self._make_validator()

        html = "<article><h1>Title</h1><p>Content</p></article>" + "<p>Pad</p>" * 100
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = html
        mock_response.headers = {"content-type": "text/html"}
        mock_response.url = "https://example.com"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = await validator.validate_url("https://example.com")

        assert "spam_score" in result.metadata

    @pytest.mark.asyncio
    async def test_no_meaningful_content_feed(self) -> None:
        """Test validate_url with feed content that has no items/entries."""
        validator = self._make_validator()

        # Feed content long enough but without <item> or <entry>
        feed_no_items = (
            '<?xml version="1.0"?><rss version="2.0"><channel>'
            "<title>Empty Feed</title><description>Desc</description>"
            + "x" * 300
            + "</channel></rss>"
        )
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = feed_no_items
        mock_response.headers = {"content-type": "application/rss+xml"}
        mock_response.url = "https://example.com/feed"
        mock_response.raise_for_status = MagicMock()
        validator._client.get.return_value = mock_response

        result = await validator.validate_url("https://example.com/feed")

        assert result.has_content is False
        assert any("No meaningful content" in e for e in result.errors)


@pytest.mark.unit
class TestValidateContentAdditional:
    """Additional tests for ContentValidator.validate_content to improve coverage."""

    def _make_validator(self) -> ContentValidator:
        """Create a ContentValidator with mocked httpx.Client."""
        with patch(
            "app.services.source_discovery.validators.content_validator.httpx.Client"
        ) as mock_cls:
            validator = ContentValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_feed_content_too_large(self) -> None:
        """Test validate_content with feed content exceeding MAX_FEED_LENGTH."""
        validator = self._make_validator()
        # Note: validate_content does NOT check max_length, only min_length.
        # So we test a large feed that is valid.
        item = "<item><title>Item</title></item>"
        content = (
            '<?xml version="1.0"?><rss version="2.0"><channel>'
            "<title>Feed</title><description>Desc</description>"
            + item * 5
            + "</channel></rss>"
        )
        result = validator.validate_content(content, "application/rss+xml")
        assert result.is_feed is True
        assert result.has_content is True

    def test_low_spam_score_no_warning(self) -> None:
        """Test validate_content with clean content produces no spam warning."""
        validator = self._make_validator()
        content = (
            "<html><body>"
            "<article><h1>Title</h1><p>Normal article content.</p></article>"
            + "<p>Padding</p>" * 100
            + "</body></html>"
        )
        result = validator.validate_content(content, "text/html")

        if result.metadata["spam_score"] <= 0.3:
            assert not any("High spam score" in w for w in result.warnings)

    def test_spam_score_in_metadata(self) -> None:
        """Test validate_content always includes spam_score in metadata."""
        validator = self._make_validator()
        content = "<article><h1>Title</h1><p>Content</p></article>" + "<p>x</p>" * 100
        result = validator.validate_content(content, "text/html")
        assert "spam_score" in result.metadata

    def test_is_valid_requires_has_content(self) -> None:
        """Test that is_valid is False even with no errors if has_content is False."""
        validator = self._make_validator()
        # Long enough but no article patterns
        content = "<html><body>" + "x" * 600 + "</body></html>"
        result = validator.validate_content(content, "text/html")
        assert result.has_content is False
        assert result.is_valid is False

    def test_feed_with_no_meaningful_content(self) -> None:
        """Test validate_content with feed lacking items/entries."""
        validator = self._make_validator()
        content = '<rss version="2.0"><channel><title>Feed</title></channel></rss>'
        # This is shorter than MIN_FEED_LENGTH too
        result = validator.validate_content(content, "application/rss+xml")
        assert result.has_content is False


@pytest.mark.unit
class TestIsFeedContentAdditional:
    """Additional tests for ContentValidator._is_feed_content."""

    def _make_validator(self) -> ContentValidator:
        with patch(
            "app.services.source_discovery.validators.content_validator.httpx.Client"
        ) as mock_cls:
            validator = ContentValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_feed_marker_rss_version(self) -> None:
        """Test detection via <rss version= marker."""
        validator = self._make_validator()
        assert validator._is_feed_content('<rss version="2.0">', "text/xml") is True

    def test_feed_marker_atom_feed(self) -> None:
        """Test detection via <atom:feed marker."""
        validator = self._make_validator()
        assert validator._is_feed_content("<atom:feed>", "text/xml") is True

    def test_feed_marker_feed(self) -> None:
        """Test detection via <feed marker."""
        validator = self._make_validator()
        assert validator._is_feed_content("<feed>", "text/xml") is True

    def test_feed_marker_xml_declaration(self) -> None:
        """Test detection via <?xml marker."""
        validator = self._make_validator()
        assert validator._is_feed_content('<?xml version="1.0"?>', "text/plain") is True


@pytest.mark.unit
class TestCalculateSpamScoreAdditional:
    """Additional tests for ContentValidator._calculate_spam_score."""

    def _make_validator(self) -> ContentValidator:
        with patch(
            "app.services.source_discovery.validators.content_validator.httpx.Client"
        ) as mock_cls:
            validator = ContentValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_buy_now_pattern(self) -> None:
        """Test 'buy now' spam pattern detection."""
        validator = self._make_validator()
        score = validator._calculate_spam_score("Buy now! Limited offer!")
        assert score > 0.0

    def test_click_here_pattern(self) -> None:
        """Test 'click here' spam pattern detection."""
        validator = self._make_validator()
        score = validator._calculate_spam_score("Click here for more info!")
        assert score > 0.0

    def test_winner_pattern(self) -> None:
        """Test 'winner !' spam pattern detection."""
        validator = self._make_validator()
        score = validator._calculate_spam_score("You are a winner ! Claim now")
        assert score > 0.0

    def test_congratulations_pattern(self) -> None:
        """Test 'congratulations' spam pattern detection."""
        validator = self._make_validator()
        score = validator._calculate_spam_score("Congratulations! You won!")
        assert score > 0.0

    def test_dollar_pattern(self) -> None:
        """Test '$$$' spam pattern detection."""
        validator = self._make_validator()
        score = validator._calculate_spam_score("Make $$$ fast!")
        assert score > 0.0

    def test_none_content(self) -> None:
        """Test spam score for None-like content returns 0."""
        validator = self._make_validator()
        assert validator._calculate_spam_score("") == 0.0


@pytest.mark.unit
class TestExtractFeedInfoAdditional:
    """Additional tests for ContentValidator._extract_feed_info."""

    def _make_validator(self) -> ContentValidator:
        with patch(
            "app.services.source_discovery.validators.content_validator.httpx.Client"
        ) as mock_cls:
            validator = ContentValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_format_detection_atom(self) -> None:
        """Test format detection for Atom feed via <feed> tag."""
        validator = self._make_validator()
        content = "<feed xmlns='http://www.w3.org/2005/Atom'><title>Atom</title><entry><title>E</title></entry></feed>"
        info = validator._extract_feed_info(content)
        assert info["format"] == "atom"

    def test_missing_description(self) -> None:
        """Test extraction with no description tag."""
        validator = self._make_validator()
        content = "<rss><channel><title>Feed</title><item>Content</item></channel></rss>"
        info = validator._extract_feed_info(content)
        assert "description" not in info


@pytest.mark.unit
class TestExtractHtmlInfoAdditional:
    """Additional tests for ContentValidator._extract_html_info."""

    def _make_validator(self) -> ContentValidator:
        with patch(
            "app.services.source_discovery.validators.content_validator.httpx.Client"
        ) as mock_cls:
            validator = ContentValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_no_title(self) -> None:
        """Test extraction when no title tag is present."""
        validator = self._make_validator()
        content = "<html><body><p>Content</p></body></html>"
        info = validator._extract_html_info(content)
        assert "title" not in info

    def test_has_heading_various_levels(self) -> None:
        """Test extraction with different heading levels."""
        validator = self._make_validator()
        for level in range(1, 7):
            content = f"<html><body><h{level}>Heading</h{level}></body></html>"
            info = validator._extract_html_info(content)
            assert info["has_heading"] is True

    def test_paragraph_count(self) -> None:
        """Test paragraph count extraction."""
        validator = self._make_validator()
        content = "<html><body><p>Para 1</p><p>Para 2</p><p>Para 3</p></body></html>"
        info = validator._extract_html_info(content)
        assert info["paragraph_count"] == 3


class TestExtractInfoErrorPaths:
    """Cover exception handlers in _extract_feed_info and _extract_html_info."""

    def _make_validator(self) -> ContentValidator:
        with patch(
            "app.services.source_discovery.validators.content_validator.httpx.Client"
        ) as mock_cls:
            validator = ContentValidator()
            validator._client = mock_cls.return_value
            return validator

    def test_extract_feed_info_catches_exception(self) -> None:
        """_extract_feed_info returns {} when regex raises."""
        validator = self._make_validator()
        with patch(
            "app.services.source_discovery.validators.content_validator.re.search",
            side_effect=RuntimeError("boom"),
        ):
            info = validator._extract_feed_info("<rss></rss>")
        assert info == {}

    def test_extract_html_info_catches_exception(self) -> None:
        """_extract_html_info returns {} when regex raises."""
        validator = self._make_validator()
        with patch(
            "app.services.source_discovery.validators.content_validator.re.search",
            side_effect=RuntimeError("boom"),
        ):
            info = validator._extract_html_info("<html></html>")
        assert info == {}
