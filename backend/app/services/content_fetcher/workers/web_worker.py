"""
Web worker for crawling and extracting content from web pages.

Uses Playwright for JavaScript rendering and trafilatura for content extraction.
"""

import asyncio
import re
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast
from urllib.parse import parse_qs, urlencode, urljoin, urlparse, urlunparse

import httpx

from app.core.http_headers import browser_headers
from app.core.ssrf import ssrf_guarded_client, validate_outbound_url
from app.models.source import Source
from app.utils.logger import get_logger

from ..date_hints import find_date_near
from ..models import ArticleData
from ..parsers import ArticleParser
from ..parsers.robots_checker import RobotsChecker

if TYPE_CHECKING:
    from bs4 import BeautifulSoup, Tag
    from playwright.async_api import Browser, BrowserContext, Playwright

logger = get_logger(__name__)


def _find_local_chromium() -> Path | None:
    """Find a chromium build already installed on this machine.

    Playwright pins an exact browser revision, and the pip package drifts
    away from whatever ``playwright install`` downloaded earlier. When the
    pinned revision is missing, any recent chromium on the box will do --
    playwright only speaks CDP to it.

    Returns the newest chromium executable found, or None.
    """
    roots = [
        Path.home() / "AppData" / "Local" / "ms-playwright",
        Path.home() / ".cache" / "ms-playwright",
        Path("/ms-playwright"),
    ]
    patterns = (
        "chromium-*/chrome-win64/chrome.exe",
        "chromium-*/chrome-linux/chrome",
        "chromium-*/chrome-mac/Chromium.app/Contents/MacOS/Chromium",
        "chromium_headless_shell-*/chrome-headless-shell-win64/chrome-headless-shell.exe",
        "chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell",
    )
    found: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        for pattern in patterns:
            try:
                found.extend(p for p in root.glob(pattern) if p.is_file())
            except OSError:
                continue
    if not found:
        return None
    # Newest revision wins: sort by the numeric build id in the directory name.
    def _rev(p: Path) -> int:
        for part in p.parts:
            if part.startswith(("chromium-", "chromium_headless_shell-")):
                tail = part.rsplit("-", 1)[-1]
                if tail.isdigit():
                    return int(tail)
        return 0

    return max(found, key=_rev)


