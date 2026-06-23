"""
Web worker for crawling and extracting content from web pages.

Uses Playwright for JavaScript rendering and trafilatura for content extraction.
"""

import asyncio
import re
from urllib.parse import parse_qs, urlencode, urljoin, urlparse, urlunparse

import httpx

from app.models.source import Source
from app.utils.logger import get_logger

from ..models import ArticleData
from ..parsers import ArticleParser

logger = get_logger(__name__)


class WebWorker:
    """
    Worker for fetching content from web pages.

    Handles web crawling, article link extraction, and content parsing.
    """

    DEFAULT_USER_AGENT = "Mozilla/5.0 (compatible; Info-Aggregator/1.0; +https://info-aggregator.example.com/bot)"
    DEFAULT_TIMEOUT = 30
    MAX_PAGES = 50
    MAX_ARTICLES = 100
    REQUEST_DELAY = 1.0  # Delay between requests in seconds
    MAX_CONCURRENT_REQUESTS = 5  # Concurrent request limit

    # Patterns to identify article links
    ARTICLE_PATTERNS = [
        r"/article/",
        r"/news/",
        r"/post/",
        r"/blog/",
        r"/story/",
        r"-article-",
        r"/\d{4}/\d{2}/",  # Date patterns like /2024/01/
    ]

    # Patterns to skip
    SKIP_PATTERNS = [
        r"/tag/",
        r"/category/",
        r"/author/",
        r"/page/",
        r"/archive",
        r"/feed",
        r"/comment",
        r"\.css$",
        r"\.js$",
        r"\.png$",
        r"\.jpg$",
        r"\.gif$",
        r"\.jpeg$",
        r"\.svg$",
        r"\.ico$",
        r"\.woff",
        r"\.ttf",
    ]

    # Tracking parameters to remove from URLs
    TRACKING_PARAMS = {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "fbclid",
        "gclid",
        "msclkid",
    }

    def __init__(self, article_parser: ArticleParser) -> None:
        """
        Initialize the web worker.

        Args:
            article_parser: Article parser for content extraction
        """
        self.article_parser = article_parser
        self._logger = logger

        # HTTP client
        self._client: httpx.AsyncClient | None = None
        self._playwright = None
        self._browser = None
        self._browser_context = None

        # Semaphore for concurrency control
        self._semaphore = asyncio.Semaphore(self.MAX_CONCURRENT_REQUESTS)

        # Rate limiter for requests
        self._rate_limiter = asyncio.Semaphore(self.MAX_CONCURRENT_REQUESTS)

    async def init(self) -> None:
        """Initialize Playwright browser."""
        try:
            from playwright.async_api import Browser, async_playwright

            self._playwright = await async_playwright().start()

            # Use chromium for better compatibility
            self._browser: Browser = await self._playwright.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                    "--disable-dev-shm-usage",
                    "--disable-gpu",
                ],
            )

            # Create browser context with consistent user agent
            self._browser_context = await self._browser.new_context(
                user_agent=self.DEFAULT_USER_AGENT,
                viewport={"width": 1920, "height": 1080},
            )

            self._logger.info("Playwright browser initialized")

        except ImportError:
            self._logger.warning("Playwright not installed, web crawling limited")
        except Exception as e:
            self._logger.error(f"Failed to initialize Playwright: {e}")

    async def shutdown(self) -> None:
        """Shutdown resources."""
        if self._browser_context:
            await self._browser_context.close()
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()
        if self._client:
            await self._client.aclose()

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client."""
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self.DEFAULT_TIMEOUT,
                headers={"User-Agent": self.DEFAULT_USER_AGENT},
                follow_redirects=True,
            )
        return self._client

    async def fetch(self, source: Source) -> list[ArticleData]:
        """
        Fetch articles from a web source.

        Args:
            source: Source to fetch from

        Returns:
            List of ArticleData objects
        """
        try:
            # Start from source URL
            base_url = source.url

            # Extract article links
            article_links = await self.extract_article_links(base_url)

            if not article_links:
                self._logger.warning(f"No article links found for source {source.id}")
                return []

            # Limit number of articles
            article_links = article_links[: self.MAX_ARTICLES]

            # Process articles with concurrency control
            articles = await self.process_article_links(article_links, source)

            self._logger.info(
                f"Fetched {len(articles)} articles from web source {source.id}"
            )

            return articles

        except Exception as e:
            self._logger.error(f"Error fetching web source {source.id}: {e}")
            return []

    async def extract_article_links(
        self,
        base_url: str,
        use_playwright: bool = False,
        wait_for_selector: str | None = None,
    ) -> list[str]:
        """
        Extract article links from a web page.

        Args:
            base_url: URL to extract links from
            use_playwright: Whether to use Playwright for JS rendering
            wait_for_selector: CSS selector to wait for with Playwright

        Returns:
            List of article URLs
        """
        links = set()

        try:
            # Fetch page content
            if use_playwright and self._browser_context:
                html = await self.fetch_page(base_url, wait_for_selector=wait_for_selector)
            else:
                html = await self.fetch_page_http(base_url)

            if not html:
                self._logger.warning(f"No HTML fetched from {base_url}")
                return []

            # Parse HTML and extract links
            links = self._extract_links_from_html(html, base_url)

            self._logger.info(f"Found {len(links)} article links on {base_url}")

            return list(links)

        except Exception as e:
            self._logger.error(f"Error extracting links from {base_url}: {e}")
            return []

    async def fetch_page(
        self,
        url: str,
        wait_for_selector: str | None = None,
        timeout: int = 30000,
    ) -> str | None:
        """
        Fetch page with JavaScript rendering using Playwright.

        Args:
            url: URL to fetch
            wait_for_selector: Optional CSS selector to wait for
            timeout: Page load timeout in milliseconds

        Returns:
            Page HTML or None
        """
        if not self._browser_context:
            self._logger.warning("Playwright browser context not available")
            return None

        async with self._semaphore:  # Limit concurrent Playwright pages
            try:
                from playwright.async_api import Page

                page: Page = await self._browser_context.new_page()

                # Navigate to URL
                await page.goto(url, wait_until="domcontentloaded", timeout=timeout)

                # Wait for specific selector if provided
                if wait_for_selector:
                    await page.wait_for_selector(wait_for_selector, timeout=10000)

                # Wait a bit for dynamic content
                await asyncio.sleep(0.5)

                # Get page content
                html = await page.content()

                await page.close()

                return html

            except Exception as e:
                self._logger.error(f"Playwright error fetching {url}: {e}")
                return None

    async def fetch_page_http(self, url: str) -> str | None:
        """
        Fetch page using HTTP client (no JS rendering).

        Args:
            url: URL to fetch

        Returns:
            Page HTML or None
        """
        try:
            async with self._rate_limiter:  # Rate limiting
                client = await self._get_client()

                response = await client.get(url)
                response.raise_for_status()

                return response.text

        except httpx.HTTPError as e:
            self._logger.error(f"HTTP error fetching {url}: {e}")
            return None
        except Exception as e:
            self._logger.error(f"Error fetching {url}: {e}")
            return None

    def _extract_links_from_html(self, html: str, base_url: str) -> set[str]:
        """
        Extract article links from HTML.

        Args:
            html: HTML content
            base_url: Base URL for resolving relative links

        Returns:
            Set of article URLs
        """
        links = set()

        try:
            from bs4 import BeautifulSoup

            soup = BeautifulSoup(html, "html.parser")

            # Find all links
            for a_tag in soup.find_all("a", href=True):
                href = a_tag["href"]

                # Resolve relative URLs
                if not href.startswith("http"):
                    href = urljoin(base_url, href)

                # Check if it looks like an article
                if self._is_article_link(href, base_url):
                    # Normalize URL
                    normalized = self._normalize_url(href)
                    links.add(normalized)

        except Exception as e:
            self._logger.debug(f"Error extracting links from HTML: {e}")

        return links

    def _is_article_link(self, url: str, base_url: str) -> bool:
        """
        Check if URL looks like an article link.

        Args:
            url: URL to check
            base_url: Base URL for domain comparison

        Returns:
            True if URL appears to be an article link
        """
        # Parse URLs
        try:
            parsed_url = urlparse(url)
            parsed_base = urlparse(base_url)

            # Must be from same domain (or subdomain)
            if parsed_url.netloc != parsed_base.netloc:
                return False

            # Skip non-http URLs
            if parsed_url.scheme not in ("http", "https"):
                return False

            # Skip common non-article paths
            url_lower = url.lower()
            for pattern in self.SKIP_PATTERNS:
                if re.search(pattern, url_lower):
                    return False

            # Check if it matches article patterns
            for pattern in self.ARTICLE_PATTERNS:
                if re.search(pattern, url_lower):
                    return True

            # Additional heuristic: URLs with dates or numbers
            # Look for patterns like /2024/01/15 or /posts/12345
            if re.search(r"/\d{4}/\d{2}/\d{2}/?", url_lower):
                return True
            if re.search(r"/posts?\d+", url_lower):
                return True

        except Exception:
            return False

        return False

    def _normalize_url(self, url: str) -> str:
        """
        Normalize URL by removing common query parameters and fragments.

        Args:
            url: URL to normalize

        Returns:
            Normalized URL
        """
        parsed = urlparse(url)

        # Remove fragment
        cleaned = parsed._replace(fragment="")

        # Remove tracking parameters
        query_params = parse_qs(parsed.query)
        filtered_params = {
            k: v for k, v in query_params.items() if k not in self.TRACKING_PARAMS
        }

        # Rebuild URL
        cleaned = cleaned._replace(
            query=urlencode(filtered_params, doseq=True) if filtered_params else ""
        )

        return urlunparse(cleaned)

    async def process_article_links(
        self,
        links: list[str],
        source: Source,
    ) -> list[ArticleData]:
        """
        Process multiple article links with concurrency control.

        Args:
            links: List of article URLs
            source: Source instance

        Returns:
            List of ArticleData objects
        """
        articles = []
        semaphore = asyncio.Semaphore(self.MAX_CONCURRENT_REQUESTS)

        async def process_with_limit(link: str) -> ArticleData | None:
            """Process single link with semaphore."""
            async with semaphore:
                # Add delay between requests
                await asyncio.sleep(self.REQUEST_DELAY)
                return await self.process_article_link(link, source)

        # Process all links concurrently
        tasks = [process_with_limit(link) for link in links]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        # Collect successful results
        for result in results:
            if isinstance(result, Exception):
                self._logger.debug(f"Error processing article: {result}")
                continue
            if result:
                articles.append(result)

        return articles

    async def process_article_link(
        self,
        url: str,
        source: Source,
        use_playwright: bool = False,
    ) -> ArticleData | None:
        """
        Process a single article link.

        Args:
            url: Article URL
            source: Source instance
            use_playwright: Whether to use Playwright for fetching

        Returns:
            ArticleData object or None
        """
        try:
            # Fetch article content
            if use_playwright and self._browser_context:
                html = await self.fetch_page(url)
            else:
                html = await self.fetch_page_http(url)

            if not html:
                self._logger.debug(f"No HTML fetched for {url}")
                return None

            # Parse article content
            article = await self.article_parser.parse(url, html)

            if not article or not article.title:
                return None

            # Add source context
            article.source_id = source.id
            article.domain_id = source.domain_id
            article.metadata["source_type"] = "web"

            return article

        except httpx.HTTPError as e:
            self._logger.debug(f"HTTP error fetching {url}: {e}")
            return None
        except Exception as e:
            self._logger.debug(f"Error processing article {url}: {e}")
            return None

    async def process_source(
        self,
        source: Source,
        max_articles: int | None = None,
    ) -> list[ArticleData]:
        """
        Process a source and extract articles.

        Args:
            source: Source to process
            max_articles: Maximum number of articles to extract

        Returns:
            List of ArticleData objects
        """
        limit = max_articles or self.MAX_ARTICLES

        try:
            # Extract article links
            article_links = await self.extract_article_links(
                source.url,
                use_playwright=source.metadata.get("use_playwright", False),
            )

            if not article_links:
                self._logger.warning(f"No article links found for source {source.id}")
                return []

            # Limit articles
            article_links = article_links[:limit]

            # Process articles
            articles = await self.process_article_links(article_links, source)

            self._logger.info(
                f"Processed {len(articles)} articles from source {source.id} "
                f"(out of {len(article_links)} links)"
            )

            return articles

        except Exception as e:
            self._logger.error(f"Error processing source {source.id}: {e}")
            return []
