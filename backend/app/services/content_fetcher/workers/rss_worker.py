"""
RSS worker for fetching content from RSS/Atom feeds.

Implements feed parsing, article extraction, and update handling with
comprehensive error handling and retry logic.
"""

import asyncio
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, cast
from urllib.parse import urljoin

import feedparser
import httpx

from app.core.http_headers import browser_headers
from app.core.ssrf import ssrf_guarded_client, validate_outbound_url
from app.models.source import Source
from app.utils.logger import get_logger

from ..models import ArticleData

logger = get_logger(__name__)


@dataclass
class FeedError:
    """Error information from feed processing."""
    message: str
    error_type: str = "general"
    retryable: bool = True
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass
class FeedUpdate:
    """Feed update information."""
    feed_url: str
    entry_count: int
    new_entries: int
    last_build_date: datetime | None = None
    update_timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))


class RSSWorker:
    """
    Worker for fetching and processing RSS/Atom feeds.

    Features:
    - RSS and Atom feed parsing via feedparser
    - HTTP client with timeout and retry
    - Article extraction with metadata
    - Feed update detection
    - Comprehensive error handling
    """

    # Configuration constants
    DEFAULT_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    DEFAULT_TIMEOUT: float = 30.0
    MAX_ENTRIES: int = 100
    MAX_CONTENT_LENGTH: int = 10 * 1024 * 1024  # 10MB
    MAX_RETRIES: int = 3
    RETRY_DELAY: float = 1.0
    # A14: _last_fetch_times 只增不减会随源数量无界增长（每源 2 键：
    # etag/modified），给个容量上限，超限删最旧（dict 保持插入序）
    MAX_TRACKED_FEED_KEYS: int = 2000

    # Feedparser customization
    feedparser.USER_AGENT = DEFAULT_USER_AGENT

    def __init__(
        self,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = MAX_RETRIES,
        user_agent: str = DEFAULT_USER_AGENT,
    ) -> None:
        """
        Initialize the RSS worker.

        Args:
            timeout: HTTP request timeout in seconds
            max_retries: Maximum number of retry attempts
            user_agent: User agent string for HTTP requests
        """
        self.timeout = timeout
        self.max_retries = max_retries
        self.user_agent = user_agent
        self._logger = logger

        # HTTP client for fetching feeds
        self._client: httpx.AsyncClient | None = None

        # Track feed update timestamps for delta detection
        # 实际存的是 ETag / Last-Modified 响应头字符串（见 _remember_fetch_info）
        self._last_fetch_times: dict[str, str] = {}

    async def _get_client(self) -> httpx.AsyncClient:
        """
        Get or create HTTP client.

        Returns:
            Configured HTTP client
        """
        if self._client is None:
            # SSRF 守卫: 入口已有预检, 这里补重定向跳发的逐跳校验
            self._client = ssrf_guarded_client(
                timeout=self.timeout,
                headers=browser_headers({"User-Agent": self.user_agent}),
                follow_redirects=True,
            )
        return self._client

    async def close(self) -> None:
        """Close HTTP client and cleanup resources."""
        if self._client:
            await self._client.aclose()
            self._client = None
        self._last_fetch_times.clear()

    async def fetch(self, source: Source) -> list[ArticleData] | None:
        """
        Compatibility entry point matching WebWorker.fetch / APIWorker.fetch.

        Delegates to process_feed and unwraps the (articles, update, error)
        tuple into a flat list[ArticleData] expected by ContentFetcher.

        Args:
            source: Source with RSS URL configured

        Returns:
            Extracted articles; fetch/processing 失败时返回 None（区别于
            "成功但 0 篇"的空列表，调用方据此记 FAILED 而非 PARTIAL，
            错误详情已按 WARNING 记入日志）。
        """
        # SSRF guard: reject feeds that resolve to non-public addresses.
        if source.rss_url:
            await validate_outbound_url(source.rss_url)

        articles: list[ArticleData] | None
        articles, update, error = await self.process_feed(source)

        if error is not None:
            # A5: 抓取失败返回 None（而非 []），别把失败污染成"正常空抓"。
            self._logger.warning(
                f"RSS fetch error for source {source.id} ({source.rss_url}): "
                f"[{error.error_type}] {error.message}"
            )
            return None

        if update is not None:
            self._logger.debug(
                f"RSS feed {source.rss_url}: {update.new_entries}/{update.entry_count} entries"
            )

        # 短文回源补抓: 很多站点的 feed 只给一两句 description（如 evtol.travel），
        # 直接入库会导致详情页"只有摘要没有正文"。这里对正文过短的条目回源
        # 抓原文页面并用 trafilatura 提取全文（与 web_worker 同一提取器）。
        articles = await self._backfill_short_content(articles)

        return articles

    async def _backfill_short_content(
        self, articles: list[ArticleData] | None
    ) -> list[ArticleData] | None:
        """对 feed 里正文过短的条目回源抓原文全文。

        两级流程:
        1. 回源 feed 条目链接页, rich_html 模式提取 (保留图片/格式)。
        2. 聚合导读源 (如 AIHOT/36kr 快讯) 页面可能仍是"导读 + 外链原文",
           从补抓到的 content 中解析"阅读原文"外链, 若外链域名不同于当前源
           则继续回源外链页取真正的原文 (取最长者)。

        单条失败静默跳过（保留 feed 摘要, 不能因为补抓失败丢掉整篇文章）。
        """
        if not articles:
            return articles

        short = [
            a for a in articles
            if a.url and (not a.content or len(a.content) < 500)
        ]
        if not short:
            return articles

        from app.services.content_fetcher.parsers.article_parser import ArticleParser

        parser = ArticleParser()
        client = await self._get_client()
        filled = 0
        for a in short:
            try:
                best_content = a.content or ""

                # 第一级: 回源 feed 条目页 (rich_html 保留图片与格式)
                resp = await client.get(
                    a.url,
                    headers={"User-Agent": "Mozilla/5.0 (compatible; InfoAggregator/1.0)"},
                )
                if resp.status_code == 200 and len(resp.text) >= 1000:
                    parsed = await parser.parse(a.url, resp.text, rich_html=True)
                    if parsed and parsed.content and len(parsed.content) > len(best_content):
                        best_content = parsed.content
                        if parsed.published_at and not a.published_at:
                            a.published_at = parsed.published_at

                # 第二级: 聚合源跳转 —— content 里含外链原文 (常见锚文本:
                # 阅读原文/原文链接/Read more/via), 且外链域名 ≠ 当前源域名时继续抓
                outbound = self._find_outbound_original_link(best_content, a.url)
                if outbound and len(best_content) < 2000:
                    try:
                        resp2 = await client.get(
                            outbound,
                            headers={"User-Agent": "Mozilla/5.0 (compatible; InfoAggregator/1.0)"},
                        )
                        if resp2.status_code == 200 and len(resp2.text) >= 1000:
                            parsed2 = await parser.parse(outbound, resp2.text, rich_html=True)
                            if (
                                parsed2
                                and parsed2.content
                                and len(parsed2.content) > len(best_content)
                            ):
                                best_content = parsed2.content
                                a.url = outbound
                                if parsed2.title:
                                    a.title = parsed2.title
                                if parsed2.published_at and not a.published_at:
                                    a.published_at = parsed2.published_at
                    except Exception as exc:  # noqa: BLE001
                        self._logger.debug(f"outbound backfill failed {outbound}: {exc}")

                if len(best_content) > len(a.content or ""):
                    a.content = best_content
                    filled += 1
            except Exception as exc:  # noqa: BLE001 - 补抓失败保留摘要即可
                self._logger.debug(f"content backfill failed for {a.url}: {exc}")

        if filled:
            self._logger.info(f"RSS content backfill: {filled}/{len(short)} 短文已回源补全")
        return articles

    def _find_outbound_original_link(self, content_html: str, source_url: str) -> str | None:
        """从 (聚合源) 正文里解析"真正的原文"外链。

        判据: <a href> 为 http(s) 完整链接、域名与当前文章域名不同、
        锚文本含"阅读原文/原文链接/Read more/via/出处"等信号。
        返回第一个命中的链接 (相对地址跳过)。
        """
        from urllib.parse import urlparse

        if not content_html or "<a" not in content_html:
            return None
        anchors = re.findall(
            r'<a[^>]+href=["\'](https?://[^"\']+)["\'][^>]*>([\s\S]{0,120}?)</a>',
            content_html, re.I,
        )
        try:
            own_host = urlparse(source_url).hostname or ""
        except Exception:
            own_host = ""
        signal_words = ("阅读原文", "原文链接", "原文", "read more", "via", "出处", "来源")
        for href, anchor in anchors:
            anchor_l = anchor.lower()
            try:
                host = cast(str, urlparse(href).hostname or "")
            except Exception:
                continue
            if host and own_host and host != own_host:
                if any(w in anchor_l for w in signal_words) or "阅读原文" in anchor:
                    return cast(str, href)
        # 无锚文本信号时: 取第一个不同域名的链接 (聚合页正文通常只有一个出站链接)
        for href, anchor in anchors:
            try:
                host = cast(str, urlparse(href).hostname or "")
            except Exception:
                continue
            if host and own_host and host != own_host:
                return cast(str, href)
        return None

    async def fetch_feed(
        self,
        rss_url: str,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> tuple[dict[str, Any] | None, FeedError | None]:
        """
        Fetch and parse an RSS/Atom feed.

        Implements retry logic for transient failures and supports
        conditional requests with ETag/Last-Modified headers.

        Args:
            rss_url: URL of the RSS feed
            etag: Optional ETag for conditional request
            last_modified: Optional Last-Modified date for conditional request

        Returns:
            Tuple of (parsed feed dict or None, error or None)
        """
        # SSRF guard at the lowest-level feed entry point as well.
        await validate_outbound_url(rss_url)

        client = await self._get_client()
        headers = {}

        # Add conditional headers for update detection
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified

        for attempt in range(self.max_retries):
            try:
                response = await client.get(
                    rss_url,
                    headers=headers if headers else None,
                )

                # Not modified - feed unchanged
                if response.status_code == 304:
                    self._logger.debug(f"Feed not modified: {rss_url}")
                    return None, None

                response.raise_for_status()

                # Parse with feedparser
                feed = feedparser.parse(response.content)

                # Check for parsing errors
                if feed.get("bozo"):
                    bozo_exception = feed.get("bozo_exception")
                    if bozo_exception:
                        self._logger.warning(
                            f"Feed parsing warning for {rss_url}: {bozo_exception}"
                        )
                        # Non-fatal, continue with partial results

                return {
                    "feed": feed.feed,
                    "entries": feed.entries[: self.MAX_ENTRIES],
                    "url": rss_url,
                    "etag": response.headers.get("ETag"),
                    "last_modified": response.headers.get("Last-Modified"),
                    "status": response.status_code,
                }, None

            except httpx.TimeoutException:
                if attempt < self.max_retries - 1:
                    self._logger.warning(
                        f"Timeout fetching {rss_url}, retry {attempt + 1}/{self.max_retries}"
                    )
                    await asyncio.sleep(self.RETRY_DELAY * (2**attempt))
                else:
                    error = FeedError(
                        message=f"Request timeout after {self.timeout}s",
                        error_type="timeout",
                        retryable=True,
                    )
                    return None, error

            except httpx.HTTPStatusError as e:
                # Don't retry client errors (4xx)
                if e.response.status_code < 500:
                    error = FeedError(
                        message=f"HTTP {e.response.status_code}: {str(e)}",
                        error_type="http_error",
                        retryable=False,
                    )
                    return None, error

                # Retry server errors (5xx)
                if attempt < self.max_retries - 1:
                    self._logger.warning(
                        f"HTTP {e.response.status_code} for {rss_url}, "
                        f"retry {attempt + 1}/{self.max_retries}"
                    )
                    await asyncio.sleep(self.RETRY_DELAY * (2**attempt))
                else:
                    error = FeedError(
                        message=f"HTTP {e.response.status_code}: {str(e)}",
                        error_type="http_error",
                        retryable=True,
                    )
                    return None, error

            except httpx.HTTPError as e:
                if attempt < self.max_retries - 1:
                    self._logger.warning(
                        f"HTTP error fetching {rss_url}: {e}, "
                        f"retry {attempt + 1}/{self.max_retries}"
                    )
                    await asyncio.sleep(self.RETRY_DELAY * (2**attempt))
                else:
                    error = FeedError(
                        message=f"HTTP error: {str(e)}",
                        error_type="http_error",
                        retryable=True,
                    )
                    return None, error

            except Exception as e:
                error = FeedError(
                    message=f"Unexpected error: {str(e)}",
                    error_type="unknown",
                    retryable=False,
                )
                return None, error

        return None, FeedError(
            message=f"Failed after {self.max_retries} retries",
            error_type="max_retries_exceeded",
            retryable=False,
        )

    def parse_feed(self, feed_data: dict[str, Any]) -> dict[str, Any]:
        """
        Parse and validate feed structure.

        Extracts feed-level metadata and validates the feed structure.

        Args:
            feed_data: Raw feed data from feedparser

        Returns:
            Parsed feed info with metadata

        Raises:
            ValueError: If feed data is invalid
        """
        if not feed_data or not feed_data.get("feed"):
            raise ValueError("Invalid feed data: missing feed info")

        feed_info = feed_data["feed"]
        entries = feed_data.get("entries", [])

        # Extract feed metadata
        parsed = {
            "title": self._extract_feed_title(feed_info),
            "description": feed_info.get("description"),
            "link": self._extract_feed_link(feed_info),
            "language": feed_info.get("language"),
            "updated": self._parse_feed_date(feed_info),
            "author": self._extract_feed_author(feed_info),
            "entries": entries,
            "entry_count": len(entries),
            "tags": self._extract_feed_tags(feed_info),
            "etag": feed_data.get("etag"),
            "last_modified": feed_data.get("last_modified"),
        }

        return parsed

    def extract_articles(
        self,
        parsed_feed: dict[str, Any],
        source: Source,
        since: datetime | None = None,
    ) -> list[ArticleData]:
        """
        Extract article data from parsed feed entries.

        Args:
            parsed_feed: Parsed feed dictionary from parse_feed()
            source: Source instance for context
            since: Optional cutoff date to filter old articles

        Returns:
            List of ArticleData objects
        """
        articles = []
        entries = parsed_feed.get("entries", [])
        feed_link = parsed_feed.get("link") or source.url

        for entry in entries:
            try:
                # Skip entries older than cutoff
                entry_date = self._parse_entry_date(entry)
                if since and entry_date and entry_date < since:
                    continue

                article_data = self._extract_entry(entry, source, feed_link)
                if article_data and article_data.url:
                    articles.append(article_data)

            except Exception as e:
                self._logger.debug(f"Error extracting entry: {e}")
                continue

        return articles

    def _extract_entry(
        self,
        entry: feedparser.FeedParserDict,
        source: Source,
        base_url: str,
    ) -> ArticleData | None:
        """
        Extract data from a single feed entry.

        Args:
            entry: Feed entry from feedparser
            source: Source instance
            base_url: Base URL for resolving relative links

        Returns:
            ArticleData object or None if extraction fails
        """
        # Get and validate link
        link = entry.get("link")
        if not link:
            return None

        # Resolve relative URLs
        if not link.startswith(("http://", "https://")):
            link = urljoin(base_url, link)

        # Get title
        title = entry.get("title", "")
        if not title:
            # Fallback to summary truncated
            summary = entry.get("summary", "")
            title = summary[:100].strip() if summary else "Untitled"

        # Get published date
        published_at = self._parse_entry_date(entry)

        # Get content
        content = self._extract_entry_content(entry)

        # Get excerpt
        excerpt = entry.get("summary", "")
        if excerpt:
            # Strip HTML from excerpt
            excerpt = self._strip_html(excerpt)[:500]
        elif content:
            excerpt = content[:500]

        # Get author
        author = self._extract_entry_author(entry)

        # Build metadata
        metadata = {
            "entry_id": entry.get("id"),
            "tags": self._extract_tags(entry),
            "source_type": "rss",
            "feed_title": entry.get("feed_title"),
            "enclosures": self._extract_enclosures(entry),
        }

        # Add comments link if available
        if entry.get("comments"):
            metadata["comments_url"] = entry["comments"]

        return ArticleData(
            title=title,
            url=link,
            content=content,
            excerpt=excerpt or None,
            author=author,
            published_at=published_at,
            source_id=source.id,
            domain_id=source.domain_id,
            metadata=metadata,
        )

    async def process_feed(
        self,
        source: Source,
        since: datetime | None = None,
    ) -> tuple[list[ArticleData], FeedUpdate | None, FeedError | None]:
        """
        Main processing method for RSS feed updates.

        Fetches, parses, and extracts articles from an RSS feed.
        Handles errors and tracks update information.

        Args:
            source: Source with RSS URL
            since: Optional cutoff date for delta updates

        Returns:
            Tuple of (articles list, feed update info, error)
        """
        if not source.rss_url:
            error = FeedError(
                message=f"Source {source.id} has no RSS URL",
                error_type="configuration",
                retryable=False,
            )
            return [], None, error

        # Get cached ETag/Last-Modified for conditional request
        etag = self._last_fetch_times.get(f"{source.rss_url}:etag")
        last_modified = self._last_fetch_times.get(f"{source.rss_url}:modified")

        # Fetch feed
        feed_data, fetch_error = await self.fetch_feed(
            source.rss_url,
            etag=etag if isinstance(etag, str) else None,
            last_modified=last_modified if isinstance(last_modified, str) else None,
        )

        if fetch_error:
            return [], None, fetch_error

        # Feed not modified
        if feed_data is None:
            self._logger.info(f"Feed unchanged: {source.rss_url}")
            update = FeedUpdate(
                feed_url=source.rss_url,
                entry_count=0,
                new_entries=0,
            )
            return [], update, None

        try:
            # Parse feed structure
            parsed = self.parse_feed(feed_data)

            # Extract articles
            articles = self.extract_articles(parsed, source, since=since)

            # Cache update info for next request
            # (A14: 经 _remember_fetch_info 写入，容量有界)
            if parsed.get("etag"):
                self._remember_fetch_info(
                    f"{source.rss_url}:etag", parsed["etag"]
                )
            if parsed.get("last_modified"):
                self._remember_fetch_info(
                    f"{source.rss_url}:modified", parsed["last_modified"]
                )

            # Create update info
            update = FeedUpdate(
                feed_url=source.rss_url,
                entry_count=parsed.get("entry_count", 0),
                new_entries=len(articles),
                last_build_date=parsed.get("updated"),
            )

            self._logger.info(
                f"Processed {source.rss_url}: {len(articles)} articles extracted"
            )

            return articles, update, None

        except Exception as e:
            error = FeedError(
                message=f"Processing error: {str(e)}",
                error_type="processing",
                retryable=False,
            )
            return [], None, error

    # Helper methods

    def _remember_fetch_info(self, key: str, value: str) -> None:
        """把 ETag/Last-Modified 写入 _last_fetch_times（容量有界）。

        A14: 这个 dict 之前只增不减，长跑进程随源数量无界增长。
        超限删最旧（dict 保持插入序），保证内存有上界。
        """
        if (
            key not in self._last_fetch_times
            and len(self._last_fetch_times) >= self.MAX_TRACKED_FEED_KEYS
        ):
            oldest = next(iter(self._last_fetch_times))
            self._last_fetch_times.pop(oldest, None)
        self._last_fetch_times[key] = value

    def _extract_feed_title(self, feed_info: dict) -> str:
        """Extract feed title."""
        return feed_info.get("title") or "Untitled Feed"

    def _extract_feed_link(self, feed_info: dict) -> str | None:
        """Extract primary feed link."""
        # Try direct link
        if feed_info.get("link"):
            # feedparser 无 stubs，值为 Any；运行时该字段是 str，cast 收窄
            return cast(str, feed_info["link"])

        # Try HTML link from links array
        for link in feed_info.get("links", []):
            if link.get("type", "").startswith("text/html"):
                # feedparser 无 stubs，值为 Any；运行时该字段是 str，cast 收窄
                return cast("str | None", link.get("href"))

        return None

    def _extract_feed_author(self, feed_info: dict) -> str | None:
        """Extract feed author."""
        if hasattr(feed_info, "author_detail"):
            # feedparser 无 stubs，值为 Any；运行时为 str 或 None，cast 收窄
            return cast("str | None", feed_info.author_detail.get("name"))
        return cast("str | None", feed_info.get("author"))

    def _extract_feed_tags(self, feed_info: dict) -> list[str]:
        """Extract feed categories/tags."""
        tags = []
        for tag in feed_info.get("tags", []):
            if isinstance(tag, dict):
                term = tag.get("term") or tag.get("label")
                if term:
                    tags.append(term)
            elif isinstance(tag, str):
                tags.append(tag)
        return tags

    def _parse_feed_date(self, feed_info: dict) -> datetime | None:
        """Parse feed updated date."""
        if feed_info.get("updated_parsed"):
            try:
                # struct_time 前 6 个字段是 (year, month, day, hour, minute, second)，
                # 定长 tuple cast 让 mypy 确认 tzinfo 不会被位置参数占用
                return datetime(
                    *cast("tuple[int, int, int, int, int, int]", feed_info["updated_parsed"][:6]),
                    tzinfo=UTC,
                )
            except (TypeError, ValueError):
                pass
        return None

    def _parse_entry_date(self, entry: feedparser.FeedParserDict) -> datetime | None:
        """Parse published date from entry."""
        # Try published_parsed first
        if entry.get("published_parsed"):
            try:
                # struct_time 前 6 个字段是 (year, month, day, hour, minute, second)，
                # 定长 tuple cast 让 mypy 确认 tzinfo 不会被位置参数占用
                return datetime(
                    *cast("tuple[int, int, int, int, int, int]", entry.published_parsed[:6]),
                    tzinfo=UTC,
                )
            except (TypeError, ValueError):
                pass

        # Try updated_parsed
        if entry.get("updated_parsed"):
            try:
                return datetime(
                    *cast("tuple[int, int, int, int, int, int]", entry.updated_parsed[:6]),
                    tzinfo=UTC,
                )
            except (TypeError, ValueError):
                pass

        return None

    def _extract_entry_content(self, entry: feedparser.FeedParserDict) -> str | None:
        """Extract full content from entry."""
        # Try content field (various types)
        if hasattr(entry, "content") and entry.content:
            for content in entry.content:
                value = content.get("value", "")
                if value:
                    # feedparser 无 stubs，值为 Any；运行时是 str，cast 收窄
                    # Prefer HTML content
                    if content.get("type") == "text/html":
                        return cast(str, value)[: self.MAX_CONTENT_LENGTH]
                    # Fallback to text content
                    if content.get("type") == "text/plain":
                        return cast(str, value)[: self.MAX_CONTENT_LENGTH]
                    # Unspecified type - use it
                    return cast(str, value)[: self.MAX_CONTENT_LENGTH]

        # Fallback to summary
        summary = entry.get("summary")
        if summary:
            return cast(str, summary)[: self.MAX_CONTENT_LENGTH]

        # Fallback to description
        description = entry.get("description")
        if description:
            return cast(str, description)[: self.MAX_CONTENT_LENGTH]

        return None

    def _extract_entry_author(self, entry: feedparser.FeedParserDict) -> str | None:
        """Extract author from entry."""
        # Try author_detail
        if hasattr(entry, "author_detail"):
            # feedparser 无 stubs，值为 Any；运行时为 str 或 None，cast 收窄
            return cast("str | None", entry.author_detail.get("name"))

        # Try author field
        if entry.get("author"):
            return cast(str, entry.get("author"))

        # Try to extract from dc:creator
        if hasattr(entry, "get"):
            dc_creator = entry.get("dc_creator")
            if dc_creator:
                return cast(str, dc_creator)

        return None

    def _extract_tags(self, entry: feedparser.FeedParserDict) -> list[str]:
        """Extract tags/categories from entry."""
        tags = []

        for tag in entry.get("tags", []):
            if isinstance(tag, dict):
                term = tag.get("term") or tag.get("label")
                if term:
                    tags.append(term)
            elif isinstance(tag, str):
                tags.append(tag)

        return tags

    def _extract_enclosures(self, entry: feedparser.FeedParserDict) -> list[dict[str, str]]:
        """Extract media enclosures from entry."""
        enclosures = []

        for enclosure in entry.get("enclosures", []):
            if isinstance(enclosure, dict):
                enclosures.append(
                    {
                        "url": enclosure.get("href", ""),
                        "type": enclosure.get("type", ""),
                        "length": enclosure.get("length", ""),
                    }
                )

        return enclosures

    def _strip_html(self, html: str) -> str:
        """Strip HTML tags from string."""
        import re

        # Remove HTML tags
        clean = re.sub(r"<[^>]+>", "", html)
        # Remove HTML entities
        clean = re.sub(r"&[a-z]+;", " ", clean)
        # Normalize whitespace
        clean = re.sub(r"\s+", " ", clean)
        return clean.strip()
