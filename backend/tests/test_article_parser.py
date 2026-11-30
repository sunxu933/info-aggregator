"""
Unit tests for ArticleParser.

Covers content extraction, metadata extraction, canonical URL detection,
title extraction, excerpt creation, HTML cleaning, and hash generation.
"""

from datetime import datetime
from unittest.mock import patch

import pytest

from app.services.content_fetcher.parsers.article_parser import ArticleParser

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

SAMPLE_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="author" content="John Doe">
    <meta name="description" content="Article description">
    <meta property="og:title" content="OG Title">
    <meta property="og:url" content="https://www.example.com/canonical-article">
    <meta property="og:image" content="https://www.example.com/image.jpg">
    <meta property="article:published_time" content="2024-01-15T12:00:00+00:00">
    <meta property="article:modified_time" content="2024-01-16T12:00:00+00:00">
    <meta name="twitter:creator" content="@johndoe">
    <link rel="canonical" href="https://www.example.com/canonical-article">
    <title>Test Article Title</title>
</head>
<body>
    <article>
        <h1>Test Article</h1>
        <p>This is the main article content. It has multiple sentences
        and paragraphs to test content extraction.</p>
        <p>Second paragraph with more content to ensure we have enough
        text for a meaningful excerpt extraction test.</p>
    </article>
</body>
</html>
"""

SAMPLE_HTML_WITH_JSONLD = """
<!DOCTYPE html>
<html lang="en">
<head>
    <title>JSON-LD Article</title>
    <script type="application/ld+json">
    {
        "@type": "NewsArticle",
        "headline": "News Headline",
        "author": {"name": "Jane Doe"},
        "datePublished": "2024-02-15T10:00:00+00:00"
    }
    </script>
</head>
<body>
    <article>
        <p>Article content from JSON-LD page.</p>
    </article>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# parse
# ---------------------------------------------------------------------------


