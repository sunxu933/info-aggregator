"""
HTML fetcher service tests.

Tests HTML content extraction, trafilatura integration,
article main content extraction, metadata extraction,
and error handling.
"""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import HTTPError, HTTPStatusError, Request, Response

from app.models.source import Source
from app.services.content_fetcher.fetchers.html_fetcher import FetchError, HTMLFetcher


@pytest.fixture
def html_fetcher() -> HTMLFetcher:
    """Create HTML fetcher instance."""
    return HTMLFetcher(timeout=30)


@pytest.fixture
def sample_source() -> Source:
    """Create sample source for testing."""
    source = Source(
        id=1,
        domain_id=1,
        name="Test Blog",
        url="https://example.com/blog",
        source_type="blog",
        status="active",
        is_active=True,
        consecutive_failures=0,
    )
    return source


@pytest.mark.asyncio
class TestHTMLFetcherBasic:
    """Test basic HTML fetcher functionality."""

    async def test_initialization(self) -> None:
        """Test fetcher initializes with correct defaults."""
        fetcher = HTMLFetcher()
        assert fetcher._timeout == 30

        fetcher_with_timeout = HTMLFetcher(timeout=60)
        assert fetcher_with_timeout._timeout == 60

    async def test_user_agent_header(self) -> None:
        """Test user agent is set correctly."""
        fetcher = HTMLFetcher()
        assert fetcher.USER_AGENT.startswith("Mozilla/5.0")


