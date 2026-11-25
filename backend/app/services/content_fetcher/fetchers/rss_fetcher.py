"""
RSS feed fetcher for RSS/Atom sources.

Fetches articles from RSS and Atom feeds using feedparser.
"""
import contextlib
from datetime import UTC, datetime
from typing import Any, cast

import feedparser

from app.core.http_headers import browser_headers
from app.core.ssrf import ssrf_guarded_client, validate_outbound_url
from app.models.source import Source
from app.services.content_fetcher.fetchers.base import BaseFetcher, FetchError
from app.utils.logger import get_logger
from app.utils.textutils import count_words

logger = get_logger(__name__)


class RSSFetcher(BaseFetcher):
    """
    Fetcher for RSS and Atom feeds.

    Uses feedparser to parse feeds and extract article entries.
    """

    USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"

    def __init__(self, timeout: int = 30) -> None:
        """
        Initialize the RSS fetcher.

        Args:
            timeout: Request timeout in seconds
        """
        self._timeout = timeout
        self._logger = logger

    async def fetch(self, source: Source) -> list[dict[str, Any]]:
        """
        Fetch articles from an RSS/Atom feed.

        Args:
            source: Source with rss_url

        Returns:
            List of article entry dictionaries

        Raises:
            FetchError: If fetching fails
        """
        if not source.rss_url:
            raise FetchError(f"Source {source.id} has no RSS URL")

        try:
            # SSRF guard (legacy fallback chain).
            await validate_outbound_url(source.rss_url)

            # Parse the feed
            feed = await self._parse_feed(source.rss_url)

            if not feed or not feed.get("entries"):
                self._logger.warning(f"No entries found in feed {source.rss_url}")
                return []

            # Extract entries
            entries = []
            for entry in feed.get("entries", [])[:100]:  # Limit to 100 entries
                article_data = self._extract_entry(entry, source)
                if article_data.get("url"):
                    entries.append(article_data)

            self._logger.info(f"Fetched {len(entries)} entries from {source.name}")
            return entries

        except Exception as e:
            self._logger.error(f"Failed to fetch RSS feed {source.rss_url}: {e}")
            raise FetchError(f"RSS fetch failed: {e}") from e

    async def _parse_feed(self, feed_url: str) -> dict[str, Any] | None:
        """
        Parse an RSS/Atom feed.

        Args:
            feed_url: URL of the feed

        Returns:
            Parsed feed data or None if failed
        """
        import httpx

        try:
            # SSRF 守卫: 补上重定向跳发的逐跳校验 (此前仅入口 URL 预检)
            async with ssrf_guarded_client(
                timeout=self._timeout,
                headers=browser_headers({"User-Agent": self.USER_AGENT}),
                follow_redirects=True,
            ) as client:
                response = await client.get(feed_url)
                response.raise_for_status()

                # Parse the feed content
                # feedparser 无 stubs（模块为 Any），运行时返回 FeedParserDict
                # （dict 的鸭子类型），cast 收窄
                feed = feedparser.parse(response.content)

                # Check for errors
                if feed.get("bozo") and feed.get("bozo_exception"):
                    self._logger.warning(
                        f"Feed parsing warning for {feed_url}: {feed.bozo_exception}"
                    )

                return cast("dict[str, Any]", feed)

        except httpx.HTTPError as e:
            self._logger.error(f"HTTP error fetching feed {feed_url}: {e}")
            return None
        except Exception as e:
            self._logger.error(f"Error parsing feed {feed_url}: {e}")
            return None

    def _extract_entry(
        self, entry: dict[str, Any], source: Source
    ) -> dict[str, Any]:
        """
        Extract article data from a feed entry.

        Args:
            entry: Feed entry dictionary
            source: Source for context

        Returns:
            Article data dictionary
        """
        # Get URL
        url = entry.get("link") or entry.get("id")

        if not url:
            return {}

        # Get title
        title = entry.get("title", "")

        # Get content
        content = ""
        summary = entry.get("summary", "")

        # Try to get full content
        if hasattr(entry, "content") and entry.content:
            for content_item in entry.content:
                if content_item.get("type") in ("text/html", "text/plain"):
                    content = content_item.get("value", "")
                    break

        # Fallback to summary
        if not content and summary:
            content = summary

        # Clean HTML from content (basic)
        if content:
            content = self._strip_html(content)

        if summary:
            summary = self._strip_html(summary)

        # Get author
        author = entry.get("author", "")
        if hasattr(entry, "author_detail"):
            author = entry.author_detail.get("name", author)

        # Get published date
        published = None
        if entry.get("published_parsed"):
            with contextlib.suppress(TypeError, ValueError):
                # struct_time 前 6 个字段是 (year, month, day, hour, minute, second)，
                # 定长 tuple cast 让 mypy 确认 tzinfo 不会被位置参数占用
                published = datetime(
                    *cast("tuple[int, int, int, int, int, int]", entry["published_parsed"][:6]),
                    tzinfo=UTC,
                )

        # Extract tags
        tags = []
        for tag in entry.get("tags", []):
            if isinstance(tag, dict):
                term = tag.get("term", tag.get("label", ""))
                if term:
                    tags.append(term)

        # Estimate word count (count_words: CJK 逐字, split() 对中文失效)
        word_count = count_words(content)

        # Detect language (basic detection from feed or content)
        language = entry.get("feed_language") or self._detect_language(content)

        return {
            "title": title,
            "url": url,
            "content": content,
            "excerpt": summary[:1000] if summary else None,
            "author": author,
            "published": published,
            "tags": tags,
            "language": language,
            "word_count": word_count,
        }

    def _strip_html(self, html: str) -> str:
        """
        Strip HTML tags from text.

        Args:
            html: HTML string

        Returns:
            Plain text
        """
        import re

        # Remove HTML tags
        text = re.sub(r"<[^>]+>", " ", html)
        # Replace HTML entities
        text = re.sub(r"&nbsp;", " ", text)
        text = re.sub(r"&amp;", "&", text)
        text = re.sub(r"&lt;", "<", text)
        text = re.sub(r"&gt;", ">", text)
        text = re.sub(r"&quot;", '"', text)
        text = re.sub(r"&#39;", "'", text)
        # Clean up whitespace
        text = " ".join(text.split())
        return text

    def _detect_language(self, text: str) -> str | None:
        """
        Detect language from text (basic implementation).

        Args:
            text: Text to analyze

        Returns:
            Language code or None
        """
        if not text:
            return None

        # Simple heuristic: check for common Chinese characters
        chinese_chars = sum(1 for c in text if "一" <= c <= "鿿")

        if chinese_chars > len(text) * 0.3:  # 30% Chinese characters
            return "zh"

        # Default to English
        return "en"