class TestArticleParserParse:
    """Tests for ArticleParser.parse method."""

    @pytest.mark.asyncio
    async def test_parse_returns_none_when_no_html(self) -> None:
        parser = ArticleParser()
        result = await parser.parse("https://www.example.com/article", html=None)
        assert result is None

    @pytest.mark.asyncio
    async def test_parse_extracts_article(self) -> None:
        parser = ArticleParser()
        # Use HTML without canonical link to avoid URL override
        html = """
        <html lang="en"><head><title>Test Title</title>
        <meta name="author" content="John Doe"></head>
        <body><p>Article content here.</p></body></html>
        """
        with patch("app.services.content_fetcher.parsers.article_parser.trafilatura") as mock_tf:
            mock_tf.extract.return_value = "This is the extracted article content."

            with patch.object(parser, "extract_metadata", return_value={"title": "Test Title"}):
                result = await parser.parse("https://www.example.com/article", html=html)

        assert result is not None
        assert result.title == "Test Title"
        assert result.url == "https://www.example.com/article"
        assert result.content == "This is the extracted article content."

    @pytest.mark.asyncio
    async def test_parse_returns_none_when_no_content_extracted(self) -> None:
        parser = ArticleParser()
        with patch("app.services.content_fetcher.parsers.article_parser.trafilatura") as mock_tf:
            mock_tf.extract.return_value = None

            result = await parser.parse("https://www.example.com/article", html=SAMPLE_HTML)

        assert result is None

    @pytest.mark.asyncio
    async def test_parse_returns_none_when_no_title(self) -> None:
        parser = ArticleParser()
        with patch("app.services.content_fetcher.parsers.article_parser.trafilatura") as mock_tf:
            mock_tf.extract.return_value = "Some content here."

            with patch.object(parser, "extract_metadata", return_value={}), patch.object(parser, "_extract_title_from_html", return_value=None):
                result = await parser.parse("https://www.example.com/article", html=SAMPLE_HTML)


        assert result is None

    @pytest.mark.asyncio
    async def test_parse_uses_canonical_url(self) -> None:
        parser = ArticleParser()
        with patch("app.services.content_fetcher.parsers.article_parser.trafilatura") as mock_tf:
            mock_tf.extract.return_value = "Content here."

            with patch.object(parser, "extract_metadata", return_value={"title": "Test"}), \
                 patch.object(
                     parser, "detect_canonical", return_value="https://www.example.com/canonical"
                 ):
                    result = await parser.parse(
                        "https://www.example.com/article?utm_source=rss",
                        html=SAMPLE_HTML,
                    )

        assert result is not None
        assert result.url == "https://www.example.com/canonical"
        assert result.metadata["original_url"] == "https://www.example.com/article?utm_source=rss"

    @pytest.mark.asyncio
    async def test_parse_resolves_relative_canonical_url(self) -> None:
        """A relative canonical href must be joined onto the page URL."""
        parser = ArticleParser()
        with patch("app.services.content_fetcher.parsers.article_parser.trafilatura") as mock_tf:
            mock_tf.extract.return_value = "Content here."

            with (
                patch.object(parser, "extract_metadata", return_value={"title": "Test"}),
                patch.object(parser, "detect_canonical", return_value="/post/112551"),
            ):
                result = await parser.parse(
                    "https://sspai.com/post/112551?from=rss",
                    html=SAMPLE_HTML,
                )

        assert result is not None
        assert result.url == "https://sspai.com/post/112551"

    @pytest.mark.asyncio
    async def test_parse_falls_back_to_original_url_when_no_canonical(self) -> None:
        parser = ArticleParser()
        with patch("app.services.content_fetcher.parsers.article_parser.trafilatura") as mock_tf:
            mock_tf.extract.return_value = "Content here."

            with patch.object(parser, "extract_metadata", return_value={"title": "Test"}), patch.object(parser, "detect_canonical", return_value=None):
                result = await parser.parse(

                    "https://www.example.com/article",

                    html=SAMPLE_HTML,

                )


        assert result is not None
        assert result.url == "https://www.example.com/article"

    @pytest.mark.asyncio
    async def test_parse_extracts_author(self) -> None:
        parser = ArticleParser()
        with patch("app.services.content_fetcher.parsers.article_parser.trafilatura") as mock_tf:
            mock_tf.extract.return_value = "Content here."

            with patch.object(
                parser, "extract_metadata",
                return_value={"title": "Test", "author": "John Doe"},
            ):
                result = await parser.parse("https://www.example.com/article", html=SAMPLE_HTML)

        assert result is not None
        assert result.author == "John Doe"

    @pytest.mark.asyncio
    async def test_parse_extracts_published_date(self) -> None:
        parser = ArticleParser()
        with patch("app.services.content_fetcher.parsers.article_parser.trafilatura") as mock_tf:
            mock_tf.extract.return_value = "Content here."

            published = datetime(2024, 1, 15, 12, 0, 0)
            with patch.object(
                parser, "extract_metadata",
                return_value={"title": "Test", "published_at": published},
            ):
                result = await parser.parse("https://www.example.com/article", html=SAMPLE_HTML)

        assert result is not None
        assert result.published_at == published

    @pytest.mark.asyncio
    async def test_parse_creates_excerpt(self) -> None:
        parser = ArticleParser()
        with patch("app.services.content_fetcher.parsers.article_parser.trafilatura") as mock_tf:
            mock_tf.extract.return_value = "This is the article content for excerpt testing."

            with patch.object(parser, "extract_metadata", return_value={"title": "Test"}):
                result = await parser.parse("https://www.example.com/article", html=SAMPLE_HTML)

        assert result is not None
        assert result.excerpt is not None

    @pytest.mark.asyncio
    async def test_parse_includes_word_count(self) -> None:
        parser = ArticleParser()
        with patch("app.services.content_fetcher.parsers.article_parser.trafilatura") as mock_tf:
            mock_tf.extract.return_value = "One two three four five."

            with patch.object(parser, "extract_metadata", return_value={"title": "Test"}):
                result = await parser.parse("https://www.example.com/article", html=SAMPLE_HTML)

        assert result is not None
        assert result.metadata["word_count"] == 5

    @pytest.mark.asyncio
    async def test_parse_includes_language(self) -> None:
        parser = ArticleParser()
        with patch("app.services.content_fetcher.parsers.article_parser.trafilatura") as mock_tf:
            mock_tf.extract.return_value = "Content here."

            with patch.object(
                parser, "extract_metadata",
                return_value={"title": "Test", "language": "en"},
            ):
                result = await parser.parse("https://www.example.com/article", html=SAMPLE_HTML)

        assert result is not None
        assert result.metadata["language"] == "en"

    @pytest.mark.asyncio
    async def test_parse_handles_exception(self) -> None:
        parser = ArticleParser()
        with patch("app.services.content_fetcher.parsers.article_parser.trafilatura") as mock_tf:
            mock_tf.extract.side_effect = Exception("extraction error")

            result = await parser.parse("https://www.example.com/article", html=SAMPLE_HTML)

        assert result is None

    @pytest.mark.asyncio
    async def test_parse_uses_og_title_when_no_meta_title(self) -> None:
        parser = ArticleParser()
        with patch("app.services.content_fetcher.parsers.article_parser.trafilatura") as mock_tf:
            mock_tf.extract.return_value = "Content here."

            with patch.object(
                parser, "extract_metadata",
                return_value={"og_title": "OG Title"},
            ):
                result = await parser.parse("https://www.example.com/article", html=SAMPLE_HTML)

        # extract_metadata doesn't set "title", so _extract_title_from_html is called
        assert result is not None