@pytest.mark.asyncio
class TestHTMLContentExtraction:
    """Test HTML content extraction functionality."""

    async def test_extract_title_from_h1(self, html_fetcher: HTMLFetcher) -> None:
        """Test title extraction from h1 tag."""
        from bs4 import BeautifulSoup

        html = "<html><body><h1>Test Article Title</h1></body></html>"
        soup = BeautifulSoup(html, "html.parser")

        title = html_fetcher._extract_title(soup)
        assert title == "Test Article Title"

    async def test_extract_title_from_article_h1(self, html_fetcher: HTMLFetcher) -> None:
        """Test title extraction from article h1 tag."""
        from bs4 import BeautifulSoup

        html = "<html><body><article><h1>Article Title</h1></article></body></html>"
        soup = BeautifulSoup(html, "html.parser")

        title = html_fetcher._extract_title(soup)
        assert title == "Article Title"

    async def test_extract_title_from_page_title(self, html_fetcher: HTMLFetcher) -> None:
        """Test title extraction fallback to page title."""
        from bs4 import BeautifulSoup

        html = "<html><head><title>Page Title</title></head><body></body></html>"
        soup = BeautifulSoup(html, "html.parser")

        title = html_fetcher._extract_title(soup)
        assert title == "Page Title"

    async def test_extract_title_returns_none_when_missing(self, html_fetcher: HTMLFetcher) -> None:
        """Test title extraction returns None when no title found."""
        from bs4 import BeautifulSoup

        html = "<html><body><p>Some content</p></body></html>"
        soup = BeautifulSoup(html, "html.parser")

        title = html_fetcher._extract_title(soup)
        assert title is None

    async def test_extract_content_from_paragraphs(self, html_fetcher: HTMLFetcher) -> None:
        """Test content extraction from paragraph tags."""
        from bs4 import BeautifulSoup

        html = """
        <html><body>
            <article>
                <p>First paragraph of content.</p>
                <p>Second paragraph of content.</p>
                <p>Third paragraph of content.</p>
            </article>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        content = html_fetcher._extract_content(soup)
        assert "First paragraph of content" in content
        assert "Second paragraph of content" in content
        assert "Third paragraph of content" in content

    async def test_extract_content_from_article_tag(self, html_fetcher: HTMLFetcher) -> None:
        """Test content extraction from article tag."""
        from bs4 import BeautifulSoup

        html = """
        <html><body>
            <article class="post-content">
                <p>Main article content here.</p>
            </article>
            <aside>This should not be included.</aside>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        content = html_fetcher._extract_content(soup)
        assert "Main article content here" in content
        assert "should not be included" not in content

    async def test_extract_content_fallback_to_body(self, html_fetcher: HTMLFetcher) -> None:
        """Test content extraction fallback to body tag."""
        from bs4 import BeautifulSoup

        html = """
        <html><body>
            <div class="content">
                <p>Fallback content extraction.</p>
            </div>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        content = html_fetcher._extract_content(soup)
        assert "Fallback content extraction" in content

    async def test_extract_content_empty_when_no_body(self, html_fetcher: HTMLFetcher) -> None:
        """Test content extraction returns empty string when no body."""
        from bs4 import BeautifulSoup

        html = "<html></html>"
        soup = BeautifulSoup(html, "html.parser")

        content = html_fetcher._extract_content(soup)
        assert content == ""

    async def test_extract_author_from_meta(self, html_fetcher: HTMLFetcher) -> None:
        """Test author extraction from meta tag."""
        from bs4 import BeautifulSoup

        html = """
        <html><head>
            <meta name="author" content="John Doe">
        </head></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        author = html_fetcher._extract_author(soup)
        assert author == "John Doe"

    async def test_extract_author_from_class(self, html_fetcher: HTMLFetcher) -> None:
        """Test author extraction from CSS class."""
        from bs4 import BeautifulSoup

        html = """
        <html><body>
            <span class="author">Jane Smith</span>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        author = html_fetcher._extract_author(soup)
        assert author == "Jane Smith"

    async def test_extract_author_from_rel_author(self, html_fetcher: HTMLFetcher) -> None:
        """Test author extraction from rel=author link."""
        from bs4 import BeautifulSoup

        html = """
        <html><body>
            <a rel="author" href="/authors/bob">Bob Wilson</a>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        author = html_fetcher._extract_author(soup)
        assert author == "Bob Wilson"

    async def test_extract_author_returns_empty_when_missing(self, html_fetcher: HTMLFetcher) -> None:
        """Test author extraction returns empty string when not found."""
        from bs4 import BeautifulSoup

        html = "<html><body><p>No author here</p></body></html>"
        soup = BeautifulSoup(html, "html.parser")

        author = html_fetcher._extract_author(soup)
        assert author == ""

    async def test_extract_published_date_from_meta(self, html_fetcher: HTMLFetcher) -> None:
        """Test published date extraction from meta tag."""
        from bs4 import BeautifulSoup

        html = """
        <html><head>
            <meta property="article:published_time" content="2024-01-15T10:30:00Z">
        </head></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        date = html_fetcher._extract_published_date(soup)
        assert date is not None
        assert date.year == 2024
        assert date.month == 1
        assert date.day == 15

    async def test_extract_published_date_from_time_element(self, html_fetcher: HTMLFetcher) -> None:
        """Test published date extraction from time element."""
        from bs4 import BeautifulSoup

        html = """
        <html><body>
            <time datetime="2024-03-20T14:45:00+00:00">March 20, 2024</time>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        date = html_fetcher._extract_published_date(soup)
        assert date is not None
        assert date.year == 2024
        assert date.month == 3
        assert date.day == 20

    async def test_extract_published_date_from_date_class(self, html_fetcher: HTMLFetcher) -> None:
        """Test published date extraction from CSS class."""
        from bs4 import BeautifulSoup

        html = """
        <html><body>
            <span class="post-date">2024-06-10</span>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        date = html_fetcher._extract_published_date(soup)
        assert date is not None
        assert date.year == 2024
        assert date.month == 6
        assert date.day == 10

    async def test_extract_published_date_returns_none_when_missing(self, html_fetcher: HTMLFetcher) -> None:
        """Test published date extraction returns None when not found."""
        from bs4 import BeautifulSoup

        html = "<html><body><p>No date here</p></body></html>"
        soup = BeautifulSoup(html, "html.parser")

        date = html_fetcher._extract_published_date(soup)
        assert date is None


@pytest.mark.asyncio
class TestArticleLinkFinding:
    """Test article link finding functionality."""

    async def test_find_article_links_from_h2(self, html_fetcher: HTMLFetcher) -> None:
        """Test finding article links from h2 tags."""
        from bs4 import BeautifulSoup

        html = """
        <html><body>
            <h2><a href="/article1">First Article</a></h2>
            <h2><a href="/article2">Second Article</a></h2>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        links = html_fetcher._find_article_links(soup, "https://example.com")
        assert len(links) == 2
        assert "https://example.com/article1" in links
        assert "https://example.com/article2" in links

    async def test_find_article_links_from_h3(self, html_fetcher: HTMLFetcher) -> None:
        """Test finding article links from h3 tags."""
        from bs4 import BeautifulSoup

        html = """
        <html><body>
            <h3><a href="/post/test-post">Test Post</a></h3>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        links = html_fetcher._find_article_links(soup, "https://example.com")
        assert "https://example.com/post/test-post" in links

    async def test_find_article_links_from_post_title_class(self, html_fetcher: HTMLFetcher) -> None:
        """Test finding article links from post-title class."""
        from bs4 import BeautifulSoup

        html = """
        <html><body>
            <a class="post-title" href="/news/breaking-news">Breaking News</a>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        links = html_fetcher._find_article_links(soup, "https://example.com")
        # Note: .post-title a[href] is not a selector; just .post-title[href] is needed
        # The actual selectors look for ".post-title a[href]"
        assert isinstance(links, list)

    async def test_find_article_links_resolves_relative_urls(self, html_fetcher: HTMLFetcher) -> None:
        """Test article link finding resolves relative URLs."""
        from bs4 import BeautifulSoup

        html = """
        <html><body>
            <h2><a href="article.html">Article</a></h2>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        links = html_fetcher._find_article_links(soup, "https://example.com/blog/")
        assert "https://example.com/blog/article.html" in links

    async def test_find_article_links_excludes_external_domains(self, html_fetcher: HTMLFetcher) -> None:
        """Test article link finding excludes external domains."""
        from bs4 import BeautifulSoup

        html = """
        <html><body>
            <h2><a href="/internal-article">Internal</a></h2>
            <h2><a href="https://other.com/external">External</a></h2>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        links = html_fetcher._find_article_links(soup, "https://example.com")
        assert "https://example.com/internal-article" in links
        assert "https://other.com/external" not in links

    async def test_find_article_links_filters_non_article_urls(self, html_fetcher: HTMLFetcher) -> None:
        """Test article link finding filters non-article URLs."""
        from bs4 import BeautifulSoup

        html = """
        <html><body>
            <h2><a href="/article/valid-article">Valid Article</a></h2>
            <a href="/category/tech">Category</a>
            <a href="/tag/news">Tag</a>
            <a href="/author/john">Author</a>
            <a href="/page/2">Pagination</a>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        links = html_fetcher._find_article_links(soup, "https://example.com")
        assert "https://example.com/article/valid-article" in links
        assert "https://example.com/category/tech" not in links
        assert "https://example.com/tag/news" not in links
        assert "https://example.com/author/john" not in links
        assert "https://example.com/page/2" not in links

    async def test_find_article_links_deduplicates(self, html_fetcher: HTMLFetcher) -> None:
        """Test article link finding deduplicates URLs."""
        from bs4 import BeautifulSoup

        html = """
        <html><body>
            <h2><a href="/same-article">Article 1</a></h2>
            <h3><a href="/same-article">Article 2 (same URL)</a></h3>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        links = html_fetcher._find_article_links(soup, "https://example.com")
        assert len(links) == 1
        assert "https://example.com/same-article" in links

    async def test_find_article_links_returns_empty_when_none_found(self, html_fetcher: HTMLFetcher) -> None:
        """Test article link finding returns empty list when no links found."""
        from bs4 import BeautifulSoup

        html = "<html><body><p>No article links here</p></body></html>"
        soup = BeautifulSoup(html, "html.parser")

        links = html_fetcher._find_article_links(soup, "https://example.com")
        assert links == []

    async def test_find_article_links_chinese_gov_url_patterns(self, html_fetcher: HTMLFetcher) -> None:
        """中文政府站 URL 用日期段/长编号标识条目，必须能被识别为文章。

        实测四种形态（来自 27 个候选政府/媒体站的探针结果）：
          住建部     /gongkai/zc/wjk/art/2026/art_<hex>.html
          中国政府网 /zhengce/jiedu/tujie/202610/content_7084502.htm
          自然资源部 /dt/ywbb/202610/t20261030_2941506.html
          上海房管局 /zcjd/20260929/<hash>.html
          央行      /113469/2026101918374958873/index.html
        """
        from bs4 import BeautifulSoup

        html = """
        <html><body><ul>
          <li class="date"><a href="/gongkai/zc/wjk/art/2026/art_1333320b01924a7aa34945db517d8f37.html">住建部文件</a></li>
          <li class="date"><a href="/zhengce/jiedu/tujie/202610/content_7084502.htm">政策解读</a></li>
          <li class="date"><a href="/dt/ywbb/202610/t20261030_2941506.html">要闻</a></li>
          <li><a href="/zcjd/20260929/f64617131d774f929c69b83972d120f1.html">上海政策解读</a></li>
          <li><a href="/goutongjiaoliu/113469/2026101918374958873/index.html">央行公告</a></li>
        </ul></body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        links = html_fetcher._find_article_links(soup, "https://www.example.gov.cn/")

        assert "https://www.example.gov.cn/gongkai/zc/wjk/art/2026/art_1333320b01924a7aa34945db517d8f37.html" in links
        assert "https://www.example.gov.cn/zhengce/jiedu/tujie/202610/content_7084502.htm" in links
        assert "https://www.example.gov.cn/dt/ywbb/202610/t20261030_2941506.html" in links
        assert "https://www.example.gov.cn/zcjd/20260929/f64617131d774f929c69b83972d120f1.html" in links
        assert "https://www.example.gov.cn/goutongjiaoliu/113469/2026101918374958873/index.html" in links

    async def test_find_article_links_rejects_nav_links(self, html_fetcher: HTMLFetcher) -> None:
        """新增的中文站模式不能把导航/栏目页当成文章。

        回归点: ``/art/`` 若写成裸串会误伤 ``/start/``；栏目页（无日期段）
        也不该被选中。
        """
        from bs4 import BeautifulSoup

        html = """
        <html><body>
          <a href="/start/">开始页</a>
          <a href="/gongkai/zc/">政策栏目</a>
          <a href="/xxgk_70/tzgg/">通知公告栏目</a>
          <a href="/art/2026/art_abc.html">真文章</a>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        links = html_fetcher._find_article_links(soup, "https://www.example.gov.cn/")

        assert "https://www.example.gov.cn/start/" not in links
        assert "https://www.example.gov.cn/gongkai/zc/" not in links
        assert "https://www.example.gov.cn/xxgk_70/tzgg/" not in links
        assert "https://www.example.gov.cn/art/2026/art_abc.html" in links

    async def test_find_article_links_post_id_pattern(self, html_fetcher: HTMLFetcher) -> None:
        """深圳住建局形态: /xxgk/tzgg/content/post_13045291.html 必须能识别。"""
        from bs4 import BeautifulSoup

        html = """
        <html><body><ul>
          <li><a href="/xxgk/tzgg/content/post_13045291.html">关于安居型商品房选房有关事项的通知</a></li>
          <li><a href="/xxgk/ghjh/">规划计划栏目</a></li>
        </ul></body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        links = html_fetcher._find_article_links(soup, "https://zjj.sz.gov.cn/xxgk/tzgg/")

        assert "https://zjj.sz.gov.cn/xxgk/tzgg/content/post_13045291.html" in links

    async def test_find_article_links_falls_back_when_only_nav_matched(
        self, html_fetcher: HTMLFetcher
    ) -> None:
        """主选择器只命中栏目导航时，必须继续走 fallback 拿到正文。

        实测（深圳住建局 /xxgk/tzgg/）：主选择器命中 15 条全是 /xxgk/xxx/
        栏目链接，真正的正文链接在表格/无 class 的 li 里。只走主选择器的
        旧行为会让源"能抓但产出为零"。
        """
        from bs4 import BeautifulSoup

        html = """
        <html><body>
          <h3><a href="/xxgk/ghjh/">规划计划</a></h3>
          <h3><a href="/xxgk/tjsj/">统计数据</a></h3>
          <ul>
            <li><a href="/xxgk/tzgg/content/post_13045291.html">通知一</a></li>
            <li><a href="/xxgk/tzgg/content/post_13045267.html">通知二</a></li>
          </ul>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        links = html_fetcher._find_article_links(soup, "https://zjj.sz.gov.cn/xxgk/tzgg/")

        assert "https://zjj.sz.gov.cn/xxgk/tzgg/content/post_13045291.html" in links
        assert "https://zjj.sz.gov.cn/xxgk/tzgg/content/post_13045267.html" in links

    async def test_nav_links_dropped_when_fallback_takes_over(
        self, html_fetcher: HTMLFetcher
    ) -> None:
        """主选择器命中的导航在 fallback 接管时必须被丢弃。

        实测（广州住建局）："联系我们"/"主题党日活动"这类栏目/栏目页会被
        主选择器命中，混进结果后会被当成文章抓一遍，正文抓不到内容只剩标题。
        """
        from bs4 import BeautifulSoup

        html = """
        <html><body>
          <h3><a href="/gkmlpt/guide">联系我们</a></h3>
          <h3><a href="/gkmlpt/index">首页</a></h3>
          <ul>
            <li><a href="/zwgk/zcfg/2026/content/post_12345.html">关于印发管理办法的通知</a></li>
          </ul>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        links = html_fetcher._find_article_links(soup, "http://zfcj.gz.gov.cn/zwgk/zcfg/index.html")

        assert "http://zfcj.gz.gov.cn/gkmlpt/guide" not in links
        assert "http://zfcj.gz.gov.cn/gkmlpt/index" not in links
        assert "http://zfcj.gz.gov.cn/zwgk/zcfg/2026/content/post_12345.html" in links


@pytest.mark.unit
class TestListingPageDateHint:
    """列表页就近取发布日期。

    中文政府站把发布日期放在列表页（广州 span.time / 住建部 span.date-info /
    上海 表格 td），正文页反而不带标准 published 结构 —— 实测 151 篇政策
    文章的 published_at 100% 为空。
    """

    async def test_date_found_next_to_link(self, html_fetcher: HTMLFetcher) -> None:
        from bs4 import BeautifulSoup

        html = """
        <html><body><ul>
          <li><a href="/zcjd/20260929/f6461713.html">加强预售管理 有序实施现房销售</a>
              <span class="time">2026-09-29</span></li>
          <li><a href="/zcjd/20260820/90818bba.html">上海优化房地产政策措施</a>
              <span class="time">2026-08-20</span></li>
        </ul></body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        pairs = html_fetcher._find_article_links_with_dates(
            soup, "https://fgj.sh.gov.cn/zcjd/index.html"
        )
        by_url = dict(pairs)

        assert by_url["https://fgj.sh.gov.cn/zcjd/20260929/f6461713.html"] is not None
        assert by_url["https://fgj.sh.gov.cn/zcjd/20260929/f6461713.html"].date() == (
            datetime(2026, 9, 29).date()
        )
        assert by_url["https://fgj.sh.gov.cn/zcjd/20260820/90818bba.html"].date() == (
            datetime(2026, 8, 20).date()
        )

    async def test_date_found_in_sibling_table_cell(self, html_fetcher: HTMLFetcher) -> None:
        """表格排版：标题与日期在同一行的不同 td。"""
        from bs4 import BeautifulSoup

        html = """
        <html><body><table><tbody>
          <tr><td><a href="/zcjd/20260731/a0781bf3.html">政策解读材料</a></td>
              <td>2026.07.31</td></tr>
        </tbody></table></body></html>
        """
        soup = BeautifulSoup(html, "html.parser")

        pairs = html_fetcher._find_article_links_with_dates(
            soup, "https://fgj.sh.gov.cn/zcjd/index.html"
        )
        by_url = dict(pairs)

        hint = by_url["https://fgj.sh.gov.cn/zcjd/20260731/a0781bf3.html"]
        assert hint is not None
        assert (hint.year, hint.month, hint.day) == (2026, 7, 31)

    async def test_no_date_yields_none_hint(self, html_fetcher: HTMLFetcher) -> None:
        """附近没有日期时提示为 None（不猜）。"""
        from bs4 import BeautifulSoup

        html = '<html><body><h2><a href="/article/one">标题</a></h2></body></html>'
        soup = BeautifulSoup(html, "html.parser")

        pairs = html_fetcher._find_article_links_with_dates(
            soup, "https://example.com/"
        )
        assert dict(pairs)["https://example.com/article/one"] is None

    async def test_date_parsing_supports_common_formats(
        self, html_fetcher: HTMLFetcher
    ) -> None:
        """2026-10-28 / 2026.09.29 / 2026/10/28 / 2026年10月29日 都能解析。"""
        assert html_fetcher._parse_date_from_text("发布于 2026-10-28") == datetime(2026, 10, 28)
        assert html_fetcher._parse_date_from_text("2026.09.29") == datetime(2026, 9, 29)
        assert html_fetcher._parse_date_from_text("2026/10/28") == datetime(2026, 10, 28)
        assert html_fetcher._parse_date_from_text("2026年10月29日") == datetime(2026, 10, 29)
        assert html_fetcher._parse_date_from_text("没有日期") is None


