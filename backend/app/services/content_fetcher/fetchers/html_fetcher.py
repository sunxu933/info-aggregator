"""
HTML fetcher for web page sources.

Fetches articles by parsing HTML pages and extracting content.
"""
import re
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast

import httpx
from bs4 import BeautifulSoup

if TYPE_CHECKING:
    from bs4 import Tag

from app.core.http_headers import browser_headers
from app.core.ssrf import ssrf_guarded_client, validate_outbound_url
from app.models.source import Source
from app.services.content_fetcher.date_hints import (
    find_date_near,
    parse_date_from_text,
)
from app.services.content_fetcher.fetchers.base import BaseFetcher, FetchError
from app.utils.logger import get_logger

logger = get_logger(__name__)


# 文章型 URL 的判定特征（与 ``_find_links_by_pattern`` 的 patterns 保持一致）。
#
# 两个用途：
# 1. fallback 的匹配规则；
# 2. 判断"主选择器命中的到底是文章还是导航" —— 政府站常见结构是主选择器
#    先命中一堆栏目导航（深圳住建局实测 15 条全是 /xxgk/xxx/ 栏目），
#    此时必须继续走 fallback 才能拿到真正的正文链接。
ARTICLE_URL_PATTERNS = [
    r"/article/", r"/news/", r"/post/", r"/blog/",
    r"/story/", r"/detail/", r"/t/", r"/p/",
    r"-article-", r"/\d{4}/\d{2}/",
    # -- 中文政府站 / 中文媒体 --------------------------------------------
    # 这些站点的正文 URL 用"日期段"或"长编号"标识条目，不用 /news/ 这类
    # 英文路径，主选择器与旧 fallback 双双落空（实测 27 个候选政府/媒体站
    # 里 9 个因此 links=0）。四种实测形态：
    #   住建部     /gongkai/zc/wjk/art/2026/art_<32位hex>.html   -> /art/
    #   中国政府网 /zhengce/jiedu/tujie/202610/content_7084502.htm -> content_<数字>
    #   自然资源部 /dt/ywbb/202610/t20261030_2941506.html        -> /202610/
    #   上海房管局 /zcjd/20260929/<hash>.html                   -> /20260929/
    #   央行      /113469/2026101918374958873/index.html         -> /2026101918...
    #   深圳住建局 /xxgk/tzgg/content/post_13045291.html         -> post_<数字>
    r"/art(?:/|_)",
    r"content_\d+",
    r"post_\d+",
    r"/20\d{4,}/",
    r"/20\d{2}-\d{2}-\d{2}/",
    r"t20\d{6}",
    # 省级政府站通用 CMS 形态: /<栏目路径>/<9位文章ID>/index.shtml
    #   北京住建委 /bjjs/xxgk/zcwj2024/gfxwj40/xxyx/744055110/index.shtml
    # 该形态没有日期段也没有 art_/post_ 前缀，只能靠"末段数字 + index.html"
    # 识别；栏目页是 /xxx/index.shtml（无数字目录），不会被误伤。
    r"/\d{6,}/index\.s?html?$",
]

# 判断"这条 URL 像不像文章"用的**宽松**规则。
#
# 与 ARTICLE_URL_PATTERNS 的区别：这里不要求词前面紧跟斜杠。
# ARTICLE_URL_PATTERNS 是 fallback 的匹配规则 —— 它要遍历页面上**所有**
# <a>，必须严，否则导航链接会大量混入。
# 而主选择器（article / h2 / h3 / .post-title…）命中的是标题容器里的
# 链接，本身就高度可信，只需判别"这是不是栏目导航"。
#
# 政府站的栏目导航形如 /gkmlpt/guide、/xxgk/ghjh/、/gkmlpt/index ——
# 路径里不含任何文章词；英文站的 /article1、/internal-article、
# /same-article 都含 "article"。所以宽松规则直接匹配文章词本身，
# 不要求边界（严格化反而会漏掉 /article1 这种写法）。
ARTICLE_URL_LOOSE_PATTERNS = ARTICLE_URL_PATTERNS + [
    r"article",
    r"news",
    r"post",
    r"detail",
    r"story",
    r"blog",
]