# ---------------------------------------------------------------------------
# extract_metadata
# ---------------------------------------------------------------------------


class TestExtractMetadata:
    """Tests for ArticleParser.extract_metadata."""

    def test_extracts_author_from_meta(self) -> None:
        parser = ArticleParser()
        html = '<html><head><meta name="author" content="John Doe"></head><body></body></html>'
        result = parser.extract_metadata(html, "https://example.com")
        assert result.get("author") == "John Doe"

    def test_extracts_description(self) -> None:
        parser = ArticleParser()
        html = '<html><head><meta name="description" content="Article description"></head><body></body></html>'
        result = parser.extract_metadata(html, "https://example.com")
        assert result.get("description") == "Article description"

    def test_extracts_og_description(self) -> None:
        parser = ArticleParser()
        html = '<html><head><meta property="og:description" content="OG Description"></head><body></body></html>'
        result = parser.extract_metadata(html, "https://example.com")
        assert result.get("description") == "OG Description"

    def test_extracts_published_time(self) -> None:
        parser = ArticleParser()
        html = '<html><head><meta property="article:published_time" content="2024-01-15T12:00:00+00:00"></head><body></body></html>'
        result = parser.extract_metadata(html, "https://example.com")
        assert result.get("published_at") is not None
        assert isinstance(result["published_at"], datetime)

    def test_extracts_modified_time(self) -> None:
        parser = ArticleParser()
        html = '<html><head><meta property="article:modified_time" content="2024-01-16T12:00:00+00:00"></head><body></body></html>'
        result = parser.extract_metadata(html, "https://example.com")
        assert result.get("updated_at") is not None

    def test_extracts_og_title(self) -> None:
        parser = ArticleParser()
        html = '<html><head><meta property="og:title" content="OG Title"></head><body></body></html>'
        result = parser.extract_metadata(html, "https://example.com")
        assert result.get("og_title") == "OG Title"

    def test_extracts_og_url(self) -> None:
        parser = ArticleParser()
        html = '<html><head><meta property="og:url" content="https://example.com/canonical"></head><body></body></html>'
        result = parser.extract_metadata(html, "https://example.com")
        assert result.get("og_url") == "https://example.com/canonical"

    def test_extracts_og_image(self) -> None:
        parser = ArticleParser()
        html = '<html><head><meta property="og:image" content="https://example.com/image.jpg"></head><body></body></html>'
        result = parser.extract_metadata(html, "https://example.com")
        assert result.get("image") == "https://example.com/image.jpg"

    def test_extracts_twitter_creator(self) -> None:
        parser = ArticleParser()
        html = '<html><head><meta name="twitter:creator" content="@johndoe"></head><body></body></html>'
        result = parser.extract_metadata(html, "https://example.com")
        assert result.get("twitter_author") == "@johndoe"

    def test_extracts_article_author(self) -> None:
        parser = ArticleParser()
        html = '<html><head><meta property="article:author" content="Article Author"></head><body></body></html>'
        result = parser.extract_metadata(html, "https://example.com")
        assert result.get("author") == "Article Author"

    def test_extracts_language(self) -> None:
        parser = ArticleParser()
        html = '<html lang="en-US"><head></head><body></body></html>'
        result = parser.extract_metadata(html, "https://example.com")
        assert result.get("language") == "en"

    def test_extracts_chinese_language(self) -> None:
        parser = ArticleParser()
        html = '<html lang="zh-CN"><head></head><body></body></html>'
        result = parser.extract_metadata(html, "https://example.com")
        assert result.get("language") == "zh"

    def test_extracts_jsonld_news_article(self) -> None:
        parser = ArticleParser()
        result = parser.extract_metadata(SAMPLE_HTML_WITH_JSONLD, "https://example.com")
        assert result.get("title") == "News Headline"
        assert result.get("author") == "Jane Doe"

    def test_skips_meta_tags_without_name_or_content(self) -> None:
        parser = ArticleParser()
        html = '<html><head><meta charset="utf-8"><meta name=""><meta content="no-name"></head><body></body></html>'
        result = parser.extract_metadata(html, "https://example.com")
        # Should not crash, and should not have empty entries
        assert isinstance(result, dict)

    def test_handles_malformed_jsonld(self) -> None:
        parser = ArticleParser()
        html = '<html><head><script type="application/ld+json">{invalid json}</script></head><body></body></html>'
        result = parser.extract_metadata(html, "https://example.com")
        # Should not crash
        assert isinstance(result, dict)

    def test_handles_empty_html(self) -> None:
        parser = ArticleParser()
        result = parser.extract_metadata("", "https://example.com")
        assert isinstance(result, dict)

    def test_handles_jsonld_list(self) -> None:
        parser = ArticleParser()
        html = """<html><head><script type="application/ld+json">
        [{"@type": "NewsArticle", "headline": "List Item", "author": {"name": "Author"}, "datePublished": "2024-01-15T12:00:00+00:00"}]
        </script></head><body></body></html>"""
        result = parser.extract_metadata(html, "https://example.com")
        assert result.get("title") == "List Item"