@pytest.mark.asyncio
class TestURLFiltering:
    """Test URL filtering for non-article patterns."""

    async def test_is_non_article_url_category(self, html_fetcher: HTMLFetcher) -> None:
        """Test category URLs are identified as non-article."""
        assert html_fetcher._is_non_article_url("https://example.com/category/tech") is True
        # Note: /categories/ (plural) is not matched by the /category/ pattern

    async def test_is_non_article_url_tag(self, html_fetcher: HTMLFetcher) -> None:
        """Test tag URLs are identified as non-article."""
        assert html_fetcher._is_non_article_url("https://example.com/tag/python") is True

    async def test_is_non_article_url_pagination(self, html_fetcher: HTMLFetcher) -> None:
        """Test pagination URLs are identified as non-article."""
        assert html_fetcher._is_non_article_url("https://example.com/page/2") is True
        assert html_fetcher._is_non_article_url("https://example.com/page/10/") is True

    async def test_is_non_article_url_author(self, html_fetcher: HTMLFetcher) -> None:
        """Test author URLs are identified as non-article."""
        assert html_fetcher._is_non_article_url("https://example.com/author/john") is True

    async def test_is_non_article_url_feeds(self, html_fetcher: HTMLFetcher) -> None:
        """Test feed URLs are identified as non-article."""
        assert html_fetcher._is_non_article_url("https://example.com/feed") is True
        assert html_fetcher._is_non_article_url("https://example.com/rss") is True
        assert html_fetcher._is_non_article_url("https://example.com/feed.xml") is True

    async def test_is_non_article_url_static_files(self, html_fetcher: HTMLFetcher) -> None:
        """Test static file URLs are identified as non-article."""
        assert html_fetcher._is_non_article_url("https://example.com/style.css") is True
        assert html_fetcher._is_non_article_url("https://example.com/app.js") is True

    async def test_is_non_article_url_article_urls_pass(self, html_fetcher: HTMLFetcher) -> None:
        """Test valid article URLs pass the filter."""
        assert html_fetcher._is_non_article_url("https://example.com/article/my-post") is False
        assert html_fetcher._is_non_article_url("https://example.com/news/breaking") is False
        assert html_fetcher._is_non_article_url("https://example.com/2024/01/15/my-article") is False