# 列表页/正文页里出现的日期文本：2026-10-28 / 2026.09.29 / 2026/10/28 /
# 2026年10月29日 —— 实现见 app/services/content_fetcher/date_hints.py
# （HTMLFetcher 与 WebWorker 共用，避免两处正则漂移）。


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
            # SSRF 守卫: 补上重定向跳发的逐跳校验 (此前仅入口 URL 预检)
            async with ssrf_guarded_client(
                timeout=self._timeout,
                headers=browser_headers({"User-Agent": self.USER_AGENT}),
                follow_redirects=True,
            ) as client:
                response = await client.get(source.url)
                response.raise_for_status()

                soup = BeautifulSoup(response.content, "html.parser")

                # Find article links (with publication-date hints from the
                # listing page — Chinese government sites publish the date on
                # the list page, not on the article page).
                article_links = self._find_article_links_with_dates(soup, source.url)

                if not article_links:
                    self._logger.warning(f"No article links found on {source.url}")
                    return []

                # Fetch each article (limit to avoid overwhelming)
                entries = []
                for link, date_hint in article_links[:50]:  # Limit to 50 articles
                    try:
                        article_data = await self._fetch_article(
                            client, link, published_hint=date_hint
                        )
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
        return [url for url, _ in self._find_article_links_with_dates(soup, base_url)]

    def _find_article_links_with_dates(
        self, soup: BeautifulSoup, base_url: str
    ) -> list[tuple[str, datetime | None]]:
        """找出文章链接，并顺带从列表页就近取发布日期。

        为什么日期要在列表页取：中文政府站把发布日期放在**列表页**上，
        不在正文页里 ——
            广州   span.time      -> 2026-10-28
            住建部 span.date-info -> 2026-10-30
            上海   表格 td        -> 2026.09.29
        正文页往往没有标准的 published meta / .published 结构，于是
        ``_extract_published_date`` 全部返回 None。实测：151 篇政策文章
        的 published_at 100% 为空 —— 时效性评分与"今日新政"都拿不到时间。

        这里的日期只是**兜底**：正文页能提取到日期时仍优先用正文页的。

        Returns:
            List of (article URL, date hint or None)
        """
        from urllib.parse import urljoin, urlparse

        links: list[tuple[str, datetime | None]] = []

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
                # [href] 选择器保证属性存在且为单个 str；bs4 stubs 宽类型 cast 收窄
                href = cast("str | None", anchor.get("href"))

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
                    links.append((full_url, self._find_date_near(anchor)))

        # Fallback: if CSS selectors found nothing (or only navigation links),
        # use URL pattern matching on ALL <a> tags
        # (same approach as WebWorker._is_article_link)
        #
        # "只有导航链接"也要走 fallback：中文政府站常见结构是主选择器先命中
        # 一堆栏目导航（深圳住建局 /xxgk/tzgg/ 实测命中 15 条全是栏目页），
        # 文章链接藏在表格/无 class 的 li 里。此时若不跑 fallback，
        # 抓到的全是栏目页，源看起来"能抓"但产出为零。
        #
        # 触发 fallback 时**丢弃主选择器结果**，只用 fallback 的命中：
        # 主选择器命中的那批导航（"联系我们"/"主题党日活动"这类）不是文章，
        # 混进结果里会被当成文章抓一遍，正文页抓不到内容、只剩标题
        # （实测广州站 151 篇里有"联系我们"这种噪声）。
        if not links or not any(self._looks_like_article_url(u) for u, _ in links):
            links = [
                (url, self._find_date_near(self._anchor_for_url(soup, url)))
                for url in self._find_links_by_pattern(soup, base_url)
            ]

        return links

    def _anchor_for_url(self, soup: BeautifulSoup, url: str) -> "Tag | None":
        """在页面里找回指向该 URL 的 <a> 节点（用于就近取日期）。"""
        for anchor in soup.find_all("a", href=True):
            # find_all(href=True) 保证属性存在且为单个 str；bs4 stubs 宽类型 cast 收窄
            href = cast(str, anchor["href"])
            if href == url or url.endswith(href):
                return anchor
        return None

    def _find_date_near(self, anchor: "Tag | None") -> datetime | None:
        """在链接附近找发布日期（向上最多 3 层，每层文本不超过 300 字符）。

        实现见 ``app/services/content_fetcher/date_hints.py``（与 WebWorker 共用）。
        """
        return find_date_near(anchor)

    def _parse_date_from_text(self, text: str) -> datetime | None:
        """从一段文本里提取日期。

        支持 2026-10-28 / 2026.09.29 / 2026/10/28 / 2026年10月29日。
        """
        return parse_date_from_text(text)

    def _looks_like_article_url(self, url: str) -> bool:
        """URL 是否具备"正文页"特征（用于区分文章与栏目导航）。

        用宽松规则：主选择器命中的链接来自标题容器，只需判别"是不是栏目
        导航"，不要求 URL 严格匹配文章路径（/article1 这类写法很常见）。
        """
        lowered = url.lower()
        return any(re.search(p, lowered) for p in ARTICLE_URL_LOOSE_PATTERNS)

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

        article_patterns = ARTICLE_URL_PATTERNS

        seen = set()
        found = []
        parsed_base = urlparse(base_url)

        for a_tag in soup.find_all("a", href=True):
            # find_all(href=True) 保证属性存在且为单个 str；bs4 stubs 宽类型 cast 收窄
            href = cast(str, a_tag["href"])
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
        self,
        client: httpx.AsyncClient,
        url: str,
        published_hint: datetime | None = None,
    ) -> dict[str, Any] | None:
        """
        Fetch a single article.

        Args:
            client: HTTP client
            url: Article URL
            published_hint: Publication date picked up from the listing page.
                Used only when the article page itself carries no usable
                date (the normal case on Chinese government sites).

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
            published = self._extract_published_date(soup) or published_hint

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
                    # meta 的 content 恒为单个 str；bs4 stubs 宽类型 cast 收窄
                    author = cast(str, element.get("content", ""))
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
                # meta 的 content 恒为单个 str；bs4 stubs 宽类型 cast 收窄
                date_str = cast("str | None", element.get("content"))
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
                # datetime 属性恒为单个 str；bs4 stubs 宽类型 cast 收窄
                date_str = cast("str | None", element.get("datetime")) or element.get_text(strip=True)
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
            # dateutil 无 stubs（模块为 Any），运行时返回 datetime，cast 收窄
            return cast("datetime", date_parser.parse(date_str))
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