# ---------------------------------------------------------------------------
# detect_canonical
# ---------------------------------------------------------------------------


class TestDetectCanonical:
    """Tests for ArticleParser.detect_canonical."""

    def test_detects_canonical_link(self) -> None:
        parser = ArticleParser()
        html = '<html><head><link rel="canonical" href="https://www.example.com/canonical"></head><body></body></html>'
        result = parser.detect_canonical(html)
        assert result == "https://www.example.com/canonical"

    def test_detects_og_url(self) -> None:
        parser = ArticleParser()
        html = '<html><head><meta property="og:url" content="https://www.example.com/og-url"></head><body></body></html>'
        result = parser.detect_canonical(html)
        assert result == "https://www.example.com/og-url"

    def test_prefers_canonical_over_og_url(self) -> None:
        parser = ArticleParser()
        html = """
        <html><head>
            <link rel="canonical" href="https://www.example.com/canonical">
            <meta property="og:url" content="https://www.example.com/og-url">
        </head><body></body></html>
        """
        result = parser.detect_canonical(html)
        assert result == "https://www.example.com/canonical"

    def test_returns_none_when_no_canonical(self) -> None:
        parser = ArticleParser()
        html = "<html><head></head><body></body></html>"
        result = parser.detect_canonical(html)
        assert result is None

    def test_returns_none_for_empty_href(self) -> None:
        parser = ArticleParser()
        html = '<html><head><link rel="canonical" href=""></head><body></body></html>'
        result = parser.detect_canonical(html)
        assert result is None

    def test_handles_malformed_html(self) -> None:
        parser = ArticleParser()
        html = "<html><head><link rel=canonical"
        result = parser.detect_canonical(html)
        # Should not crash
        assert result is None or isinstance(result, str)


# ---------------------------------------------------------------------------
# _extract_title_from_html
# ---------------------------------------------------------------------------


class TestExtractTitleFromHtml:
    """Tests for ArticleParser._extract_title_from_html."""

    def test_extracts_from_title_tag(self) -> None:
        parser = ArticleParser()
        html = "<html><head><title>Page Title</title></head><body></body></html>"
        result = parser._extract_title_from_html(html)
        assert result == "Page Title"

    def test_extracts_from_og_title(self) -> None:
        parser = ArticleParser()
        html = '<html><head><meta property="og:title" content="OG Title"></head><body></body></html>'
        result = parser._extract_title_from_html(html)
        assert result == "OG Title"

    def test_extracts_from_h1(self) -> None:
        parser = ArticleParser()
        html = "<html><head></head><body><h1>H1 Title</h1></body></html>"
        result = parser._extract_title_from_html(html)
        assert result == "H1 Title"

    def test_prefers_title_tag_over_og_and_h1(self) -> None:
        parser = ArticleParser()
        html = """
        <html><head>
            <title>Title Tag</title>
            <meta property="og:title" content="OG Title">
        </head><body><h1>H1 Title</h1></body></html>
        """
        result = parser._extract_title_from_html(html)
        assert result == "Title Tag"

    def test_returns_none_when_no_title(self) -> None:
        parser = ArticleParser()
        html = "<html><head></head><body></body></html>"
        result = parser._extract_title_from_html(html)
        assert result is None

    def test_returns_none_for_empty_title(self) -> None:
        parser = ArticleParser()
        html = "<html><head><title></title></head><body></body></html>"
        result = parser._extract_title_from_html(html)
        assert result is None


# ---------------------------------------------------------------------------
# _create_excerpt
# ---------------------------------------------------------------------------


class TestCreateExcerpt:
    """Tests for ArticleParser._create_excerpt."""

    def test_creates_excerpt_from_content(self) -> None:
        parser = ArticleParser()
        content = "This is a short article content."
        result = parser._create_excerpt(content)
        assert result == "This is a short article content."

    def test_truncates_long_content(self) -> None:
        parser = ArticleParser()
        content = " ".join(["word"] * 200)
        result = parser._create_excerpt(content, max_length=100)
        assert len(result) <= 103  # 100 + "..."
        assert result.endswith("...")

    def test_returns_none_for_empty_content(self) -> None:
        parser = ArticleParser()
        result = parser._create_excerpt("")
        assert result is None

    def test_cleans_whitespace(self) -> None:
        parser = ArticleParser()
        content = "Hello   World\n\nNew   Line"
        result = parser._create_excerpt(content)
        assert "  " not in result
        assert "\n" not in result

    def test_custom_max_length(self) -> None:
        parser = ArticleParser()
        content = "A " * 100
        result = parser._create_excerpt(content, max_length=50)
        assert len(result) <= 53  # 50 + "..."