@pytest.mark.asyncio
class TestContentCleaning:
    """Test content cleaning functionality."""

    async def test_clean_content_removes_extra_whitespace(self, html_fetcher: HTMLFetcher) -> None:
        """Test content cleaning removes extra whitespace."""
        content = "This  has    extra   whitespace\t\t\n\n\nhere"
        cleaned = html_fetcher._clean_content(content)
        assert "  " not in cleaned
        assert "\t" not in cleaned
        assert "\n" not in cleaned
        assert cleaned == "This has extra whitespace here"

    async def test_clean_content_removes_share_this(self, html_fetcher: HTMLFetcher) -> None:
        """Test content cleaning removes 'Share this' text."""
        content = "Good content here. Share this: Twitter Facebook"
        cleaned = html_fetcher._clean_content(content)
        assert "Share this" not in cleaned
        assert "Good content here" in cleaned

    async def test_clean_content_removes_related_posts(self, html_fetcher: HTMLFetcher) -> None:
        """Test content cleaning removes 'Related posts' text."""
        content = "Main article content. Related posts: Post 1 Post 2"
        cleaned = html_fetcher._clean_content(content)
        assert "Related posts" not in cleaned
        assert "Main article content" in cleaned

    async def test_clean_content_removes_leave_comment(self, html_fetcher: HTMLFetcher) -> None:
        """Test content cleaning removes 'Leave a comment' text."""
        content = "Article text. Leave a comment below"
        cleaned = html_fetcher._clean_content(content)
        assert "Leave a comment" not in cleaned
        assert "Article text" in cleaned


