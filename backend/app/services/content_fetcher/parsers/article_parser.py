"""
Article parser for extracting content from HTML.

Uses trafilatura for main content extraction with fallback strategies.
"""

import hashlib
import re
from datetime import datetime
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from app.utils.lazy_import import LazyModule
from app.utils.logger import get_logger

from ..models import ArticleData

logger = get_logger(__name__)

# trafilatura costs ~32 MB resident and is only needed on the fetch path.
trafilatura = LazyModule("trafilatura")


class ArticleParser:
    """
    Parser for extracting article content from HTML.

    Handles main content extraction, metadata extraction, and cleaning.
    """

    # NOTE: trafilatura >= 2.0 removed the `config` submodule.
    # Extraction now uses sensible defaults without an explicit config object.

    def __init__(self) -> None:
        """Initialize the article parser."""
        self._logger = logger

    async def parse(self, url: str, html: str | None = None) -> ArticleData | None:
        """
        Parse article content from URL or HTML.

        Args:
            url: Article URL
            html: Optional HTML content (if already fetched)

        Returns:
            ArticleData object or None
        """
        if html is None:
            # Fetch HTML (implement if needed)
            self._logger.warning(f"No HTML provided for {url}")
            return None

        try:
            # Extract main content
            content = trafilatura.extract(
                html,
                include_comments=False,
                include_tables=True,
            )

            if not content:
                self._logger.debug(f"No content extracted from {url}")
                return None

            # Extract metadata
            metadata = self.extract_metadata(html, url)

            # Get title
            title = metadata.get("title") or self._extract_title_from_html(html)

            if not title:
                self._logger.debug(f"No title found for {url}")
                return None

            # Get excerpt
            excerpt = self._create_excerpt(content)

            # Detect canonical URL
            canonical = self.detect_canonical(html)
            # Canonical/og:url may be a relative path (e.g. sspai.com emits
            # <link rel="canonical" href="/post/123">); resolve against the
            # page URL so articles are never stored with a bare path.
            final_url = urljoin(url, canonical) if canonical else url

            # Get author
            author = metadata.get("author")

            # Get published date
            published_at = metadata.get("published_at")

            # Build article data
            return ArticleData(
                title=title,
                url=final_url,
                content=content,
                excerpt=excerpt,
                author=author,
                published_at=published_at,
                metadata={
                    "original_url": url,
                    "canonical_url": canonical,
                    "word_count": len(content.split()),
                    "language": metadata.get("language"),
                    "raw_metadata": metadata,
                },
            )

        except Exception as e:
            self._logger.error(f"Error parsing article {url}: {e}")
            return None

    def extract_metadata(self, html: str, base_url: str) -> dict[str, Any]:
        """
        Extract metadata from HTML.

        Args:
            html: HTML content
            base_url: Base URL for resolving links

        Returns:
            Dictionary with metadata
        """
        metadata = {}

        try:
            soup = BeautifulSoup(html, "html.parser")

            # Extract meta tags
            meta_tags = soup.find_all("meta")

            for tag in meta_tags:
                name = tag.get("name") or tag.get("property")
                content = tag.get("content")

                if not name or not content:
                    continue

                # Map common meta tags
                if name in ("author", "article:author"):
                    metadata["author"] = content
                elif name in ("description", "og:description"):
                    metadata["description"] = content
                elif name == "article:published_time":
                    metadata["published_at"] = self._parse_iso_date(content)
                elif name == "article:modified_time":
                    metadata["updated_at"] = self._parse_iso_date(content)
                elif name == "og:title":
                    metadata["og_title"] = content
                elif name == "og:url":
                    metadata["og_url"] = content
                elif name == "og:image":
                    metadata["image"] = content
                elif name == "twitter:creator":
                    metadata["twitter_author"] = content

            # Try JSON-LD structured data
            json_ld = soup.find("script", type="application/ld+json")
            if json_ld:
                import json

                try:
                    data = json.loads(json_ld.string)
                    if isinstance(data, list) and data:
                        data = data[0]

                    if isinstance(data, dict):
                        if data.get("@type") == "NewsArticle":
                            metadata["title"] = data.get("headline")
                            metadata["author"] = self._extract_author_from_jsonld(
                                data.get("author")
                            )
                            metadata["published_at"] = self._parse_iso_date(
                                data.get("datePublished")
                            )
                except (json.JSONDecodeError, TypeError):
                    pass

            # Detect language from html tag
            html_tag = soup.find("html")
            if html_tag:
                lang = html_tag.get("lang")
                if lang:
                    metadata["language"] = lang.split("-")[0]

        except Exception as e:
            self._logger.debug(f"Error extracting metadata: {e}")

        return metadata

    def detect_canonical(self, html: str) -> str | None:
        """
        Detect canonical URL from HTML.

        Args:
            html: HTML content

        Returns:
            Canonical URL or None
        """
        try:
            soup = BeautifulSoup(html, "html.parser")

            # Find canonical link
            canonical = soup.find("link", rel="canonical")
            if canonical and canonical.get("href"):
                return canonical["href"]

            # Try og:url
            og_url = soup.find("meta", property="og:url")
            if og_url and og_url.get("content"):
                return og_url["content"]

        except Exception as e:
            self._logger.debug(f"Error detecting canonical: {e}")

        return None

    def _extract_title_from_html(self, html: str) -> str | None:
        """Extract title from HTML."""
        try:
            soup = BeautifulSoup(html, "html.parser")

            # Try title tag
            title_tag = soup.find("title")
            if title_tag and title_tag.string:
                return title_tag.string.strip()

            # Try og:title
            og_title = soup.find("meta", property="og:title")
            if og_title and og_title.get("content"):
                return og_title["content"].strip()

            # Try h1
            h1 = soup.find("h1")
            if h1 and h1.string:
                return h1.string.strip()

        except Exception:
            pass

        return None

    def _create_excerpt(self, content: str, max_length: int = 500) -> str:
        """Create excerpt from content."""
        if not content:
            return None

        # Clean up whitespace
        excerpt = re.sub(r"\s+", " ", content).strip()

        # Truncate
        if len(excerpt) > max_length:
            excerpt = excerpt[:max_length].rsplit(" ", 1)[0] + "..."

        return excerpt

    def _parse_iso_date(self, date_string: str) -> datetime | None:
        """Parse ISO 8601 date string."""
        if not date_string:
            return None

        try:
            return datetime.fromisoformat(date_string.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            return None

    def _extract_author_from_jsonld(self, author_data: Any) -> str | None:
        """Extract author name from JSON-LD author field."""
        if isinstance(author_data, str):
            return author_data

        if isinstance(author_data, dict):
            return author_data.get("name")

        if isinstance(author_data, list) and author_data:
            first = author_data[0]
            if isinstance(first, dict):
                return first.get("name")
            return str(first)

        return None

    def clean_html(self, html: str) -> str:
        """
        Clean HTML by removing scripts, styles, etc.

        Args:
            html: Raw HTML

        Returns:
            Cleaned HTML
        """
        soup = BeautifulSoup(html, "html.parser")

        # Remove script and style tags
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()

        # Remove comments
        from bs4 import Comment

        for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
            comment.extract()

        return str(soup)

    def generate_content_hash(self, content: str) -> str:
        """
        Generate SHA256 hash of content.

        Args:
            content: Content to hash

        Returns:
            Hexadecimal hash string
        """
        if not content:
            return ""

        # Normalize content for hashing
        normalized = re.sub(r"\s+", " ", content).strip().lower()

        return hashlib.sha256(normalized.encode()).hexdigest()

    def estimate_word_count(self, content: str) -> int:
        """
        Estimate word count of content.

        Args:
            content: Content to count

        Returns:
            Estimated word count
        """
        if not content:
            return 0

        # Split by whitespace and count
        words = re.findall(r"\b\w+\b", content)
        return len(words)