# ---------------------------------------------------------------------------
# _parse_iso_date
# ---------------------------------------------------------------------------


class TestParseIsoDate:
    """Tests for ArticleParser._parse_iso_date."""

    def test_parses_iso_date_with_timezone(self) -> None:
        parser = ArticleParser()
        result = parser._parse_iso_date("2024-01-15T12:00:00+00:00")
        assert result is not None
        assert result.year == 2024

    def test_parses_iso_date_with_z(self) -> None:
        parser = ArticleParser()
        result = parser._parse_iso_date("2024-01-15T12:00:00Z")
        assert result is not None
        assert result.year == 2024

    def test_returns_none_for_empty_string(self) -> None:
        parser = ArticleParser()
        result = parser._parse_iso_date("")
        assert result is None

    def test_returns_none_for_none(self) -> None:
        parser = ArticleParser()
        result = parser._parse_iso_date(None)
        assert result is None

    def test_returns_none_for_invalid_date(self) -> None:
        parser = ArticleParser()
        result = parser._parse_iso_date("not-a-date")
        assert result is None


# ---------------------------------------------------------------------------
# _extract_author_from_jsonld
# ---------------------------------------------------------------------------


class TestExtractAuthorFromJsonLd:
    """Tests for ArticleParser._extract_author_from_jsonld."""

    def test_string_author(self) -> None:
        parser = ArticleParser()
        result = parser._extract_author_from_jsonld("John Doe")
        assert result == "John Doe"

    def test_dict_author(self) -> None:
        parser = ArticleParser()
        result = parser._extract_author_from_jsonld({"name": "Jane Doe"})
        assert result == "Jane Doe"

    def test_list_author(self) -> None:
        parser = ArticleParser()
        result = parser._extract_author_from_jsonld([{"name": "Author One"}])
        assert result == "Author One"

    def test_list_of_strings(self) -> None:
        parser = ArticleParser()
        result = parser._extract_author_from_jsonld(["Author One", "Author Two"])
        assert result == "Author One"

    def test_returns_none_for_none(self) -> None:
        parser = ArticleParser()
        result = parser._extract_author_from_jsonld(None)
        assert result is None

    def test_returns_none_for_empty_list(self) -> None:
        parser = ArticleParser()
        result = parser._extract_author_from_jsonld([])
        assert result is None

    def test_returns_none_for_unsupported_type(self) -> None:
        parser = ArticleParser()
        result = parser._extract_author_from_jsonld(42)
        assert result is None


# ---------------------------------------------------------------------------
# clean_html
# ---------------------------------------------------------------------------


class TestCleanHtml:
    """Tests for ArticleParser.clean_html."""

    def test_removes_script_tags(self) -> None:
        parser = ArticleParser()
        html = "<html><body><script>alert('xss')</script><p>Content</p></body></html>"
        result = parser.clean_html(html)
        assert "<script>" not in result
        assert "alert" not in result
        assert "Content" in result

    def test_removes_style_tags(self) -> None:
        parser = ArticleParser()
        html = "<html><body><style>body { color: red; }</style><p>Content</p></body></html>"
        result = parser.clean_html(html)
        assert "<style>" not in result
        assert "color" not in result

    def test_removes_noscript_tags(self) -> None:
        parser = ArticleParser()
        html = "<html><body><noscript>Enable JS</noscript><p>Content</p></body></html>"
        result = parser.clean_html(html)
        assert "<noscript>" not in result

    def test_removes_html_comments(self) -> None:
        parser = ArticleParser()
        html = "<html><body><!-- This is a comment --><p>Content</p></body></html>"
        result = parser.clean_html(html)
        assert "<!--" not in result
        assert "This is a comment" not in result

    def test_preserves_content(self) -> None:
        parser = ArticleParser()
        html = "<html><body><p>Hello World</p></body></html>"
        result = parser.clean_html(html)
        assert "Hello World" in result


# ---------------------------------------------------------------------------
# generate_content_hash
# ---------------------------------------------------------------------------


class TestGenerateContentHash:
    """Tests for ArticleParser.generate_content_hash."""

    def test_generates_sha256_hash(self) -> None:
        parser = ArticleParser()
        result = parser.generate_content_hash("test content")
        assert isinstance(result, str)
        assert len(result) == 64  # SHA256 hex length

    def test_same_content_same_hash(self) -> None:
        parser = ArticleParser()
        hash1 = parser.generate_content_hash("same content")
        hash2 = parser.generate_content_hash("same content")
        assert hash1 == hash2

    def test_different_content_different_hash(self) -> None:
        parser = ArticleParser()
        hash1 = parser.generate_content_hash("content a")
        hash2 = parser.generate_content_hash("content b")
        assert hash1 != hash2

    def test_normalizes_whitespace(self) -> None:
        parser = ArticleParser()
        hash1 = parser.generate_content_hash("hello   world")
        hash2 = parser.generate_content_hash("hello world")
        assert hash1 == hash2

    def test_case_insensitive(self) -> None:
        parser = ArticleParser()
        hash1 = parser.generate_content_hash("Hello World")
        hash2 = parser.generate_content_hash("hello world")
        assert hash1 == hash2

    def test_returns_empty_for_empty_content(self) -> None:
        parser = ArticleParser()
        result = parser.generate_content_hash("")
        assert result == ""


