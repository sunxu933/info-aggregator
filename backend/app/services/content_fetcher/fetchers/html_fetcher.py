"""
HTML fetcher for web page sources.

Fetches articles by parsing HTML pages and extracting content.
"""
import re
from datetime import datetime
from typing import Any

import httpx
from bs4 import BeautifulSoup

from app.core.http_headers import browser_headers
from app.core.ssrf import validate_outbound_url
from app.models.source import Source
from app.services.content_fetcher.fetchers.base import BaseFetcher, FetchError
from app.utils.logger import get_logger

logger = get_logger(__name__)


class HTMLFetcher(BaseFetcher):
    """
    Fetcher for HTML web pages.

    Parses HTML pages to extract article content using heuristics
    for common article structures.
    """

    USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"

    def __init__(self, timeout: int = 30) -> None:
        """
        Initialize the HTML fetcher.

        Args:
            timeout: Request timeout in seconds
        """
        self._timeout = timeout
        self._logger = logger

    async def fetch(self, source: Source) -> list[dict[str, Any]]:
        """
        Fetch articles from an HTML page.

        For blog/news sources, this will look for article links
        in the page and then fetch each article.

        Args:
            source: Source to fetch from

        Returns:
            List of article entry dictionaries

        Raises:
            FetchError: If fetching fails
        """
        try:
            # SSRF guard (legacy fallback chain).
            await validate_outbound_url(source.url)

            # Fetch the main page
            async with httpx.AsyncClient(
                timeout=self._timeout,
                headers=browser_headers({"User-Agent": self.USER_AGENT}),
                follow_redirects=True,
            ) as client:
                response = await client.get(source.url)
                response.raise_for_status()

                soup = BeautifulSoup(response.content, "html.parser")

                # Find article links
                article_links = self._find_article_links(soup, source.url)

                if not article_links:
                    self._logger.warning(f"No article links found on {source.url}")
                    return []

                # Fetch each article (limit to avoid overwhelming)
                entries = []
                for link in article_links[:50]:  # Limit to 50 articles
                    try:
                        article_data = await self._fetch_article(client, link)
                        if article_data:
                            entries.append(article_data)
                    except Exception as e:  # pragma: no cover - _fetch_article already catches all exceptions
                        self._logger.debug(f"Failed to fetch article {link}: {e}")
                        continue

                self._logger.info(f"Fetched {len(entries)} articles from {source.name}")
                return entries

        except httpx.HTTPError as e:
            self._logger.error(f"HTTP error fetching {source.url}: {e}")
            raise FetchError(f"HTTP fetch failed: {e}") from e
        except Exception as e:
            self._logger.error(f"Failed to fetch HTML page {source.url}: {e}")
            raise FetchError(f"HTML fetch failed: {e}") from e

    def _find_article_links(self, soup: BeautifulSoup, base_url: str) -> list[str]:
        """
        Find article links in the HTML page.

        Args:
            soup: BeautifulSoup object
            base_url: Base URL for resolving relative links

        Returns:
            List of article URLs
        """
        from urllib.parse import urljoin, urlparse

        links = []

        # Common CSS selectors for articles
        selectors = [
            "article a[href]",
            "h2 a[href]",
            "h3 a[href]",
            ".post-title a[href]",
            ".entry-title a[href]",
            "article h1 a[href]",
            ".article-title a[href]",
            "[class*='post'] a[href]",
            "[class*='entry'] a[href]",
        ]

        seen_urls = set()

        for selector in selectors:
            for anchor in soup.select(selector):
                href = anchor.get("href")

                if not href:
                    continue

                # Resolve relative URLs
                full_url = urljoin(base_url, href)

                # Only include same-domain links
                parsed_base = urlparse(base_url)
                parsed_url = urlparse(full_url)

                if parsed_url.netloc != parsed_base.netloc:
                    continue

                # Skip common non-article patterns
                if self._is_non_article_url(full_url):
                    continue

                # Deduplicate
                if full_url not in seen_urls:
                    seen_urls.add(full_url)
                    links.append(full_url)

        # Fallback: if CSS selectors found nothing, use URL pattern matching
        # on ALL <a> tags (same approach as WebWorker._is_article_link)
        if not links:
            links = self._find_links_by_pattern(soup, base_url)

        return links

    def _find_links_by_pattern(self, soup: BeautifulSoup, base_url: str) -> list[str]:
        """
        Fallback: find article links by URL pattern matching on all <a> tags.

        Args:
            soup: BeautifulSoup object
            base_url: Base URL for resolving relative links

        Returns:
            List of article URLs
        """
        import re
        from urllib.parse import urljoin, urlparse

        article_patterns = [
            r"/article/", r"/news/", r"/post/", r"/blog/",
            r"/story/", r"/detail/", r"/t/", r"/p/",
            r"-article-", r"/\d{4}/\d{2}/",
        ]

        seen = set()
        found = []
        parsed_base = urlparse(base_url)

        for a_tag in soup.find_all("a", href=True):
            href = a_tag["href"]
            full = urljoin(base_url, href)
            parsed = urlparse(full)

            # Same-domain only
            if parsed.netloc != parsed_base.netloc:
                continue
            # Skip non-article patterns
            if self._is_non_article_url(full):
                continue
            # Match article URL patterns
            if any(re.search(p, full.lower()) for p in article_patterns):
                if full not in seen:
                    seen.add(full)
                    found.append(full)

        return found

    def _is_non_article_url(self, url: str) -> bool:
        """
        Check if URL is likely not an article.

        Args:
            url: URL to check

        Returns:
            True if URL is likely not an article
        """
        non_article_patterns = [
            r"/category/",
            r"/tag/",
            r"/page/",
            r"/author/",
            r"/search/",
            r"/feed",
            r"/rss",
            r"/comment",
            r"/wp-content/",
            r".css$",
            r".js$",
            r"/#",
        ]

        return any(re.search(pattern, url, re.IGNORECASE) for pattern in non_article_patterns)

    async def _fetch_article(
        self, client: httpx.AsyncClient, url: str
    ) -> dict[str, Any] | None:
        """
        Fetch a single article.

        Args:
            client: HTTP client
            url: Article URL

        Returns:
            Article data dictionary or None
        """
        try:
            response = await client.get(url)
            response.raise_for_status()

            soup = BeautifulSoup(response.content, "html.parser")

            # Extract article data
            title = self._extract_title(soup)
            if not title:
                return None

            content = self._extract_content(soup)
            author = self._extract_author(soup)
            published = self._extract_published_date(soup)

            # Clean content
            content = self._clean_content(content)

            # Estimate word count
            word_count = len(content.split()) if content else 0

            # Detect language
            language = self._detect_language(content)

            return {
                "title": title,
                "url": url,
                "content": content,
                "excerpt": content[:1000] if len(content) > 1000 else content,
                "author": author,
                "published": published,
                "tags": [],
                "language": language,
                "word_count": word_count,
            }

        except Exception as e:
            self._logger.debug(f"Failed to fetch article {url}: {e}")
            return None

    def _extract_title(self, soup: BeautifulSoup) -> str | None:
        """
        Extract article title from HTML.

        Args:
            soup: BeautifulSoup object

        Returns:
            Title string or None
        """
        # Try common selectors
        selectors = [
            "h1",
            "article h1",
            ".post-title",
            ".entry-title",
            ".article-title",
            "title",
        ]

        for selector in selectors:
            element = soup.select_one(selector)
            if element:
                title = element.get_text(strip=True)
                if title:
                    return title[:500]

        return None

    def _extract_content(self, soup: BeautifulSoup) -> str:
        """
        Extract article content from HTML.

        Args:
            soup: BeautifulSoup object

        Returns:
            Content string
        """
        # Try common content selectors
        selectors = [
            "article",
            ".post-content",
            ".entry-content",
            ".article-content",
            ".content",
            "main",
        ]

        content_element = None
        for selector in selectors:
            content_element = soup.select_one(selector)
            if content_element:
                break

        if not content_element:
            # Fallback to body
            content_element = soup.find("body")

        if not content_element:
            return ""

        # Get text content
        paragraphs = content_element.find_all("p")
        if paragraphs:
            return " ".join(p.get_text(strip=True) for p in paragraphs)

        # Fallback to all text
        return content_element.get_text(separator=" ", strip=True)

    def _extract_author(self, soup: BeautifulSoup) -> str:
        """
        Extract author from HTML.

        Args:
            soup: BeautifulSoup object

        Returns:
            Author string
        """
        # Try common author selectors
        selectors = [
            ".author",
            ".post-author",
            ".entry-author",
            "[rel='author']",
            "meta[name='author']",
        ]

        for selector in selectors:
            element = soup.select_one(selector)
            if element:
                if element.name == "meta":
                    author = element.get("content", "")
                else:
                    author = element.get_text(strip=True)

                if author:
                    return author[:200]

        return ""

    def _extract_published_date(self, soup: BeautifulSoup) -> datetime | None:
        """
        Extract publication date from HTML.

        Args:
            soup: BeautifulSoup object

        Returns:
            Datetime or None
        """
        # Try meta tags
        meta_selectors = [
            'meta[property="article:published_time"]',
            'meta[name="published_date"]',
            'meta[name="date"]',
            'meta[property="article:modified_time"]',
        ]

        for selector in meta_selectors:
            element = soup.select_one(selector)
            if element:
                date_str = element.get("content")
                if date_str:
                    return self._parse_date(date_str)

        # Try common date elements
        date_selectors = [
            ".published",
            ".post-date",
            ".entry-date",
            "time[datetime]",
        ]

        for selector in date_selectors:
            element = soup.select_one(selector)
            if element:
                date_str = element.get("datetime") or element.get_text(strip=True)
                if date_str:
                    return self._parse_date(date_str)

        return None

    def _parse_date(self, date_str: str) -> datetime | None:
        """
        Parse date string to datetime.

        Args:
            date_str: Date string

        Returns:
            Datetime or None
        """
        from dateutil import parser as date_parser

        try:
            return date_parser.parse(date_str)
        except Exception:
            return None

    def _clean_content(self, content: str) -> str:
        """
        Clean content text.

        Args:
            content: Raw content

        Returns:
            Cleaned content
        """
        # Remove extra whitespace
        content = " ".join(content.split())

        # Remove common non-content patterns
        patterns = [
            r"Share this:.*?$",
            r"Related posts:.*?$",
            r"Leave a comment.*?$",
        ]

        for pattern in patterns:
            content = re.sub(pattern, "", content, flags=re.IGNORECASE | re.MULTILINE)

        return content.strip()

    def _detect_language(self, text: str) -> str | None:
        """
        Detect language from text.

        Args:
            text: Text to analyze

        Returns:
            Language code or None
        """
        if not text:
            return None

        # Simple heuristic for Chinese
        chinese_chars = sum(1 for c in text if "一" <= c <= "鿿")

        if chinese_chars > len(text) * 0.3:
            return "zh"

        return "en"
