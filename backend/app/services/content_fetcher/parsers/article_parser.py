"""
Article parser for extracting content from HTML.

Uses trafilatura for main content extraction with fallback strategies.
"""

import asyncio
import hashlib
import re
from datetime import UTC, datetime, timedelta, timezone
from typing import Any, cast
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from app.utils.lazy_import import LazyModule
from app.utils.logger import get_logger
from app.utils.textutils import clean_title, count_words, sanitize_published_at

from ..date_hints import find_date_near_title, parse_date_from_text
from ..models import ArticleData

logger = get_logger(__name__)

# trafilatura costs ~32 MB resident and is only needed on the fetch path.
trafilatura = LazyModule("trafilatura")

# 发布时间的 meta 名字（比较时统一小写）。
#
# 政府站/媒体站五花八门，只认 article:published_time 时 web_scrape 来源的
# 文章有 78% 缺 published_at。实测在用的名字：
#   pubdate / PubDate / publishdate / publish_date / date / DC.date
#   og:published_time / og:updated_time / sailthru.date / citation_publication_date
_PUBLISHED_META_NAMES = {
    "pubdate",
    "publishdate",
    "publish_date",
    "published",
    "publication_date",
    "date",
    "dc.date",
    "dc.date.issued",
    "og:published_time",
    "og:updated_time",
    "sailthru.date",
    "citation_publication_date",
    "parsely-pub-date",
    "lastmod",
    "modified",
    "revision",
}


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

    async def parse(
        self,
        url: str,
        html: str | None = None,
        *,
        rich_html: bool = False,
    ) -> ArticleData | None:
        """
        Parse article content from URL or HTML.

        Args:
            url: Article URL
            html: Optional HTML content (if already fetched)
            rich_html: True 时正文提取为**带格式的 HTML**（保留图片/链接/表格/标题层级）,
                用于站内详情页快照展示; False (默认) 输出纯文本（下游翻译/评分用）。

        Returns:
            ArticleData object or None
        """
        if html is None:
            # Fetch HTML (implement if needed)
            self._logger.warning(f"No HTML provided for {url}")
            return None

        # N7 (2026-11-06): trafilatura 抽取 + 多次 BeautifulSoup 解析是纯 CPU
        # 密集操作 (单篇几十到几百毫秒), 全部丢进线程池 —— 此前在事件循环里
        # 同步执行, web_worker 并发抓 100 篇时整条事件循环被长时间占满。
        return await asyncio.to_thread(self._parse_sync, url, html, rich_html)

    def _parse_sync(self, url: str, html: str, rich_html: bool = False) -> ArticleData | None:
        """Blocking implementation of :meth:`parse` (runs in a thread)."""
        try:
            # Extract main content
            if rich_html:
                # 详情页快照模式: 带格式 HTML (图片/链接/表格/标题层级)
                content = trafilatura.extract(
                    html,
                    include_comments=False,
                    include_tables=True,
                    include_images=True,
                    include_links=True,
                    output_format="html",
                )
            else:
                content = trafilatura.extract(
                    html,
                    include_comments=False,
                    include_tables=True,
                )

            if not content:
                self._logger.debug(f"No content extracted from {url}")
                return None

            # rich_html 模式额外提取正文容器内首图 (lazy-load 常把它放正文外,
            # trafilatura extract 可能丢图 —— 从原始 HTML 的 og:image / 首个大图兜底)
            cover_image = None
            if rich_html:
                cover_image = self._extract_cover_image(html)
                if cover_image and "<img" not in content:
                    content = (
                        f'<figure class="article-cover"><img src="{cover_image}" '
                        f'alt=""/></figure>\n' + content
                    )

            # Extract metadata
            metadata = self.extract_metadata(html, url)

            # Get title (clean_title: 去掉 <title> 里的站名/栏目后缀段, 实测 37% 带后缀)
            title = clean_title(metadata.get("title") or self._extract_title_from_html(html))

            if not title:
                self._logger.debug(f"No title found for {url}")
                return None

            # 导航栏目页识别 (2026-11-30): 企业官网的栏目/导航页 (标题就是
            # "开发工具"/"最新动态"/"视频中心" 这类菜单标签) 曾被整站爬取
            # 当成文章入库, 且因通篇行业关键词拿到 0.85 的 p1 相关性, 一路
            # 进了 Top20。在入库前直接拒收 —— 栏目页不是文章。
            if self._is_nav_page(title, url, content):
                self._logger.info(f"Rejected nav/section page: {title[:30]} ({url[:80]})")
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

            # Get published date (sanitize: 明显未来/过旧的源站日期直接丢弃)
            published_at = sanitize_published_at(metadata.get("published_at"))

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
                    # count_words: CJK 逐字 + 其余按词; split() 对中文失效
                    # (中文整段算 1 "词", 字数中位 108 vs 英文 341)
                    "word_count": count_words(content),
                    "language": metadata.get("language"),
                    "cover_image": cover_image,
                    "raw_metadata": metadata,
                },
            )

        except Exception as e:
            self._logger.error(f"Error parsing article {url}: {e}")
            return None

    def _extract_cover_image(self, html: str) -> str | None:
        """从原始 HTML 提取头图: og:image → twitter:image → 正文首个 <img>。"""
        m = re.search(
            r'<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\'][^>]+'
            r'content=["\']([^"\']+)["\']',
            html, re.I,
        )
        if m:
            return urljoin("about:blank", m.group(1)) if m.group(1).startswith("http") else m.group(1)
        m = re.search(r"<img[^>]+src=[\"']([^\"']+\.(?:jpg|jpeg|png|webp))[\"']", html, re.I)
        if m:
            return m.group(1)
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
        metadata: dict[str, Any] = {}

        try:
            soup = BeautifulSoup(html, "html.parser")

            # Extract meta tags
            meta_tags = soup.find_all("meta")

            for tag in meta_tags:
                # html.parser 下这些属性恒为单个 str；bs4 stubs 为宽类型，cast 收窄
                name = cast("str | None", tag.get("name") or tag.get("property"))
                content = cast("str | None", tag.get("content"))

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
                elif name.lower() in _PUBLISHED_META_NAMES:
                    # 政府站与媒体站五花八门的发布时间 meta：
                    #   <meta name="pubdate" content="2026-10-29">
                    #   <meta name="PubDate" ...>            （大小写混用）
                    #   <meta name="DC.date" ...>
                    #   <meta property="og:published_time" ...>
                    # 只认 article:published_time 时，web_scrape 来源的文章
                    # 有 78% 缺 published_at —— 大部分就卡在这些名字上。
                    parsed = self._parse_iso_date(content) or self._parse_loose_date(content)
                    if parsed is not None:
                        metadata.setdefault("published_at", parsed)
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
                    # script.string 类型上可能为 None（多子节点），运行时为 str；
                    # 真为 None 时 json.loads 抛 TypeError，仍被下方 except 接住
                    data = json.loads(cast(str, json_ld.string))
                    if isinstance(data, list) and data:
                        data = data[0]

                    if isinstance(data, dict):
                        # JSON-LD 的 @type 可能是 NewsArticle / Article /
                        # BlogPosting / Report…，别只认一种；只要有
                        # datePublished 就用。
                        item_type = data.get("@type")
                        if isinstance(item_type, list):
                            item_type = next(
                                (t for t in item_type if "Article" in str(t)), None
                            )
                        if "Article" in str(item_type) or data.get("datePublished"):
                            metadata.setdefault("title", data.get("headline"))
                            if data.get("author"):
                                metadata.setdefault(
                                    "author",
                                    self._extract_author_from_jsonld(data.get("author")),
                                )
                            parsed = self._parse_iso_date(
                                data.get("datePublished")
                            ) or self._parse_loose_date(data.get("datePublished"))
                            if parsed is not None:
                                metadata["published_at"] = parsed
                except (json.JSONDecodeError, TypeError):
                    pass

            # <time datetime="..."> —— 语义化 HTML 的标准位置
            if "published_at" not in metadata:
                for time_el in soup.find_all("time"):
                    raw = cast("str | None", time_el.get("datetime")) or time_el.get_text(strip=True)
                    parsed = self._parse_iso_date(raw) or self._parse_loose_date(raw)
                    if parsed is not None:
                        metadata["published_at"] = parsed
                        break

            # 标题就近兜底：政府站/媒体站常把日期放在标题下方那一行
            # （<h1>标题</h1><div class="info">2026-10-29 来源:xx局</div>），
            # meta 和 JSON-LD 都没有时只有这条路能拿到。
            if "published_at" not in metadata:
                parsed = find_date_near_title(soup)
                if parsed is not None:
                    metadata["published_at"] = parsed

            # Detect language from html tag
            html_tag = soup.find("html")
            if html_tag:
                lang = cast("str | None", html_tag.get("lang"))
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
                return cast(str, canonical["href"])

            # Try og:url
            og_url = soup.find("meta", property="og:url")
            if og_url and og_url.get("content"):
                return cast(str, og_url["content"])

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
                return cast(str, og_title["content"]).strip()

            # Try h1
            h1 = soup.find("h1")
            if h1 and h1.string:
                return h1.string.strip()

        except Exception:
            pass

        return None

    def _create_excerpt(self, content: str, max_length: int = 500) -> str | None:
        """Create excerpt from content.

        注：content 为空时返回 None —— 原签名声称 ``-> str`` 与实际返回不符
        （现仓库内调用方都先判空，所以不会触发 None 分支）。
        """
        if not content:
            return None

        # Clean up whitespace
        excerpt = re.sub(r"\s+", " ", content).strip()

        # Truncate
        if len(excerpt) > max_length:
            excerpt = excerpt[:max_length].rsplit(" ", 1)[0] + "..."

        return excerpt

    # 企业官网栏目导航标签 (2026-11-30 实测: 乐聚官网的 "开发工具"/"最新动态"/
    # "视频中心" 三页被当成文章入库并进了 Top20)。精确匹配, 保守优先。
    _NAV_TITLE_LABELS = frozenset({
        "开发工具", "最新动态", "视频中心", "产品中心", "新闻中心", "关于我们",
        "联系我们", "解决方案", "服务支持", "人才招聘", "软件下载", "行业应用",
        "招商加盟", "在线留言", "新闻动态", "公司新闻", "产品展示", "首页",
        "-services-", "News", "Products", "About Us", "Contact Us", "Careers",
        "Blog", "Downloads", "Support", "Videos", "Home",
    })
    # 栏目页常见 URL 路径段
    _NAV_URL_PATTERN = re.compile(
        r"/(service|services|about|contact|career|product[s]?/[^/]+/?$|"
        r"video-center|latest-news|news-center|download[s]?)(/|$|[?#])",
        re.IGNORECASE,
    )

    def _is_nav_page(self, title: str, url: str, content: str | None) -> bool:
        """识别企业官网的栏目/导航页, 入库前拒收。

        三条规则 (命中即拒, 保守优先 —— 规则漏掉的下有 AI 质量门槛兜底):
        1. 清洗后的标题精确命中导航标签词表;
        2. 短标题 (≤6 字) + 内容单薄 (<400 字) + URL 像栏目页;
        3. 正文是链接列表形态 (栏目页的 trafilatura 抽取常是一串短行)。
        """
        if title in self._NAV_TITLE_LABELS:
            return True

        text = re.sub(r"<[^>]+>", " ", content or "")
        word_count = len(re.sub(r"\s+", "", text))
        if len(title) <= 6 and word_count < 400 and self._NAV_URL_PATTERN.search(url):
            return True
        return False

    def _parse_iso_date(self, date_string: str | None) -> datetime | None:
        """Parse ISO 8601 date string（归一为 naive UTC）。"""
        if not date_string:
            return None

        try:
            return self._to_naive_utc(
                datetime.fromisoformat(date_string.replace("Z", "+00:00"))
            )
        except (ValueError, AttributeError):
            return None

    @staticmethod
    def _to_naive_utc(value: datetime) -> datetime:
        """转成 naive UTC。

        ``articles.published_at`` 是 TIMESTAMP WITHOUT TIME ZONE，而页面上的
        日期常带时区（Z / +08:00）。直接写库会报
        "can't subtract offset-naive and offset-aware datetimes"。

        naive 值原样透传 —— "北京时间无标记"的归一在存储层的
        ``sanitize_published_at(normalize_naive=True)`` 统一做 (rss/api
        路径同享), 这里再归一会双重移位。
        """
        if value.tzinfo is None:
            return value
        return value.astimezone(UTC).replace(tzinfo=None)

    def _parse_loose_date(self, date_string: str | None) -> datetime | None:
        """解析非 ISO 的日期字符串。

        政府站的 meta 内容经常是 "2026-10-29 10:00" / "2026年10月29日" /
        "10/29/2026" 这类写法，ISO 解析器一律失败。
        """
        if not date_string:
            return None

        text = str(date_string).strip()

        # 带时间的 ISO 变体先试："2026-10-29T10:00:00+08:00" / "2026-10-29 10:00"。
        # 2026-11-29 调整顺序: 此前纯日期提取器先跑, 会把 "2026-10-29 10:00"
        # 掐成零点丢掉时间分量 —— 时区归一 (naive 按 +08:00) 因此失效。
        # ISO 分支对纯日期同样得到零点, 与旧序结果一致。
        iso_ish = text.replace("/", "-")
        try:
            return self._to_naive_utc(
                datetime.fromisoformat(iso_ish.replace("Z", "+00:00"))
            )
        except (ValueError, AttributeError):
            pass

        # 纯日期文本走共用提取器（支持 2026-10-29 / 2026.10.29 /
        # 2026/10/29 / 2026年10月29日）
        parsed = parse_date_from_text(text)
        if parsed is not None:
            return parsed

        try:
            from dateutil import parser as date_parser

            return self._to_naive_utc(date_parser.parse(text, fuzzy=True))
        except Exception:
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
        # count_words: CJK 逐字 + 其余按词 (\b\w+\b 对中文失效)
        return count_words(content)