# ---------------------------------------------------------------------------
# estimate_word_count
# ---------------------------------------------------------------------------


class TestEstimateWordCount:
    """Tests for ArticleParser.estimate_word_count."""

    def test_counts_words(self) -> None:
        parser = ArticleParser()
        result = parser.estimate_word_count("one two three four five")
        assert result == 5

    def test_returns_zero_for_empty_content(self) -> None:
        parser = ArticleParser()
        result = parser.estimate_word_count("")
        assert result == 0

    def test_handles_punctuation(self) -> None:
        parser = ArticleParser()
        result = parser.estimate_word_count("Hello, world! How are you?")
        assert result == 5

    def test_handles_special_characters(self) -> None:
        parser = ArticleParser()
        result = parser.estimate_word_count("C++ Python3 Node.js")
        assert result >= 2

    def test_returns_zero_for_none_content(self) -> None:
        parser = ArticleParser()
        result = parser.estimate_word_count(None)
        assert result == 0


# ---------------------------------------------------------------------------
# Additional coverage: parse() integration, metadata error path, date edge cases
# ---------------------------------------------------------------------------


class TestParseIntegration:
    """Integration-style tests for ArticleParser.parse without deep mocking."""

    @pytest.mark.asyncio
    async def test_parse_full_extraction_with_metadata(self) -> None:
        """parse() successfully extracts content, metadata, canonical URL, author, published_at."""
        parser = ArticleParser()
        html = """
        <html lang="en">
        <head>
            <title>Full Integration Article</title>
            <meta name="author" content="Integration Author">
            <meta property="article:published_time" content="2024-03-20T09:00:00+00:00">
            <link rel="canonical" href="https://www.example.com/integration-article">
        </head>
        <body><p>Full article content for integration testing.</p></body>
        </html>
        """
        with patch("app.services.content_fetcher.parsers.article_parser.trafilatura") as mock_tf:
            mock_tf.extract.return_value = "Full article content for integration testing."

            result = await parser.parse("https://www.example.com/article", html=html)

        assert result is not None
        assert result.title == "Full Integration Article"
        assert result.url == "https://www.example.com/integration-article"
        assert result.content == "Full article content for integration testing."
        assert result.author == "Integration Author"
        assert result.published_at is not None
        assert result.published_at.year == 2024
        assert result.metadata["original_url"] == "https://www.example.com/article"
        assert result.metadata["canonical_url"] == "https://www.example.com/integration-article"
        assert result.metadata["language"] == "en"

    @pytest.mark.asyncio
    async def test_parse_uses_og_title_as_fallback_when_no_meta_title(self) -> None:
        """When extract_metadata returns og_title but not title, _extract_title_from_html is used."""
        parser = ArticleParser()
        html = """
        <html lang="en"><head>
        <meta property="og:title" content="OG Fallback Title">
        </head><body><p>Content.</p></body></html>
        """
        with patch("app.services.content_fetcher.parsers.article_parser.trafilatura") as mock_tf:
            mock_tf.extract.return_value = "Content here."

            # extract_metadata will set og_title, not title -> _extract_title_from_html is called
            result = await parser.parse("https://www.example.com/article", html=html)

        assert result is not None
        # The title should come from _extract_title_from_html (og:title in HTML)
        assert result.title is not None

    @pytest.mark.asyncio
    async def test_parse_includes_raw_metadata(self) -> None:
        """parse() includes raw_metadata in its metadata output."""
        parser = ArticleParser()
        html = '<html lang="en"><head><title>Title</title></head><body><p>Content.</p></body></html>'
        with patch("app.services.content_fetcher.parsers.article_parser.trafilatura") as mock_tf:
            mock_tf.extract.return_value = "Some content."

            result = await parser.parse("https://www.example.com/article", html=html)

        assert result is not None
        assert "raw_metadata" in result.metadata