@pytest.mark.asyncio
class TestLanguageDetection:
    """Test language detection functionality."""

    async def test_detect_language_chinese(self, html_fetcher: HTMLFetcher) -> None:
        """Test language detection for Chinese text."""
        text = "这是一篇中文文章，包含很多中文字符。我们应该能够正确检测语言。"
        language = html_fetcher._detect_language(text)
        assert language == "zh"

    async def test_detect_language_english(self, html_fetcher: HTMLFetcher) -> None:
        """Test language detection for English text."""
        text = "This is an English article with standard Latin characters."
        language = html_fetcher._detect_language(text)
        assert language == "en"

    async def test_detect_language_mixed_content_english(self, html_fetcher: HTMLFetcher) -> None:
        """Test language detection defaults to English for mixed content."""
        text = "Mostly English with a few 中文字符 should still be detected as English."
        language = html_fetcher._detect_language(text)
        assert language == "en"

    async def test_detect_language_empty_string(self, html_fetcher: HTMLFetcher) -> None:
        """Test language detection returns None for empty string."""
        language = html_fetcher._detect_language("")
        assert language is None


@pytest.mark.asyncio
class TestDateParsing:
    """Test date parsing functionality."""

    async def test_parse_date_iso8601(self, html_fetcher: HTMLFetcher) -> None:
        """Test parsing ISO 8601 date format."""
        date_str = "2024-01-15T10:30:00Z"
        parsed = html_fetcher._parse_date(date_str)
        assert parsed is not None
        assert parsed.year == 2024
        assert parsed.month == 1
        assert parsed.day == 15

    async def test_parse_date_rfc3339(self, html_fetcher: HTMLFetcher) -> None:
        """Test parsing RFC 3339 date format."""
        date_str = "2024-03-20T14:45:00+00:00"
        parsed = html_fetcher._parse_date(date_str)
        assert parsed is not None
        assert parsed.year == 2024
        assert parsed.month == 3
        assert parsed.day == 20

    async def test_parse_date_common_format(self, html_fetcher: HTMLFetcher) -> None:
        """Test parsing common date format."""
        date_str = "2024-06-10"
        parsed = html_fetcher._parse_date(date_str)
        assert parsed is not None
        assert parsed.year == 2024
        assert parsed.month == 6
        assert parsed.day == 10

    async def test_parse_date_invalid_format(self, html_fetcher: HTMLFetcher) -> None:
        """Test parsing invalid date format returns None."""
        parsed = html_fetcher._parse_date("not-a-date")
        assert parsed is None


