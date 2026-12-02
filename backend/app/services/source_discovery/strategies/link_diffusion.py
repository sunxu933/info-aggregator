"""
Link Diffusion Strategy for source discovery.

Extracts external links from known source articles to discover new sources.
Uses link validation and deduplication to find quality sources.
"""
import asyncio
import html
import logging
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.http_headers import browser_headers
from app.core.ssrf import ssrf_guarded_client
from app.models.source import Source
from app.models.source_discovery import DISCOVERY_METHODS, DISCOVERY_STATUS, SourceDiscovery
from app.models.source_link import SourceLink
from app.services.source_discovery.strategies.search_supplement import (
    URL_BLACKLIST_HOSTS,
    URL_BLACKLIST_PATTERNS,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExtractedLink:
    """Immutable data class representing an extracted link."""

    url: str
    source_url: str
    anchor_text: str | None = None
    link_context: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "url": self.url,
            "source_url": self.source_url,
            "anchor_text": self.anchor_text,
            "link_context": self.link_context,
        }


@dataclass(frozen=True)
class ValidationResult:
    """Immutable result of source validation."""

    is_valid: bool
    url: str
    title: str | None = None
    description: str | None = None
    is_feed: bool = False
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "is_valid": self.is_valid,
            "url": self.url,
            "title": self.title,
            "description": self.description,
            "is_feed": self.is_feed,
            "errors": self.errors,
            "warnings": self.warnings,
            "metadata": self.metadata,
        }