class TestExtractMetadataAdditional:
    """Additional tests for extract_metadata edge cases."""

    def test_handles_error_during_extraction(self) -> None:
        """extract_metadata returns empty dict when BeautifulSoup raises."""
        parser = ArticleParser()
        with patch(
            "app.services.content_fetcher.parsers.article_parser.BeautifulSoup",
            side_effect=Exception("parse error"),
        ):
            result = parser.extract_metadata("<html></html>", "https://example.com")

        assert isinstance(result, dict)
        assert len(result) == 0

    def test_extracts_language_without_region(self) -> None:
        """Language extraction with simple lang code (no hyphen)."""
        parser = ArticleParser()
        html = '<html lang="fr"><head></head><body></body></html>'
        result = parser.extract_metadata(html, "https://example.com")
        assert result.get("language") == "fr"

    def test_jsonld_non_newsarticle_type_is_ignored(self) -> None:
        """JSON-LD with a non-NewsArticle type should not set title/author."""
        parser = ArticleParser()
        html = """<html><head><script type="application/ld+json">
        {"@type": "BreadcrumbList", "name": "Breadcrumb"}
        </script></head><body></body></html>"""
        result = parser.extract_metadata(html, "https://example.com")
        assert "title" not in result
        assert "author" not in result

    def test_jsonld_non_dict_data_is_ignored(self) -> None:
        """JSON-LD with a non-dict, non-list top-level value is ignored."""
        parser = ArticleParser()
        html = """<html><head><script type="application/ld+json">42</script></head><body></body></html>"""
        result = parser.extract_metadata(html, "https://example.com")
        assert isinstance(result, dict)

    def test_jsonld_empty_list_is_ignored(self) -> None:
        """JSON-LD with an empty list should not set any fields."""
        parser = ArticleParser()
        html = """<html><head><script type="application/ld+json">[]</script></head><body></body></html>"""
        result = parser.extract_metadata(html, "https://example.com")
        assert isinstance(result, dict)
        assert "title" not in result

    def test_meta_tags_with_property_and_content(self) -> None:
        """Meta tags using property attribute (not name) are extracted."""
        parser = ArticleParser()
        html = '<html><head><meta property="og:description" content="OG Desc"></head><body></body></html>'
        result = parser.extract_metadata(html, "https://example.com")
        assert result.get("description") == "OG Desc"


class TestParseIsoDateAdditional:
    """Additional edge-case tests for _parse_iso_date."""

    def test_parses_date_without_timezone(self) -> None:
        parser = ArticleParser()
        result = parser._parse_iso_date("2024-01-15T12:00:00")
        assert result is not None
        assert result.year == 2024

    def test_naive_with_time_keeps_time_component(self) -> None:
        """naive 原样透传 (时区归一在存储层统一做), 时间分量不丢。

        2026-11-29: 此前宽松路径的纯日期提取器先跑, "2024-01-15 20:07"
        被掐成零点 —— 归一因此失效, 也让精确到时分的中国站日期全丢。
        """
        parser = ArticleParser()
        result = parser._parse_iso_date("2024-01-15T20:07:31")
        assert result is not None
        assert result.strftime("%H:%M") == "20:07"
        loose = parser._parse_loose_date("2024-01-15 20:07")
        assert loose is not None
        assert loose.strftime("%H:%M") == "20:07"

    def test_naive_date_only_stays_midnight(self) -> None:
        """纯日期无时间分量, 时区归属无从谈起, 保持零点。"""
        parser = ArticleParser()
        result = parser._parse_iso_date("2024-01-15")
        assert result is not None
        assert (result.hour, result.minute, result.second) == (0, 0, 0)

    def test_aware_dates_unaffected(self) -> None:
        """带时区的日期行为不变: +08:00 → UTC 归一。"""
        parser = ArticleParser()
        result = parser._parse_iso_date("2024-01-15T20:07:31+08:00")
        assert result is not None
        assert result.strftime("%Y-%m-%d %H:%M") == "2024-01-15 12:07"

    def test_returns_none_for_attribute_error(self) -> None:
        """Passing a non-string (e.g., int) should return None via AttributeError."""
        parser = ArticleParser()
        result = parser._parse_iso_date(12345)
        assert result is None


class TestExtractAuthorFromJsonLdAdditional:
    """Additional edge-case tests for _extract_author_from_jsonld."""

    def test_dict_without_name_returns_none(self) -> None:
        parser = ArticleParser()
        result = parser._extract_author_from_jsonld({"@type": "Organization"})
        assert result is None

    def test_list_with_dict_first_element(self) -> None:
        parser = ArticleParser()
        result = parser._extract_author_from_jsonld([{"name": "First Author"}, {"name": "Second Author"}])
        assert result == "First Author"


class TestCreateExcerptAdditional:
    """Additional edge-case tests for _create_excerpt."""

    def test_short_content_not_truncated(self) -> None:
        """Content shorter than max_length is returned as-is (cleaned)."""
        parser = ArticleParser()
        content = "Short content."
        result = parser._create_excerpt(content, max_length=500)
        assert result == "Short content."

    def test_none_content_returns_none(self) -> None:
        """None content returns None (falsy path)."""
        parser = ArticleParser()
        result = parser._create_excerpt(None)
        assert result is None