class WebWorker:
    """
    Worker for fetching content from web pages.

    Handles web crawling, article link extraction, and content parsing.
    Checks robots.txt compliance via RobotsChecker (fail-open on errors).
    """

    DEFAULT_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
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
        r"/detail/",
        r"/t/",             # Platform article path (jintiankansha, etc.)
        r"/p/",
        r"-article-",
        r"/\d{4}/\d{2}/",  # Date patterns like /2024/01/
        # -- 中文政府站 / 中文媒体 ------------------------------------------
        # 这些站点的正文 URL 用日期段或长编号标识条目，不用 /news/ 这类
        # 英文路径，实测 21 个候选政府/媒体源里有一半因此被判成非文章
        # （北京住建委 /bjjs/xxgk/zcwj2024/gfxwj40/xxyx/744055110/index.shtml
        #  一条都识别不出来）。四种实测形态：
        #   住建部     /gongkai/zc/wjk/art/2026/art_<32位hex>.html   -> /art/
        #   中国政府网 /zhengce/jiedu/tujie/202610/content_7084502.htm -> content_<数字>
        #   自然资源部 /dt/ywbb/202610/t20261030_2941506.html        -> /20<数字>/
        #   深圳住建局 /xxgk/tzgg/content/post_13045291.html         -> post_<数字>
        r"/art(?:/|_)",
        r"content_\d+",
        r"post_\d+",
        r"/20\d{4,}/",
        r"/20\d{2}-\d{2}-\d{2}/",
        r"t20\d{6}",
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

    # Phase 3A Step 2: 主内容容器选择器（按优先级排列）
    _MAIN_SELECTORS = (
        "main",
        "article",
        "[role='main']",
        ".content",
        ".main-content",
        ".post-content",
        ".article-content",
        ".entry-content",
        "#content",
        "#main",
        ".list",
        ".news-list",
        ".article-list",
        ".post-list",
    )

    # Phase 3A Step 2: 跳过非文章区的 class/ID 关键词
    _SKIP_CLASS_KEYWORDS = (
        "sidebar", "nav", "navbar", "footer", "header", "comment",
        "related", "widget", "menu", "breadcrumb", "pagination",
        "search", "social", "share", "advert", "sponsor",
        "toolbar", "topbar", "subnav",
    )

    # Phase 3A Step 2: 合法的主内容容器标签。
    #
    # 容器里必须能装下 <a>，否则选中了也等于没选。实测南京市住建局
    # /dtxx/zwdt/ 的 _MAIN_SELECTORS 命中了 <input class="seah-con">
    # ——一个输入框，里面一个链接都没有，于是文章链接数直接归零
    # （同页全页扫描能拿到 15 条）。
    _CONTAINER_TAGS = (
        "div", "section", "main", "article", "ul", "ol", "table",
        "tbody", "td", "body", "html", "dd", "dl", "nav", "aside",
    )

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

        # P0 #6: robots.txt compliance checker (fail-open on errors)
        self.robots_checker = RobotsChecker(user_agent=self.DEFAULT_USER_AGENT)

        # HTTP client
        self._client: httpx.AsyncClient | None = None
        # Playwright 对象按需惰性创建（见 _start_browser），类型仅在 TYPE_CHECKING 引入
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._browser_context: BrowserContext | None = None
        # 浏览器按需启动，并发下只启一次
        self._browser_lock = asyncio.Lock()

        # 列表页上抓到的发布日期 {normalized_url: datetime}。
        # 正文页解析不出日期时用它兜底（中文政府站的日期只在列表页）。
        # 取不到日期的链接存 None（find_date_near 可返回 None）。
        self._link_dates: dict[str, datetime | None] = {}

        # Semaphore for concurrency control
        self._semaphore = asyncio.Semaphore(self.MAX_CONCURRENT_REQUESTS)

        # Rate limiter for requests
        self._rate_limiter = asyncio.Semaphore(self.MAX_CONCURRENT_REQUESTS)

    async def init(self) -> None:
        """Prepare the worker.

        **浏览器按需启动** —— 这里不再启动 Playwright。

        之前这里无条件启动浏览器，而 ``ContentFetcher.init_workers()`` 在
        **每个**抓取任务开始时都会调它 —— 等于每个源都启一次浏览器
        （几秒 + 几百 MB 内存），哪怕它只用纯 HTTP。日志里那条
        "Bundled playwright browser unavailable... falling back to local
        chromium" 警告就是这么来的（每个源刷一遍）。

        但**不能**简单地不启动：``extract_article_links`` 里是
        ``if use_playwright and self._browser_context:`` —— 浏览器没起来时，
        需要 JS 渲染的源会**静默降级成纯 HTTP**，拿到 "Please enable
        JavaScript" 的质询页（历史 bug，CLAUDE.md 有记）。

        所以改成：``init()`` 只做准备工作，真正要渲染时由
        ``_ensure_browser()`` 启动（带锁，并发只启一次）。
        """
        self._logger.debug("WebWorker ready (Playwright starts on demand)")

    async def _ensure_browser(self) -> None:
        """确保 Playwright 浏览器已启动（按需，只启一次）。"""
        if self._browser_context is not None:
            return
        async with self._browser_lock:
            if self._browser_context is not None:
                return
            await self._start_browser()

    async def _start_browser(self) -> None:
        """启动 Playwright 浏览器并建好 context。"""
        try:
            from playwright.async_api import async_playwright

            self._playwright = await async_playwright().start()

            # Use chromium for better compatibility
            launch_args = [
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
            ]

            try:
                self._browser = await self._playwright.chromium.launch(
                    headless=True,
                    args=launch_args,
                )
            except Exception as bundled_error:
                # The bundled browser revision can be missing (the pip package
                # and the downloaded browser build drift apart), and the
                # `playwright install` CDN download can be extremely slow.
                # Fall back to a chromium that is already on this machine
                # before giving up -- without it every web_scrape source
                # silently degrades to plain HTTP.
                local_exe = _find_local_chromium()
                if local_exe is None:
                    raise bundled_error
                self._logger.warning(
                    "Bundled playwright browser unavailable (%s); "
                    "falling back to local chromium: %s",
                    str(bundled_error).splitlines()[0][:200],
                    local_exe,
                )
                self._browser = await self._playwright.chromium.launch(
                    headless=True,
                    executable_path=str(local_exe),
                    args=launch_args,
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
        # P0 #6: close robots checker HTTP client
        await self.robots_checker.close()

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client."""
        if self._client is None:
            # SSRF 守卫: JSON-LD 等提取链接来自页面内容, 逐跳校验必不可少
            self._client = ssrf_guarded_client(
                timeout=self.DEFAULT_TIMEOUT,
                headers=browser_headers({"User-Agent": self.DEFAULT_USER_AGENT}),
                follow_redirects=True,
            )
        return self._client

    def _use_playwright(self, source: Source) -> bool:
        """该信源是否需要 Playwright 渲染（JS 反爬页面）。

        信源级开关存在 ``discovery_metadata.use_playwright``。

        历史 bug: 这里读的是 ``source.metadata`` —— 那是 SQLAlchemy declarative
        的类级 ``MetaData`` 对象，**没有 .get()**，一调用就 AttributeError。
        于是"JS 渲染"开关从未生效过：想抓 JS 反爬页的源只能拿到
        "Please enable JavaScript" 的质询页（实测天津市住建委-房地产管理公示）。
        """
        metadata = getattr(source, "discovery_metadata", None) or {}
        try:
            return bool(metadata.get("use_playwright", False))
        except AttributeError:
            return False

    async def fetch(self, source: Source) -> list[ArticleData] | None:
        """
        Fetch articles from a web source.

        Args:
            source: Source to fetch from

        Returns:
            List of ArticleData objects; None 表示 fetch 过程发生异常
            （区别于"成功但 0 篇"的空列表，调用方据此记 FAILED 而非 PARTIAL）
        """
        try:
            # Start from source URL
            base_url = source.url
            # SSRF guard: the primary fetch URL must resolve publicly.
            await validate_outbound_url(base_url)

            # Extract article links
            # 信源级 JS 渲染开关（discovery_metadata.use_playwright）：
            # JS 反爬页（返回 "Please enable JavaScript" 质询页）必须走
            # Playwright，纯 HTTP 拿到的页面里一条链接都没有。
            use_playwright = self._use_playwright(source)
            article_links = await self.extract_article_links(
                base_url, use_playwright=use_playwright
            )

            if not article_links:
                self._logger.warning(f"No article links found for source {source.id}")
                return []

            # Limit number of articles
            article_links = article_links[: self.MAX_ARTICLES]

            # Process articles with concurrency control
            articles = await self.process_article_links(
                article_links, source, use_playwright=use_playwright
            )

            self._logger.info(
                f"Fetched {len(articles)} articles from web source {source.id}"
            )

            return articles

        except Exception as e:
            # A5: 异常必须返回 None（而非 []）。返回 [] 会被上游当成
            # "页面正常但没新文章"，把失败污染成健康抓取的语义。
            self._logger.error(f"Error fetching web source {source.id}: {e}")
            return None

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
            if use_playwright:
                # 按需启动浏览器（纯 HTTP 的源不会走到这里）
                await self._ensure_browser()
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
        # P0 #6: robots.txt compliance check (fail-open: allow on error)
        if not await self.robots_checker.can_fetch(url):
            self._logger.warning(f"Blocked by robots.txt: {url}")
            return None

        if not self._browser_context:
            self._logger.warning("Playwright browser context not available")
            return None

        async with self._semaphore:  # Limit concurrent Playwright pages
            page = None
            try:
                page = await self._browser_context.new_page()

                # Navigate to URL
                await page.goto(url, wait_until="domcontentloaded", timeout=timeout)

                # Wait for specific selector if provided
                if wait_for_selector:
                    await page.wait_for_selector(wait_for_selector, timeout=10000)

                # Wait a bit for dynamic content
                await asyncio.sleep(0.5)

                # Get page content
                return await page.content()

            except Exception as e:
                self._logger.error(f"Playwright error fetching {url}: {e}")
                return None
            finally:
                # A6: page 必须无条件关闭。之前 close() 在 try 尾部，
                # goto/wait_for_selector 抛异常时 page 泄漏 —— 反爬站高频
                # 报错时浏览器进程的内存/句柄会持续上涨。
                if page is not None:
                    try:
                        await page.close()
                    except Exception as close_err:
                        self._logger.debug(f"Failed to close playwright page: {close_err}")

    async def fetch_page_http(self, url: str) -> str | None:
        """
        Fetch page using HTTP client (no JS rendering).

        Args:
            url: URL to fetch

        Returns:
            Page HTML or None
        """
        # P0 #6: robots.txt compliance check (fail-open: allow on error)
        if not await self.robots_checker.can_fetch(url):
            self._logger.warning(f"Blocked by robots.txt: {url}")
            return None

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

    def _pick_main_container(self, soup: "BeautifulSoup") -> "Tag | BeautifulSoup":
        """
        Phase 3A Step 2: 定位 HTML 主内容容器.
        按 _MAIN_SELECTORS 优先级扫描, 避开 _SKIP_CLASS_KEYWORDS 区域.
        回退: soup.body (退化 = 当前全页扫描行为).

        Args:
            soup: BeautifulSoup 解析后的 HTML

        Returns:
            Tag 对象 (容器), 外部只在此容器内搜索文章链接；兜底时可能返回
            soup 本身（BeautifulSoup）
        """
        from bs4 import Tag

        for selector in self._MAIN_SELECTORS:
            container = soup.select_one(selector)
            if container is None:
                continue

            # 容器必须能装下链接: <input class="seah-con"> 这种命中会让
            # 文章链接数直接归零 (南京市住建局实测)。
            if (container.name or "").lower() not in self._CONTAINER_TAGS:
                continue

            # 检查容器及其父级是否含非文章关键词 (nav/sidebar 等)
            # 只检查标签的 class 和 id 属性
            has_skip_keyword = False
            for parent in (container, container.parent):
                if parent is None or not isinstance(parent, Tag):
                    continue
                # bs4 stubs 里 get() 默认值不允许 list、返回值是宽类型；
                # html.parser 下 class 恒为 list[str]，cast 收窄（恒等操作）
                class_str = " ".join(cast("list[str]", parent.get("class") or []))
                id_str = cast("str", parent.get("id", "")) or ""
                combined = (class_str + " " + id_str).lower()
                for kw in self._SKIP_CLASS_KEYWORDS:
                    if kw in combined:
                        has_skip_keyword = True
                        break
                if has_skip_keyword:
                    break

            if has_skip_keyword:
                continue

            self._logger.debug(
                "_pick_main_container: matched selector=%r tag=%s.%s",
                selector,
                container.name or "",
                ".".join(cast("list[str]", container.get("class") or [])),
            )
            return container

        # Fallback: body (退化 = 当前全页搜索行为)
        body = soup.body or soup
        self._logger.debug("_pick_main_container: fallback to body")
        return body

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

            # Phase 3A Step 2: 只在主内容容器内搜链接 (避免 nav/sidebar/footer)
            container = self._pick_main_container(soup)
            links = self._collect_links(container, base_url)

            # 容器选错/选窄了就等于没链接 (实测南京市住建局命中 input 标签)。
            # 容器只是"缩小范围以避开导航"的手段，不是目的 —— 拿不到链接时
            # 退回全页扫描，宁可多几个候选也不要零产出。
            if not links:
                fallback = soup.body or soup
                if fallback is not container:
                    links = self._collect_links(fallback, base_url)

            # Phase 3A Step 3: JSON-LD 提取 (并行链路, 与 HTML <a> 标签互补)
            jsonld_urls = self._extract_links_from_jsonld(html, base_url)
            links.update(jsonld_urls)

        except Exception as e:
            self._logger.debug(f"Error extracting links from HTML: {e}")

        return links

    def _collect_links(
        self, container: "Tag | BeautifulSoup | None", base_url: str
    ) -> set[str]:
        """在给定容器内收集文章链接。

        同时把**列表页上的发布日期**记到 ``self._link_dates``：中文政府站
        的发布日期只在列表页出现，正文页没有 ``article:published_time``
        meta，实测 280 篇政策文章的 published_at 全部为空。

        链接文本过滤（``_is_junk_link_text``）：政府站列表里混着大量
        栏目/页脚/首页链接，抓下来后正文页只有一句标题（"欢迎访问…网站"
        "法律声明"），是纯噪音。实测政策域 Top20 里 20 篇有 4 篇是这种。
        """
        links: set[str] = set()
        if container is None:
            return links

        for a_tag in container.find_all("a", href=True):
            # find_all(href=True) 保证属性存在且为单个 str；bs4 stubs 宽类型 cast 收窄
            href = cast(str, a_tag["href"])

            # Resolve relative URLs
            if not href.startswith("http"):
                href = urljoin(base_url, href)

            # 链接文本是栏目/页脚/首页的，不是文章
            if self._is_junk_link_text(a_tag.get_text(" ", strip=True)):
                continue

            # Check if it looks like an article
            if self._is_article_link(href, base_url):
                # Normalize URL
                normalized = self._normalize_url(href)
                links.add(normalized)
                if normalized not in self._link_dates:
                    self._link_dates[normalized] = find_date_near(a_tag)

        return links

    # 链接文本里的无信息量词（栏目页/页脚/翻页/首页）
    _JUNK_LINK_TEXT = (
        "首页",
        "法律声明",
        "规范性文件",
        "法规规章",
        "欢迎访问",
        "关于我们",
        "联系我们",
        "网站首页",
        "网站地图",
        "站点地图",
        "政府信息公开指南",
        "信息公开指南",
        "办事指南",
        "更多",
        "上一页",
        "下一页",
        "返回",
        "打印",
        "关闭",
        "分享",
        "收藏",
        "版权",
        "备案",
        "无障碍",
        "长者",
        "简体",
        "繁體",
        "旧版",
        "回到顶部",
    )

    # 栏目名（出现在"站名-栏目名"这种导航链接的末尾）
    _JUNK_SECTION_WORDS = (
        "公示公告",
        "通知公告",
        "政府公告",
        "政策文件",
        "政策法规",
        "部门动态",
        "政务动态",
        "住房保障动态",
        "工作动态",
        "要闻动态",
        "图片新闻",
        "政务公开",
        "信息公开",
        "新闻发布",
        "媒体报道",
        "互动交流",
        "规划计划",
        "统计数据",
        "财政预算",
        "招标采购",
    )

    # 机构名后缀（用来识别"某某局-栏目名"这种导航链接）
    _ORG_SUFFIX = (
        "委员会",
        "住房和城乡建设局",
        "住房和建设局",
        "住房保障和房产局",
        "房屋管理局",
        "住房城乡建设局",
        "住房和城乡建设部",
        "住房保障局",
        "建设局",
        "建委",
        "住建局",
        "房管局",
        "办公厅",
        "办公室",
        "事务中心",
        "服务中心",
        "管理中心",
        "政府",
        "厅",
        "局",
        "部",
    )

    # 纯文号：没有标题的公文（"建督撤字〔2026〕279号"）
    _DOC_NUMBER_ONLY = re.compile(
        r"^[一-龥]{1,10}[〔\[（(]\d{4}[〕\]）)]\s*\d{1,8}\s*号?$"
    )

    # 裸机构名（"广州市住房保障办公室"）—— 是栏目链接，不是文章
    _ORG_ONLY = re.compile(r"^[一-龥]{2,14}(办公室|事务中心|服务中心|管理中心|办事处)$")

    def _is_junk_link_text(self, text: str) -> bool:
        """链接文本是否是栏目/页脚/首页这类非文章条目。

        实测（政策域）："欢迎访问深圳市住房和建设局网站"、"法律声明"、
        "规范性文件"、"2026年" 抓下来后正文页没有实质内容，却在 Top20 里
        占了 4 席。

        注意不要用"字数少就是噪音"这种粗判 —— "通知""公示"也是两个字，
        却是正经文章的标题。短词必须逐个列进黑名单。

        还要区分**栏目导航**和**文章标题**（两者结尾都是栏目名）：

        - "重庆市住房和城乡建设委员会-公示公告"  → 栏目导航（站名在前）
        - "上海优化房地产政策措施…_政策解读_上海市房屋管理局" → 真标题（站名在后）

        所以只有"机构名 + 分隔符 + 栏目名"这种**前缀形式**才判为噪音。
        """
        t = re.sub(r"\s+", "", text or "")
        if not t:
            return True
        # 纯数字/纯年份/年月（"2026"、"2026年"、"11月"）
        if len(t) <= 5 and re.fullmatch(r"[0-9年月日]+", t):
            return True
        # 纯文号（"建督撤字〔2026〕279号"）—— 没有标题，不是文章
        if self._DOC_NUMBER_ONLY.match(t):
            return True
        # 裸机构名（"广州市住房保障办公室"）
        if self._ORG_ONLY.match(t):
            return True
        # 问答页（"问：承租人在租赁期限内死亡如何处理？"）
        if t.startswith(("问：", "问:", "答：", "答:")):
            return True
        # "站名-栏目名" 形式的栏目导航
        parts = [p for p in re.split(r"[-—–－|]", t) if p]
        if len(parts) == 2:
            head, tail = parts
            if (
                tail in self._JUNK_SECTION_WORDS
                and head.endswith(self._ORG_SUFFIX)
            ):
                return True
        return any(t == kw or t.startswith(kw) for kw in self._JUNK_LINK_TEXT)

    def _extract_links_from_jsonld(self, html: str, base_url: str) -> set[str]:
        """
        Phase 3A Step 3: Extract article links from JSON-LD structured data.

        Many modern websites embed article lists in
        <script type="application/ld+json"> blocks instead of plain <a> tags.
        Handles ItemList, Article, BlogPosting, NewsArticle, @graph, etc.

        Args:
            html: HTML content
            base_url: Base URL for resolving relative links

        Returns:
            Set of article URLs
        """
        import json

        urls: set[str] = set()

        try:
            from bs4 import BeautifulSoup

            soup = BeautifulSoup(html, "html.parser")

            for script in soup.find_all("script", type="application/ld+json"):
                if not script.string:
                    continue

                try:
                    data = json.loads(script.string)
                except json.JSONDecodeError:
                    continue

                # Handle both list and single object
                items: list = data if isinstance(data, list) else [data]

                for item in items:
                    if isinstance(item, dict):
                        extracted = self._extract_urls_from_ld_item(item, base_url)
                        urls.update(extracted)

        except Exception as e:
            self._logger.debug(f"Error extracting links from JSON-LD: {e}")

        return urls

    def _extract_urls_from_ld_item(self, item: dict, base_url: str) -> set[str]:
        """
        Recursively extract URLs from a single JSON-LD item.

        Supported patterns:
        - ItemList / itemListElement[].url
        - Article / BlogPosting / NewsArticle → mainEntityOfPage / url
        - @graph array (recursive)

        Args:
            item: Parsed JSON-LD dictionary
            base_url: Base URL for resolving relative links

        Returns:
            Set of article URLs
        """
        urls: set[str] = set()
        item_type: str = item.get("@type", "") or ""

        # --- @graph 递归 (必须在 @type 检查之前, 处理无 @type 的 @graph 包装器) ---
        graph = item.get("@graph", [])
        if isinstance(graph, list) and graph:
            for sub in graph:
                if isinstance(sub, dict):
                    urls.update(self._extract_urls_from_ld_item(sub, base_url))
            return urls

        if not item_type:
            return urls

        # --- ItemList ---
        if "ItemList" in item_type or item_type.endswith("ItemList"):
            elements = item.get("itemListElement", [])
            if isinstance(elements, list):
                for elem in elements:
                    if isinstance(elem, dict):
                        url = elem.get("url")
                        if url and isinstance(url, str):
                            urls.add(self._normalize_url(urljoin(base_url, url)))
            # ItemList 不继续递归 (其元素不含子图)
            return urls

        # --- 单文章类型 ---
        article_types = {
            "Article", "NewsArticle", "BlogPosting", "TechArticle",
            "ScholarlyArticle", "Report", "WebPage",
        }
        if item_type in article_types:
            # mainEntityOfPage (对象形式)
            meop = item.get("mainEntityOfPage")
            if isinstance(meop, dict):
                url = meop.get("@id") or meop.get("url")
                if url and isinstance(url, str):
                    urls.add(self._normalize_url(urljoin(base_url, url)))
            elif isinstance(meop, str):
                urls.add(self._normalize_url(urljoin(base_url, meop)))

            # 直接 url 字段
            url = item.get("url")
            if url and isinstance(url, str):
                urls.add(self._normalize_url(urljoin(base_url, url)))

            return urls

        return urls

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

            # Strategy 2 (Phase 3A): path depth + 末段形态启发式
            # 适配中文 list 页里的 article 链接 (bim.szu/tsinghua-cre/ugreen 等):
            #   info/1034/1583.htm, digitalDetail/312.html
            #   slug 形式: /etrit-demaj/ 等
            path = parsed_url.path.strip("/")
            segments = [s for s in path.split("/") if s]
            if len(segments) >= 2:
                last = segments[-1]
                # 末段含数字 ID + html/php 扩展名
                if re.search(r"^[^/]*\d{2,}[^/]*\.(html?|shtml?|php|aspx?)$", last, re.I):
                    return True
                # 末段是 slug (英文-英文, 长度 >= 6)
                if re.search(r"^[a-z0-9]+(-[a-z0-9]+)+$", last, re.I) and len(last) >= 6:
                    return True
                # 末段纯数字 ID (>= 3 位), 如 /digitalDetail/1649, /info/1034
                if re.search(r"^\d{3,}$", last):
                    return True
                # 省级政府站通用 CMS 形态: 末段 index.shtml + 上一段是文章 ID
                #   北京住建委 /bjjs/xxgk/zcwj2024/gfxwj40/xxyx/744055110/index.shtml
                # 末段本身没有数字（index.shtml），必须看倒数第二段。
                if (
                    re.fullmatch(r"index\.s?html?", last, re.I)
                    and re.fullmatch(r"\d{4,}", segments[-2])
                ):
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
        use_playwright: bool = False,
    ) -> list[ArticleData]:
        """
        Process multiple article links with concurrency control.

        Args:
            links: List of article URLs
            source: Source instance
            use_playwright: Whether to use Playwright for fetching articles

        Returns:
            List of ArticleData objects
        """
        articles = []
        semaphore = asyncio.Semaphore(self.MAX_CONCURRENT_REQUESTS)

        async def process_with_limit(link: str) -> ArticleData | None:
            """Process single link with semaphore."""
            async with semaphore:
                # P0 #6: Use Crawl-Delay from robots.txt (with REQUEST_DELAY as default)
                delay = await self.robots_checker.get_crawl_delay(
                    link, default=self.REQUEST_DELAY
                )
                await asyncio.sleep(delay)
                return await self.process_article_link(
                    link, source, use_playwright=use_playwright
                )

        # Process all links concurrently
        tasks = [process_with_limit(link) for link in links]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        # Collect successful results
        # gather(return_exceptions=True) 会把 BaseException（含 CancelledError）
        # 原样放进结果；只判 Exception 会漏掉 CancelledError，导致异常对象
        # 因真值判断通过被 append 进 articles。按 BaseException 判别才与
        # gather 语义一致。
        for result in results:
            if isinstance(result, BaseException):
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
            if use_playwright:
                await self._ensure_browser()
            if use_playwright and self._browser_context:
                html = await self.fetch_page(url)
            else:
                html = await self.fetch_page_http(url)

            if not html:
                self._logger.debug(f"No HTML fetched for {url}")
                return None

            # Parse article content
            article = await self.article_parser.parse(url, html)

            # 正文页解析不出日期时，用列表页上的日期兜底。
            # 中文政府站的发布日期只在列表页出现（实测 published_at 全空）。
            if article is not None and article.published_at is None:
                hint = self._link_dates.get(self._normalize_url(url))
                if hint is not None:
                    article.published_at = hint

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
                use_playwright=self._use_playwright(source),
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