class LinkDiffusionStrategy:
    """
    Source discovery strategy using link diffusion.

    Extracts external links from articles fetched from known sources,
    validates them as potential information sources, and deduplicates
    against existing discoveries.
    """

    # Link extraction patterns
    HTML_LINK_PATTERN = re.compile(
        r'<a\s+(?:[^>]*?\s+)?href=(["\'])([^"\']*?)\1[^>]*>(.*?)</a>',
        re.IGNORECASE | re.DOTALL,
    )

    RSS_LINK_PATTERN = re.compile(
        r'<(?:atom:)?link\s+(?:[^>]*?\s+)?href=(["\'])([^"\']*?)\1',
        re.IGNORECASE,
    )

    # Common feed path patterns
    FEED_PATH_PATTERNS = [
        r"/feed/?$",
        r"/rss/?$",
        r"/atom/?$",
        r"/rss\.xml$",
        r"/atom\.xml$",
        r"/feed\.xml$",
        r"/news/?$",
        r"/blog/?$",
    ]

    # Domains to exclude (social media, trackers, etc.)
    # 2026-10-31: 补上中国的社交分享平台 —— 页面上的"分享到微博/QQ/微信"
    # 按钮的 href 指向的是分享服务而不是内容源, 之前漏网后被当成候选信源
    # 大量收进来 (domain 1 的候选池里一度全是这类)。
    EXCLUDED_DOMAINS = {
        "twitter.com",
        "x.com",
        "facebook.com",
        "instagram.com",
        "linkedin.com",
        "youtube.com",
        "tiktok.com",
        "reddit.com",
        "weibo.com",
        "weibo.cn",
        "qzone.qq.com",
        "connect.qq.com",
        "weixin.qq.com",
        "tieba.baidu.com",
        "douban.com",
        "renren.com",
        "jyshare.com",
        "tracking.",
        "analytics.",
        "doubleclick.net",
        "googletagmanager.com",
        "google-analytics.com",
    }

    # File extensions that are never information sources (images, archives,
    # binaries, documents, stylesheets, scripts, media).
    RESOURCE_EXTENSIONS = {
        ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp",
        ".ico", ".avif", ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2",
        ".xz", ".exe", ".dmg", ".msi", ".apk", ".mp3", ".mp4", ".avi",
        ".mov", ".wmv", ".flv", ".webm", ".m4a", ".wav", ".css", ".js",
        ".json", ".csv", ".xls", ".xlsx", ".doc", ".docx", ".ppt", ".pptx",
        ".txt", ".xml",
    }

    # Path substrings that indicate utility pages rather than content sources.
    JUNK_PATH_MARKERS = (
        "/privacy", "/terms", "/legal", "/login", "/register", "/signin",
        "/signup", "/account", "/download", "/mailto", "/contact", "/about",
    )

    # Protocol for validation timeout (seconds)
    DEFAULT_TIMEOUT = 10

    # 吞吐优化：并发抓取/校验的粒度。源级并发 + 源内链接校验并发，
    # 配合 httpx.AsyncClient 可把单轮数小时的串行爬取降到十几分钟。
    SOURCE_CONCURRENCY = 5
    LINK_CONCURRENCY = 5
    # 单个源最多校验的链接数，防止超大页面拖垮整轮发现。
    PER_SOURCE_VALIDATION_CAP = 25

    def __init__(
        self,
        session: AsyncSession,
        timeout: int = DEFAULT_TIMEOUT,
        user_agent: str | None = None,
        max_depth: int = 1,
    ) -> None:
        """
        Initialize the link diffusion strategy.

        Args:
            session: Async database session
            timeout: HTTP request timeout in seconds
            user_agent: Custom User-Agent header for requests
            max_depth: Maximum link depth to follow (1 = direct links only)
        """
        self._session = session
        self._timeout = timeout
        self._max_depth = max_depth
        self._discovered_urls: set[str] = set()
        self._processed_urls: set[str] = set()
        self._db_lock = asyncio.Lock()
        # 归一化 URL -> source id, 用于把出站链接解析成"指向哪个已知信源"。
        # 由 _load_source_id_map() 填充。
        self._source_id_by_url: dict[str, int] = {}
        # 域名 -> source id(仅在该域名只对应一个已知信源时保留)
        self._source_id_by_domain: dict[str, int] = {}

        # Configure HTTP client with browser-like headers
        headers = browser_headers()
        if user_agent:
            headers["User-Agent"] = user_agent
        # SSRF 守卫: 本策略 GET 的 URL 来自外部页面里的任意链接,
        # 每个请求 (含重定向跳发) 都必须过内网/元数据地址黑名单。
        self._client = ssrf_guarded_client(
            headers=headers,
            timeout=timeout,
            follow_redirects=True,
            verify=True,
        )

    @property
    def name(self) -> str:
        """Strategy name for identification."""
        return "link_diffusion"

    @property
    def discovered_urls(self) -> set[str]:
        """Get set of discovered URLs."""
        return self._discovered_urls.copy()

    @property
    def processed_urls(self) -> set[str]:
        """Get set of processed URLs."""
        return self._processed_urls.copy()

    def clear_cache(self) -> None:
        """Clear internal URL caches."""
        self._discovered_urls.clear()
        self._processed_urls.clear()
        logger.info("Cleared URL caches")

    async def discover(
        self,
        source_urls: list[str] | None = None,
        limit: int | None = None,
        discovered_by_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """
        Discover new sources by extracting links from existing sources.

        Args:
            source_urls: Optional list of source URLs to process.
                         If None, fetches all active sources from database.
            limit: Optional limit on number of discoveries to return
            discovered_by_id: Optional user ID who initiated discovery

        Returns:
            List of discovery dictionaries with discovered source information
        """
        # Get sources to process
        if source_urls is None:
            sources = await self._get_active_sources()
            source_urls = [s.url for s in sources]

        # 加载 归一化URL -> source id 映射(记录信源关系时需要)
        await self._load_source_id_map()

        sem = asyncio.Semaphore(self.SOURCE_CONCURRENCY)
        # 全局已新增发现计数（在 _db_lock 保护下更新），用于并发下近似执行 limit。
        total_added: list[int] = [0]

        async def process_source(source_url: str) -> list[dict[str, Any]]:
            async with sem:
                return await self._process_source(
                    source_url,
                    discovered_by_id,
                    limit,
                    total_added,
                )

        source_list = source_urls[:limit] if limit else source_urls
        results = await asyncio.gather(
            *(process_source(url) for url in source_list),
            return_exceptions=True,
        )

        discoveries: list[dict[str, Any]] = []
        for result in results:
            # gather(return_exceptions=True) 会把 BaseException（含
            # CancelledError）原样放进结果；只判 Exception 会漏掉
            # CancelledError，导致 extend 收到异常对象本身。
            # 按 BaseException 判别才与 gather 语义一致。
            if isinstance(result, BaseException):
                logger.error(f"Source processing error: {result}")
                continue
            discoveries.extend(result)

        logger.info(
            f"Link diffusion finished: {len(source_list)} sources, "
            f"{len(discoveries)} new discoveries"
        )
        return discoveries

    async def _load_source_id_map(self) -> None:
        """加载 归一化URL -> source id 映射。

        用来把页面出站链接解析成"它指向哪个已知信源" —— 这正是
        ``source_links.target_source_id`` 的语义, 也是引用图
        (``link_analyzer.build_graph``) 与影响力分
        (``influence_evaluator``) 的唯一数据来源。

        两级匹配:
        1. 完整归一化 URL 精确匹配;
        2. 域名级回退 —— 信源主页是 ``https://www.nature.com/`` 而页面里的
           出站链接是 ``https://www.nature.com/articles/xxx``, 精确匹配不上,
           但它们属于同一个信源。域名下有多个信源时不猜(丢弃)。

        加载失败不影响主流程(发现候选信源照常进行), 只是关系记录会退化为
        "只记 target_url, 不解析 target_source_id"。
        """
        try:
            rows = (
                await self._session.execute(select(Source.id, Source.url))
            ).all()
            by_url: dict[str, int] = {}
            by_domain: dict[str, int] = {}
            ambiguous: set[str] = set()
            for source_id, url in rows:
                if not url:
                    continue
                normalized = self._normalize_url(url)
                by_url[normalized] = source_id
                domain = urlparse(normalized).netloc
                if domain in by_domain and by_domain[domain] != source_id:
                    ambiguous.add(domain)
                else:
                    by_domain[domain] = source_id
            for domain in ambiguous:
                by_domain.pop(domain, None)
            self._source_id_by_url = by_url
            self._source_id_by_domain = by_domain
        except Exception as e:
            logger.warning(f"Could not load the source id map: {e}")
            self._source_id_by_url = {}
            self._source_id_by_domain = {}

    def _resolve_target_source_id(self, target_url: str) -> int | None:
        """把一个出站 URL 解析成它指向的已知信源 id。

        先按完整归一化 URL 精确匹配, 再按域名回退(信源主页是
        ``https://www.nature.com/`` 而出站链接是
        ``https://www.nature.com/articles/xxx`` 时属于同一个信源)。
        """
        exact = self._source_id_by_url.get(target_url)
        if exact is not None:
            return exact
        return self._source_id_by_domain.get(urlparse(target_url).netloc)

    async def _record_source_links(
        self, source_url: str, validated: list[tuple[Any, Any]]
    ) -> int:
        """把出站链接记成信源关系 (source_links)。

        这张表此前**只有读方、没有写方**: link_analyzer(9 个分析方法)、
        influence_evaluator(影响力分)、source_service 都在读它, 但全项目没有
        任何地方插入过 —— 所以表恒空, 影响力分恒为 0, authority_score 永远
        缺"被引用"这一维。

        link_diffusion 本来就在提取页面出站链接, 顺手把它们记成关系即可,
        **零额外 HTTP 请求**。

        Returns:
            写入条数
        """
        if not validated:
            return 0
        normalized_source = self._normalize_url(source_url)
        source_id = self._source_id_by_url.get(normalized_source)
        if source_id is None:
            # 源本身不在 sources 表里(例如刚被发现的候选) —— 无从记起
            return 0

        source_domain = urlparse(normalized_source).netloc
        written = 0
        async with self._db_lock:
            for link, validation in validated:
                target_url = self._normalize_url(link.url)
                if target_url == normalized_source:
                    continue
                target_source_id = self._resolve_target_source_id(target_url)
                existing = (
                    await self._session.execute(
                        select(SourceLink.id)
                        .where(
                            SourceLink.source_id == source_id,
                            SourceLink.target_url == target_url,
                        )
                        .limit(1)
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    continue
                self._session.add(
                    SourceLink(
                        source_id=source_id,
                        target_source_id=target_source_id,
                        target_url=target_url,
                        link_type="content",
                        link_text=(link.anchor_text or "")[:500] or None,
                        context=(link.link_context or "")[:500] or None,
                        is_internal=(
                            target_source_id is None
                            and urlparse(target_url).netloc == source_domain
                        ),
                        # 正文锚文本 —— 可信度高于导航链接, 但低于显式引用
                        confidence=0.6,
                    )
                )
                written += 1
            if written:
                await self._session.commit()
        return written

    async def _process_source(
        self,
        source_url: str,
        discovered_by_id: int | None,
        limit: int | None,
        total_added: list[int],
    ) -> list[dict[str, Any]]:
        """处理单个源：并发抓取链接 → 并发校验 → 串行去重/入库。"""
        normalized_url = self._normalize_url(source_url)
        if normalized_url in self._processed_urls:
            return []
        self._processed_urls.add(normalized_url)

        try:
            links = await self.extract_links(source_url)
        except Exception as e:
            logger.error(f"Failed to extract links from {source_url}: {e}")
            return []

        if not links:
            return []
        logger.info(f"Extracted {len(links)} links from {source_url}")

        # 并发校验链接（HTTP 是最大耗时点）
        validation_sem = asyncio.Semaphore(self.LINK_CONCURRENCY)

        async def validate_link(
            link: ExtractedLink,
        ) -> tuple[ExtractedLink, ValidationResult] | None:
            async with validation_sem:
                try:
                    return link, await self.validate_source(link.url)
                except Exception as e:
                    logger.warning(f"Validation failed for {link.url}: {e}")
                    return None

        validated: list[tuple[Any, Any]] = []
        link_tasks = [
            validate_link(link)
            for link in links[: self.PER_SOURCE_VALIDATION_CAP]
        ]
        for coro in asyncio.as_completed(link_tasks):
            result = await coro
            if result is not None:
                link, validation = result
                if validation.is_valid:
                    validated.append((link, validation))

        # 记录信源之间的链接关系 (source_links) —— 见 _record_source_links 的说明。
        # 与"发现候选信源"是同一批链接, 但语义不同: 一条是"这个页面链接到了
        # 那里"(关系), 一条是"那里可能是个值得收录的信源"(候选)。
        try:
            link_count = await self._record_source_links(source_url, validated)
            if link_count:
                logger.info(f"Recorded {link_count} source links from {source_url}")
        except Exception as e:
            logger.warning(f"Could not record source links for {source_url}: {e}")

        # 去重 + 数据库检查 + 生成发现记录：共享状态串行化
        source_discoveries: list[dict[str, Any]] = []
        async with self._db_lock:
            for link, validation in validated:
                if limit and total_added[0] >= limit:
                    break
                normalized_link = self._normalize_url(link.url)
                if normalized_link in self._discovered_urls:
                    continue

                existing = await self._session.execute(
                    select(SourceDiscovery).where(
                        SourceDiscovery.url == normalized_link,
                    )
                )
                if existing.scalar_one_or_none():
                    self._discovered_urls.add(normalized_link)
                    continue

                self._discovered_urls.add(normalized_link)
                # 质量评估：validate_source 刚刚已经把这个页面抓下来并校验过，
                # 顺手用同一份响应算一次质量分 —— 不额外发任何 HTTP 请求。
                # 以前这里写死 quality_score=None, 于是每一个扩散出来的候选
                # 都带着 0.5 的置信度诞生, 既过不了 0.6 的提升门槛, 也永远
                # 不会被质量评估重写。
                quality = self._assess_quality(validation, normalized_link)
                discovery_data = {
                    "url": normalized_link,
                    "title": validation.title,
                    "description": validation.description,
                    "discovery_method": DISCOVERY_METHODS[1],  # "link_diffusion"
                    "fetch_strategy": "web_scrape",
                    "source_type": "web",
                    "discovered_by_id": discovered_by_id,
                    "metadata": self._serialize_metadata(
                        {
                            "source_url": link.source_url,
                            "anchor_text": link.anchor_text,
                            "link_context": link.link_context,
                            "is_feed": validation.is_feed,
                            "validation_warnings": validation.warnings,
                            **validation.metadata,
                        }
                    ),
                    "status": DISCOVERY_STATUS[0],  # "pending"
                    "quality_score": quality.get("quality_estimate"),
                    "quality_estimate": quality.get("quality_estimate"),
                    "confidence": quality.get("confidence"),
                }
                source_discoveries.append(discovery_data)
                total_added[0] += 1
                logger.info(f"Created discovery for: {normalized_link}")

        return source_discoveries

    async def extract_links(
        self,
        url: str,
        content: str | None = None,
    ) -> list[ExtractedLink]:
        """
        Extract external links from article content.

        Args:
            url: Source URL (for context and relative link resolution)
            content: Optional HTML content. If None, fetches from URL.

        Returns:
            List of extracted links

        Raises:
            httpx.HTTPError: If content fetch fails
        """
        # Fetch content if not provided
        if content is None:
            response = await self._client.get(url)
            response.raise_for_status()
            content = response.text

        links: list[ExtractedLink] = []
        source_domain = urlparse(url).netloc

        # Extract HTML links
        for match in self.HTML_LINK_PATTERN.finditer(content):
            href = match.group(2)
            anchor = match.group(3).strip()

            # Skip empty anchors
            if not anchor or anchor.isspace():
                continue

            # Clean anchor text (strip HTML tags)
            anchor_clean = re.sub(r"<[^>]+>", "", anchor).strip()

            # Resolve relative URLs
            absolute_url = urljoin(url, href)

            # Reject explicit non-http(s) schemes (mailto:, javascript:, tel:,
            # data:, file:) that urljoin passes through as absolute, and URLs
            # whose netloc encodes an e-mail address (a bare "mailto:user@host"
            # href gets turned into "https://mailto:user@host" by the scheme
            # fallback in _normalize_url).
            parsed_url = urlparse(absolute_url)
            if parsed_url.scheme not in ("http", "https") or not parsed_url.hostname:
                continue
            if "@" in parsed_url.netloc:
                continue

            # Skip resource files (images, PDFs, archives, media...).
            path_lower = (parsed_url.path or "").lower()
            if path_lower.endswith(tuple(self.RESOURCE_EXTENSIONS)):
                continue

            # Skip utility pages (privacy/terms/login/download/...).
            if any(marker in path_lower for marker in self.JUNK_PATH_MARKERS):
                continue

            # Apply the shared discovery blacklist (same YAML config used by
            # search_supplement): hostname + URL-path patterns.
            host_lower = parsed_url.hostname.lower()
            if host_lower in URL_BLACKLIST_HOSTS or host_lower.endswith(
                tuple(f".{h}" for h in URL_BLACKLIST_HOSTS)
            ):
                continue
            if any(pattern in path_lower for pattern in URL_BLACKLIST_PATTERNS):
                continue

            # Skip if same domain (internal link)
            link_domain = urlparse(absolute_url).netloc
            if link_domain == source_domain:
                continue

            # Skip excluded domains
            if self._is_excluded_domain(absolute_url):
                continue

            # Normalize URL
            normalized_url = self._normalize_url(absolute_url)

            # Skip non-http protocols
            if not normalized_url.startswith(("http://", "https://")):
                continue

            links.append(
                ExtractedLink(
                    url=normalized_url,
                    source_url=url,
                    anchor_text=anchor_clean or None,
                )
            )

        return self._deduplicate_links(links)

    async def validate_source(
        self,
        url: str,
    ) -> ValidationResult:
        """
        Validate a URL as a potential information source.

        Args:
            url: URL to validate

        Returns:
            ValidationResult with validation details
        """
        errors: list[str] = []
        warnings: list[str] = []
        metadata: dict[str, Any] = {}

        # Normalize URL
        normalized_url = self._normalize_url(url)

        # Basic URL validation
        if not self._is_valid_url(normalized_url):
            errors.append("Invalid URL format")
            return ValidationResult(is_valid=False, url=normalized_url, errors=errors)

        # Check excluded domains
        if self._is_excluded_domain(normalized_url):
            errors.append("Domain is excluded")
            return ValidationResult(is_valid=False, url=normalized_url, errors=errors)

        # Try to fetch and validate
        try:
            response = await self._client.get(normalized_url)
            response.raise_for_status()

            content = response.text
            content_type = response.headers.get("content-type", "")

            # Check if it's a feed
            is_feed = self._is_feed_content(content, content_type)

            # Extract title and description
            title, description = self._extract_metadata(content)

            # Store metadata
            metadata = {
                "status_code": response.status_code,
                "content_type": content_type,
                "content_length": len(content),
                "final_url": str(response.url),
                "redirected": str(response.url) != normalized_url,
            }

            # Add warning for redirects
            if metadata["redirected"]:
                warnings.append(f"URL redirects to {response.url}")

            return ValidationResult(
                is_valid=True,
                url=normalized_url,
                title=title,
                description=description,
                is_feed=is_feed,
                warnings=warnings,
                metadata=metadata,
            )

        except httpx.HTTPStatusError as e:
            errors.append(f"HTTP status error: {e.response.status_code}")
        except httpx.TimeoutException:
            errors.append("Request timeout")
        except httpx.NetworkError:
            errors.append("Network error")
        except Exception as e:
            errors.append(f"Validation error: {str(e)}")

        return ValidationResult(
            is_valid=False,
            url=normalized_url,
            errors=errors,
        )

    def _assess_quality(
        self,
        validation: ValidationResult,
        url: str,
    ) -> dict[str, float | None]:
        """
        Score a validated candidate with the shared QualityValidator.

        Reuses the response that ``validate_source`` already fetched -- no
        extra HTTP request.

        Args:
            validation: Result of ``validate_source``
            url: Normalized candidate URL

        Returns:
            Dict with "quality_estimate", "authority_estimate" and
            "confidence"; all None when the assessment could not run.
        """
        from app.services.source_discovery.validators.quality_validator import (
            QualityValidator,
        )

        metadata = {
            **(validation.metadata or {}),
            "title": validation.title,
            "description": validation.description,
            "is_feed": validation.is_feed,
        }

        try:
            score = QualityValidator().assess_from_metadata(metadata, url)
        except Exception as e:  # noqa: BLE001 -- quality is an enhancement
            logger.debug(f"Quality assessment failed for {url}: {e}")
            return {
                "quality_estimate": None,
                "authority_estimate": None,
                "confidence": None,
            }

        return {
            "quality_estimate": score.overall_score,
            "authority_estimate": score.authority_score,
            "confidence": score.confidence,
        }

    async def close(self) -> None:
        """Close HTTP client."""
        await self._client.aclose()
        logger.info("Closed HTTP client")

    async def _get_active_sources(self) -> list[Source]:
        """
        Get healthy active sources from the sources table.

        历史实现从 source_discoveries 取全部已提升发现（可能上百条死链），
        导致每轮发现都要爬大量无效 URL。改为只爬取 sources 表中 status=active
        且未达熔断阈值的健康源，聚焦高质量源、大幅降低每轮耗时。

        Returns:
            List of healthy active sources
        """
        result = await self._session.execute(
            select(Source).where(
                Source.status == "active",
                Source.consecutive_failures < Source.SUSPEND_FAILURE_THRESHOLD,
            )
        )
        return list(result.scalars().all())

    def _normalize_url(self, url: str) -> str:
        """
        Normalize URL for consistent comparison.

        Args:
            url: URL to normalize

        Returns:
            Normalized URL
        """
        url = html.unescape(url.strip().lower())

        # Add scheme if missing
        if not url.startswith(("http://", "https://")):
            url = f"https://{url}"

        # Remove trailing slash
        if url.endswith("/"):
            url = url[:-1]

        # Remove common tracking parameters
        parsed = urlparse(url)
        # Keep only essential params, remove tracking
        tracking_params = {
            "utm_source",
            "utm_medium",
            "utm_campaign",
            "utm_content",
            "utm_term",
            "fbclid",
            "gclid",
        }

        if parsed.query:
            params = [
                p for p in parsed.query.split("&")
                if p.split("=")[0] not in tracking_params
            ]
            query = "&".join(params) if params else ""
            url = parsed._replace(query=query).geturl()

        return url

    def _is_valid_url(self, url: str) -> bool:
        """
        Check if URL has valid format.

        Args:
            url: URL to validate

        Returns:
            True if URL format is valid
        """
        if not url:
            return False
        if not url.startswith(("http://", "https://")):
            return False

        parsed = urlparse(url)
        if not parsed.hostname or "." not in parsed.hostname:
            return False
        # Reject URLs whose netloc carries e-mail userinfo (e.g. the
        # "https://mailto:user@host" artifacts produced by scheme fallback).
        if "@" in parsed.netloc:
            return False
        return True

    def _is_excluded_domain(self, url: str) -> bool:
        """
        Check if URL domain is in exclusion list.

        Args:
            url: URL to check

        Returns:
            True if domain is excluded
        """
        domain = urlparse(url).netloc.lower()

        for excluded in self.EXCLUDED_DOMAINS:
            if domain == excluded or domain.endswith(f".{excluded}"):
                return True

        return False

    def _is_feed_content(self, content: str, content_type: str) -> bool:
        """
        Check if content appears to be a feed.

        Args:
            content: HTML/XML content
            content_type: Content-Type header value

        Returns:
            True if content appears to be a feed
        """
        # Check content type
        content_type_lower = content_type.lower()
        if any(ct in content_type_lower for ct in ["application/rss", "application/atom", "application/xml"]):
            return True

        # Check content for feed markers
        feed_markers = [
            "<rss",
            "<feed",
            '<rss version=',
            "<atom:feed",
            "<?xml",
        ]
        content_lower = content[:2000].lower()

        return any(marker in content_lower for marker in feed_markers)

    def _extract_metadata(self, content: str) -> tuple[str | None, str | None]:
        """
        Extract title and description from HTML content.

        Args:
            content: HTML content

        Returns:
            Tuple of (title, description)
        """
        title = None
        description = None

        # Extract title
        title_match = re.search(r"<title>(.*?)</title>", content, re.IGNORECASE | re.DOTALL)
        if title_match:
            title = title_match.group(1).strip()

        # Extract meta description
        desc_match = re.search(
            r'<meta\s+name=["\']description["\']\s+content=(["\'])([^"\']*?)\1',
            content,
            re.IGNORECASE,
        )
        if desc_match:
            description = desc_match.group(2).strip()

        return title, description

    def _deduplicate_links(self, links: list[ExtractedLink]) -> list[ExtractedLink]:
        """
        Remove duplicate links based on normalized URL.

        Args:
            links: List of extracted links

        Returns:
            Deduplicated list of links
        """
        seen: set[str] = set()
        unique_links: list[ExtractedLink] = []

        for link in links:
            normalized = self._normalize_url(link.url)
            if normalized not in seen:
                seen.add(normalized)
                unique_links.append(link)

        return unique_links

    def _serialize_metadata(self, metadata: dict[str, Any]) -> str:
        """
        Serialize metadata to JSON string.

        Args:
            metadata: Metadata dictionary

        Returns:
            JSON string
        """
        import json

        try:
            return json.dumps(metadata)
        except (TypeError, ValueError) as e:
            logger.warning(f"Failed to serialize metadata: {e}")
            return "{}"


__all__ = ["LinkDiffusionStrategy", "ExtractedLink", "ValidationResult"]