class TestCleanHtmlAdditional:
    """Additional edge-case tests for clean_html."""

    def test_removes_multiple_script_and_style_tags(self) -> None:
        parser = ArticleParser()
        html = """<html><body>
            <script>var x = 1;</script>
            <style>.cls { color: red; }</style>
            <p>Keep this</p>
            <script>var y = 2;</script>
            <style>.other { margin: 0; }</style>
        </body></html>"""
        result = parser.clean_html(html)
        assert "Keep this" in result
        assert "var x" not in result
        assert "var y" not in result
        assert ".cls" not in result
        assert ".other" not in result

    def test_removes_html_comments_with_content(self) -> None:
        parser = ArticleParser()
        html = "<html><body><!-- comment one --><p>Text</p><!-- comment two --></body></html>"
        result = parser.clean_html(html)
        assert "comment one" not in result
        assert "comment two" not in result
        assert "Text" in result


class TestGenerateContentHashAdditional:
    """Additional edge-case tests for generate_content_hash."""

    def test_none_content_returns_empty(self) -> None:
        """None content (falsy) returns empty string."""
        parser = ArticleParser()
        result = parser.generate_content_hash(None)
        assert result == ""

    def test_hash_deterministic(self) -> None:
        """Same input always produces the same hash."""
        parser = ArticleParser()
        hash1 = parser.generate_content_hash("deterministic content")
        hash2 = parser.generate_content_hash("deterministic content")
        assert hash1 == hash2


class TestDetectCanonicalAdditional:
    """Additional edge-case tests for detect_canonical."""

    def test_handles_exception_gracefully(self) -> None:
        """If BeautifulSoup raises, detect_canonical returns None."""
        parser = ArticleParser()
        with patch(
            "app.services.content_fetcher.parsers.article_parser.BeautifulSoup",
            side_effect=Exception("parse error"),
        ):
            result = parser.detect_canonical("<html></html>")
        assert result is None

    def test_og_url_with_empty_content_returns_none(self) -> None:
        """og:url meta tag with empty content should not be used."""
        parser = ArticleParser()
        html = '<html><head><meta property="og:url" content=""></head><body></body></html>'
        result = parser.detect_canonical(html)
        assert result is None


# ---------------------------------------------------------------------------
# 导航栏目页识别 (2026-11-30)
# ---------------------------------------------------------------------------


class TestNavPageDetection:
    """企业官网栏目/导航页在入库前拒收。

    实测: 乐聚官网 "开发工具"/"最新动态"/"视频中心" 三页被当成文章入库,
    靠通篇行业关键词拿到 p1 相关性 0.85 进了 Top20。
    """

    def _parse(self, parser, title, url, content_html):
        html = f"<html><head><title>{title}</title></head><body>{content_html}</body></html>"
        return parser.parse(url, html)

    @pytest.mark.asyncio
    async def test_nav_title_rejected(self) -> None:
        parser = ArticleParser()
        nav_html = "<ul><li><a>LeMotion</a></li><li><a>运动控制</a></li><li><a>动作重定向</a></li></ul>"
        result = await self._parse(parser, "开发工具 - 乐聚机器人", "https://www.lejurobot.com/zh/service/developer-tools", nav_html)
        assert result is None

    @pytest.mark.asyncio
    async def test_short_title_thin_content_nav_url_rejected(self) -> None:
        parser = ArticleParser()
        nav_html = "<ul><li><a>机器人</a></li>" * 30 + "</ul>"
        result = await self._parse(parser, "视频中心", "https://www.lejurobot.com/zh/news/video-center", nav_html)
        assert result is None

    @pytest.mark.asyncio
    async def test_real_article_passes(self) -> None:
        parser = ArticleParser()
        body = "".join(f"<p>具身智能是人工智能与机器人学交叉的前沿方向，第{i}段讨论了运动控制与多模态感知的融合路径，并给出实验数据与分析。</p>" for i in range(12))
        result = await self._parse(parser, "具身智能运动控制研究综述", "https://example.com/articles/2026/embodied-ai-review", body)
        assert result is not None
        assert result.title == "具身智能运动控制研究综述"

    @pytest.mark.asyncio
    async def test_short_title_with_real_content_passes(self) -> None:
        """短标题但正文有料的真文章不误伤 (URL 不像栏目页即可)。"""
        parser = ArticleParser()
        body = "".join(f"<p>人形机器人关节模组的力矩密度是制约整机性能的关键指标，第{i}段给出测试数据。</p>" for i in range(12))
        result = await self._parse(parser, "突破", "https://example.com/insights/2026/actuator-breakthrough", body)
        assert result is not None