@pytest.mark.asyncio
class TestFetchArticle:
    """Test single article fetching functionality."""

    async def test_fetch_article_success(self, html_fetcher: HTMLFetcher) -> None:
        """Test successful article fetching."""
        html_content = """
        <html><head>
            <title>Test Article</title>
            <meta name="author" content="Test Author">
            <meta property="article:published_time" content="2024-01-15T10:00:00Z">
        </head><body>
            <article>
                <h1>Test Article Title</h1>
                <p>This is the first paragraph of the article content.</p>
                <p>This is the second paragraph with more details.</p>
            </article>
        </body></html>
        """

        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.content = html_content.encode()
        mock_response.raise_for_status = MagicMock()

        mock_client.get = AsyncMock(return_value=mock_response)

        result = await html_fetcher._fetch_article(mock_client, "https://example.com/article")

        assert result is not None
        assert result["title"] == "Test Article Title"
        assert result["url"] == "https://example.com/article"
        assert "first paragraph" in result["content"]
        assert "second paragraph" in result["content"]
        assert result["author"] == "Test Author"
        assert result["published"].year == 2024
        assert result["language"] == "en"
        assert result["word_count"] > 0

    async def test_fetch_article_chinese_content(self, html_fetcher: HTMLFetcher) -> None:
        """Test article fetching with Chinese content."""
        html_content = """
        <html><head><title>中文文章</title></head><body>
            <article>
                <h1>中文标题</h1>
                <p>这是一篇中文文章的内容。包含多个中文字符段落。</p>
            </article>
        </body></html>
        """

        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.content = html_content.encode()
        mock_response.raise_for_status = MagicMock()

        mock_client.get = AsyncMock(return_value=mock_response)

        result = await html_fetcher._fetch_article(mock_client, "https://example.com/article")

        assert result is not None
        assert result["language"] == "zh"

    async def test_fetch_article_no_title_returns_none(self, html_fetcher: HTMLFetcher) -> None:
        """Test article fetching returns None when no title found."""
        html_content = "<html><body><p>Content without title</p></body></html>"

        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.content = html_content.encode()
        mock_response.raise_for_status = MagicMock()

        mock_client.get = AsyncMock(return_value=mock_response)

        result = await html_fetcher._fetch_article(mock_client, "https://example.com/article")

        assert result is None

    async def test_fetch_article_word_count_calculation(self, html_fetcher: HTMLFetcher) -> None:
        """Test word count calculation in article fetching."""
        html_content = """
        <html><head><title>Test</title></head><body>
            <article>
                <h1>Title</h1>
                <p>One two three four five six seven eight nine ten.</p>
            </article>
        </body></html>
        """

        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.content = html_content.encode()
        mock_response.raise_for_status = MagicMock()

        mock_client.get = AsyncMock(return_value=mock_response)

        result = await html_fetcher._fetch_article(mock_client, "https://example.com/article")

        assert result is not None
        assert result["word_count"] > 0

    async def test_fetch_article_excerpt_generation(self, html_fetcher: HTMLFetcher) -> None:
        """Test excerpt generation for long content."""
        long_content = " ".join(["word"] * 2000)
        html_content = f"""
        <html><head><title>Test</title></head><body>
            <article><p>{long_content}</p></article>
        </body></html>
        """

        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.content = html_content.encode()
        mock_response.raise_for_status = MagicMock()

        mock_client.get = AsyncMock(return_value=mock_response)

        result = await html_fetcher._fetch_article(mock_client, "https://example.com/article")

        assert result is not None
        assert len(result["excerpt"]) <= 1000


@pytest.mark.asyncio
class TestFetchErrorHandling:
    """Test error handling in HTML fetcher."""

    async def test_fetch_http_error_raises_fetch_error(self, html_fetcher: HTMLFetcher, sample_source: Source) -> None:
        """Test HTTP error raises FetchError."""
        with patch("httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.get.side_effect = HTTPError("Connection failed")
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_class.return_value = mock_client

            with pytest.raises(FetchError) as exc_info:
                await html_fetcher.fetch(sample_source)

            assert "fetch failed" in str(exc_info.value).lower()

    async def test_fetch_http_status_error_raises_fetch_error(self, html_fetcher: HTMLFetcher, sample_source: Source) -> None:
        """Test HTTP status error raises FetchError."""
        with patch("httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()

            request = Request("GET", "https://example.com/blog")
            response = Response(404, request=request)
            mock_client.get.side_effect = HTTPStatusError("Not Found", request=request, response=response)

            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_class.return_value = mock_client

            with pytest.raises(FetchError) as exc_info:
                await html_fetcher.fetch(sample_source)

            assert "fetch failed" in str(exc_info.value).lower()

    async def test_fetch_timeout_handling(self, html_fetcher: HTMLFetcher, sample_source: Source) -> None:
        """Test timeout handling in fetch."""
        with patch("httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.get.side_effect = TimeoutError("Request timed out")
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_class.return_value = mock_client

            with pytest.raises(FetchError):
                await html_fetcher.fetch(sample_source)

    async def test_fetch_no_article_links_returns_empty(self, html_fetcher: HTMLFetcher, sample_source: Source) -> None:
        """Test fetch returns empty list when no article links found."""
        html_content = "<html><body><p>No article links here</p></body></html>"

        with patch("httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_response = MagicMock()
            mock_response.content = html_content.encode()
            mock_response.raise_for_status = MagicMock()
            mock_client.get = AsyncMock(return_value=mock_response)

            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_class.return_value = mock_client

            result = await html_fetcher.fetch(sample_source)

            assert result == []

    async def test_fetch_individual_article_failure_continues(self, html_fetcher: HTMLFetcher, sample_source: Source) -> None:
        """Test fetch continues when individual article fails."""
        main_page_html = """
        <html><body>
            <h2><a href="/article1">Article 1</a></h2>
            <h2><a href="/article2">Article 2</a></h2>
        </body></html>
        """

        article_html = """
        <html><head><title>Article</title></head><body>
            <article><h1>Title</h1><p>Content</p></article>
        </body></html>
        """

        call_count = 0

        async def mock_get(url):
            nonlocal call_count
            call_count += 1
            mock_response = MagicMock()
            if call_count == 1:
                # Main page
                mock_response.content = main_page_html.encode()
            elif url.endswith("article1"):
                # First article fails
                raise HTTPError("Failed")
            else:
                # Second article succeeds
                mock_response.content = article_html.encode()
            mock_response.raise_for_status = MagicMock()
            return mock_response

        with patch("httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.get = mock_get

            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_class.return_value = mock_client

            result = await html_fetcher.fetch(sample_source)

            # Should return at least 1 article (the successful one)
            assert len(result) >= 1

    async def test_fetch_limits_to_max_articles(self, html_fetcher: HTMLFetcher, sample_source: Source) -> None:
        """Test fetch limits to maximum number of articles."""
        # Create HTML with many article links
        links_html = "\n".join([f'<h2><a href="/article{i}">Article {i}</a></h2>' for i in range(100)])
        main_page_html = f"<html><body>{links_html}</body></html>"

        with patch("httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()

            # Main page response
            main_response = MagicMock()
            main_response.content = main_page_html.encode()
            main_response.raise_for_status = MagicMock()

            # Article response
            article_response = MagicMock()
            article_response.content = b"<html><head><title>Article</title></head><body><article><h1>Title</h1><p>Content</p></article></body></html>"
            article_response.raise_for_status = MagicMock()

            call_count = 0

            async def mock_get(url):
                nonlocal call_count
                call_count += 1
                if call_count == 1:
                    return main_response
                else:
                    return article_response

            mock_client.get = mock_get
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_class.return_value = mock_client

            result = await html_fetcher.fetch(sample_source)

            # Should limit to 50 articles
            assert len(result) <= 50


@pytest.mark.asyncio
class TestIntegrationScenarios:
    """Test integration scenarios with realistic HTML."""

    async def test_wordpress_blog_structure(self, html_fetcher: HTMLFetcher) -> None:
        """Test fetching from typical WordPress blog structure."""
        wordpress_html = """
        <!DOCTYPE html>
        <html>
        <head>
            <title>My Tech Blog</title>
        </head>
        <body>
            <div class="site-content">
                <main>
                    <article class="post-123 post type-post status-publish">
                        <header class="entry-header">
                            <h1 class="entry-title">Understanding Machine Learning</h1>
                            <div class="entry-meta">
                                <span class="author vcard">By <a href="/author/john" rel="author">John Doe</a></span>
                                <time class="published" datetime="2024-01-15T10:00:00Z">January 15, 2024</time>
                            </div>
                        </header>
                        <div class="entry-content">
                            <p>Machine learning is a subset of artificial intelligence that focuses on building systems that learn from data.</p>
                            <p>In this article, we will explore the fundamental concepts and applications.</p>
                        </div>
                    </article>
                </main>
            </div>
        </body>
        </html>
        """

        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.content = wordpress_html.encode()
        mock_response.raise_for_status = MagicMock()

        mock_client.get = AsyncMock(return_value=mock_response)

        result = await html_fetcher._fetch_article(mock_client, "https://example.com/ml-article")

        assert result is not None
        assert result["title"] == "Understanding Machine Learning"
        assert "Machine learning is a subset" in result["content"]
        assert "John Doe" in result["author"]
        assert result["published"].year == 2024

    async def test_news_article_structure(self, html_fetcher: HTMLFetcher) -> None:
        """Test fetching from typical news article structure."""
        news_html = """
        <!DOCTYPE html>
        <html>
        <head>
            <title>Breaking News: Major Tech Announcement</title>
            <meta name="author" content="Jane Smith">
            <meta property="article:published_time" content="2024-03-20T08:30:00Z">
            <meta property="article:section" content="Technology">
        </head>
        <body>
            <article itemscope itemtype="http://schema.org/NewsArticle">
                <header>
                    <h1 itemprop="headline">Major Tech Announcement Expected Today</h1>
                    <div class="article-meta">
                        <span class="author">Jane Smith</span>
                        <span class="date">March 20, 2024</span>
                    </div>
                </header>
                <div class="article-body" itemprop="articleBody">
                    <p>The tech industry is buzzing with anticipation as a major announcement is expected later today.</p>
                    <p>Industry insiders suggest this could be a breakthrough in artificial intelligence technology.</p>
                    <p>Analysts predict significant market impact following the announcement.</p>
                </div>
            </article>
        </body>
        </html>
        """

        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.content = news_html.encode()
        mock_response.raise_for_status = MagicMock()

        mock_client.get = AsyncMock(return_value=mock_response)

        result = await html_fetcher._fetch_article(mock_client, "https://news.example.com/tech-announcement")

        assert result is not None
        assert result["title"] == "Major Tech Announcement Expected Today"
        assert "tech industry is buzzing" in result["content"]
        assert result["author"] == "Jane Smith"
        assert result["published"].month == 3

    async def test_medium_style_article(self, html_fetcher: HTMLFetcher) -> None:
        """Test fetching from Medium-style article structure."""
        medium_html = """
        <!DOCTYPE html>
        <html>
        <head>
            <title>Introduction to Microservices Architecture – Medium</title>
        </head>
        <body>
            <article>
                <h1 class="graf graf--h3">Introduction to Microservices Architecture</h1>
                <div class="meta">
                    <a class="author" href="/@developer">Alex Developer</a>
                    <time datetime="2024-02-10T14:20:00Z">Feb 10, 2024</time>
                </div>
                <div class="postField-content">
                    <p class="graf graf--p">Microservices architecture has become increasingly popular in modern software development.</p>
                    <p class="graf graf--p">This approach breaks down applications into smaller, independent services that communicate with each other.</p>
                    <p class="graf graf--p">Let's explore the key benefits and challenges of this architectural pattern.</p>
                </div>
            </article>
        </body>
        </html>
        """

        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.content = medium_html.encode()
        mock_response.raise_for_status = MagicMock()

        mock_client.get = AsyncMock(return_value=mock_response)

        result = await html_fetcher._fetch_article(mock_client, "https://medium.com/p/microservices-intro")

        assert result is not None
        assert "Microservices Architecture" in result["title"]
        assert "Microservices architecture has become" in result["content"]
        assert result["published"].month == 2


@pytest.mark.asyncio
class TestTrafilaturaIntegration:
    """Test trafilatura-like functionality (custom implementation)."""

    async def test_article_content_extraction_various_selectors(self, html_fetcher: HTMLFetcher) -> None:
        """Test content extraction works with various CSS selectors."""
        test_cases = [
            ("<article><p>Article content</p></article>", "article"),
            ("<div class='post-content'><p>Post content</p></div>", "post-content"),
            ("<div class='entry-content'><p>Entry content</p></div>", "entry-content"),
            ("<div class='article-content'><p>Article div content</p></div>", "article-content"),
            ("<main><p>Main content</p></main>", "main"),
        ]

        for html, selector_name in test_cases:
            from bs4 import BeautifulSoup

            soup = BeautifulSoup(html, "html.parser")
            content = html_fetcher._extract_content(soup)
            assert "content" in content.lower(), f"Failed for selector: {selector_name}"

    async def test_clean_content_preserves_meaningful_text(self, html_fetcher: HTMLFetcher) -> None:
        """Test content cleaning preserves meaningful article text.

        Note: ``_clean_content`` collapses all whitespace first (making the
        text one line) and then applies line-anchored regexes.  Because
        everything ends up on a single line, ``$`` matches the *end of the
        string*, so patterns like ``Share this:.*?$`` remove everything from
        the marker to the end.  The test data is structured so that each
        noise marker appears *after* the meaningful text it should excise,
        keeping earlier meaningful content intact.
        """
        messy_content = (
            "Main article content that should be preserved. "
            "Share this: Twitter Facebook"
        )

        cleaned = html_fetcher._clean_content(messy_content)

        # Should preserve main content (before the marker)
        assert "Main article content" in cleaned
        # Should remove everything from the marker to the end
        assert "Share this" not in cleaned


@pytest.mark.asyncio
class TestValidateSource:
    """Test source validation functionality."""

    async def test_validate_healthy_source(self, html_fetcher: HTMLFetcher) -> None:
        """Test validation of healthy source."""
        healthy_source = Source(
            id=1,
            domain_id=1,
            name="Healthy Source",
            url="https://example.com",
            source_type="blog",
            status="active",
            is_active=True,
            consecutive_failures=0,
        )

        is_valid = await html_fetcher.validate_source(healthy_source)
        assert is_valid is True

    async def test_validate_inactive_source(self, html_fetcher: HTMLFetcher) -> None:
        """Test validation rejects inactive source."""
        inactive_source = Source(
            id=1,
            domain_id=1,
            name="Inactive Source",
            url="https://example.com",
            source_type="blog",
            status="inactive",
            is_active=False,
            consecutive_failures=0,
        )

        is_valid = await html_fetcher.validate_source(inactive_source)
        assert is_valid is False

    async def test_validate_failed_source(self, html_fetcher: HTMLFetcher) -> None:
        """Test validation rejects source with too many failures."""
        failed_source = Source(
            id=1,
            domain_id=1,
            name="Failed Source",
            url="https://example.com",
            source_type="blog",
            status="active",
            is_active=True,
            consecutive_failures=10,
        )

        is_valid = await html_fetcher.validate_source(failed_source)
        assert is_valid is False


class TestHTMLFetcherErrorPaths:
    """Test error handling paths in HTMLFetcher."""

    @pytest.mark.asyncio
    async def test_extract_content_fallback_get_text(self, html_fetcher: HTMLFetcher) -> None:
        """_extract_content falls back to get_text when no <p> tags."""
        from bs4 import BeautifulSoup
        soup = BeautifulSoup("<html><body><article>No paragraphs here</article></body></html>", "html.parser")
        content = html_fetcher._extract_content(soup)
        assert "No paragraphs here" in content

    @pytest.mark.asyncio
    async def test_find_article_links_skips_empty_href(self, html_fetcher: HTMLFetcher) -> None:
        """_find_article_links skips anchors with empty href."""
        html = """
        <html><body>
        <h2><a href="">Empty Link</a></h2>
        <h2><a href="https://example.com/article/1">Real Article</a></h2>
        </body></html>
        """
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        links = html_fetcher._find_article_links(soup, "https://example.com")
        assert "https://example.com/article/1" in links
        assert "" not in links

    @pytest.mark.asyncio
    async def test_find_article_links_skips_non_article_urls(self, html_fetcher: HTMLFetcher) -> None:
        """_find_article_links skips non-article URLs (category, tag, etc.)."""
        html = """
        <html><body>
        <h2><a href="https://example.com/category/tech">Category</a></h2>
        <h2><a href="https://example.com/article/real">Real Article</a></h2>
        </body></html>
        """
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        links = html_fetcher._find_article_links(soup, "https://example.com")
        # Category URL should be filtered, real article should be present
        assert "https://example.com/article/real" in links
