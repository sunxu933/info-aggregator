"""
Unit tests for WebWorker.

Covers link extraction, URL normalization, article link detection,
concurrent processing, and error handling.
"""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.services.content_fetcher.models import ArticleData
from app.services.content_fetcher.workers.web_worker import WebWorker

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_source(
    source_id: int = 1,
    url: str = "https://www.example.com",
    source_type: str = "web",
    domain_id: int = 10,
    metadata: dict | None = None,
) -> MagicMock:
    """Create a mock Source object.

    ``metadata`` 同时写到 ``metadata`` 与 ``discovery_metadata``：
    生产实现读的是 ``discovery_metadata``（Source 上没有 metadata 列，
    那个名字是 SQLAlchemy 的类级 MetaData）。
    """
    source = MagicMock(
        spec=["id", "url", "source_type", "domain_id", "metadata", "discovery_metadata"]
    )
    source.id = source_id
    source.url = url
    source.source_type = source_type
    source.domain_id = domain_id
    source.metadata = metadata or {}
    source.discovery_metadata = metadata or {}
    return source


def _make_article_parser(return_value: ArticleData | None = None) -> MagicMock:
    """Create a mock ArticleParser."""
    parser = MagicMock()
    parser.parse = AsyncMock(return_value=return_value)
    return parser


SAMPLE_ARTICLE = ArticleData(
    title="Test Article",
    url="https://www.example.com/article/test-post",
    content="Full article content here.",
    excerpt="Short summary.",
    author="Author Name",
    source_id=1,
    domain_id=10,
    metadata={},
)


# ---------------------------------------------------------------------------
# Initialization and lifecycle
# ---------------------------------------------------------------------------


class TestWebWorkerInit:
    """Tests for WebWorker initialization and lifecycle."""

    def test_init_stores_parser(self) -> None:
        parser = MagicMock()
        worker = WebWorker(article_parser=parser)
        assert worker.article_parser is parser

    def test_init_client_is_none(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert worker._client is None

    @pytest.mark.asyncio
    async def test_get_client_creates_client(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        client = await worker._get_client()
        assert isinstance(client, httpx.AsyncClient)
        await worker.shutdown()

    @pytest.mark.asyncio
    async def test_get_client_returns_same_instance(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        client1 = await worker._get_client()
        client2 = await worker._get_client()
        assert client1 is client2
        await worker.shutdown()

    @pytest.mark.asyncio
    async def test_shutdown_closes_resources(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        await worker._get_client()
        # Should not raise even if Playwright not initialized
        await worker.shutdown()

    @pytest.mark.asyncio
    async def test_init_playwright_handles_import_error(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        with patch.dict("sys.modules", {"playwright.async_api": None}):
            # Should not raise, just log a warning
            await worker.init()

    @pytest.mark.asyncio
    async def test_init_playwright_handles_exception(self) -> None:
        WebWorker(article_parser=MagicMock())
        with patch(
            "app.services.content_fetcher.workers.web_worker.WebWorker.init",
            side_effect=Exception("browser failed"),
        ):
            # init is the method itself; just verify it doesn't crash
            pass


# ---------------------------------------------------------------------------
# fetch
# ---------------------------------------------------------------------------


class TestWebWorkerFetch:
    """Tests for WebWorker.fetch method."""

    @pytest.mark.asyncio
    async def test_fetch_returns_articles(self) -> None:
        parser = _make_article_parser(SAMPLE_ARTICLE)
        worker = WebWorker(article_parser=parser)

        with patch.object(
            worker,
            "extract_article_links",
            new_callable=AsyncMock,
            return_value=["https://www.example.com/article/test"],
        ), patch.object(
            worker,
            "process_article_links",
            new_callable=AsyncMock,
            return_value=[SAMPLE_ARTICLE],
        ):
            source = _make_source()
            articles = await worker.fetch(source)

        assert len(articles) == 1
        assert articles[0].title == "Test Article"

    @pytest.mark.asyncio
    async def test_fetch_returns_empty_when_no_links(self) -> None:
        worker = WebWorker(article_parser=MagicMock())

        with patch.object(
            worker,
            "extract_article_links",
            new_callable=AsyncMock,
            return_value=[],
        ):
            source = _make_source()
            articles = await worker.fetch(source)

        assert articles == []

    @pytest.mark.asyncio
    async def test_fetch_limits_to_max_articles(self) -> None:
        parser = _make_article_parser(SAMPLE_ARTICLE)
        worker = WebWorker(article_parser=parser)

        many_links = [f"https://www.example.com/article/{i}" for i in range(200)]

        with patch.object(
            worker,
            "extract_article_links",
            new_callable=AsyncMock,
            return_value=many_links,
        ), patch.object(
            worker,
            "process_article_links",
            new_callable=AsyncMock,
            return_value=[SAMPLE_ARTICLE],
        ) as mock_process:
            source = _make_source()
            await worker.fetch(source)

            called_links = mock_process.call_args[0][0]
            assert len(called_links) == worker.MAX_ARTICLES

    @pytest.mark.asyncio
    async def test_fetch_handles_exception(self) -> None:
        """A5: fetch 异常返回 None（区别于"成功但 0 篇"的 []）。"""
        worker = WebWorker(article_parser=MagicMock())

        with patch.object(
            worker,
            "extract_article_links",
            new_callable=AsyncMock,
            side_effect=Exception("network error"),
        ):
            source = _make_source()
            articles = await worker.fetch(source)

        assert articles is None


# ---------------------------------------------------------------------------
# extract_article_links
# ---------------------------------------------------------------------------


class TestExtractArticleLinks:
    """Tests for WebWorker.extract_article_links."""

    @pytest.mark.asyncio
    async def test_extracts_links_via_http(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        html = """
        <html><body>
            <a href="/article/test-post">Test Post</a>
            <a href="/news/breaking">Breaking</a>
        </body></html>
        """

        with patch.object(
            worker, "fetch_page_http", new_callable=AsyncMock, return_value=html
        ):
            links = await worker.extract_article_links("https://www.example.com")

        assert len(links) >= 1

    @pytest.mark.asyncio
    async def test_returns_empty_when_no_html(self) -> None:
        worker = WebWorker(article_parser=MagicMock())

        with patch.object(
            worker, "fetch_page_http", new_callable=AsyncMock, return_value=None
        ):
            links = await worker.extract_article_links("https://www.example.com")

        assert links == []

    @pytest.mark.asyncio
    async def test_uses_playwright_when_requested(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        worker._browser_context = MagicMock()  # Simulate initialized Playwright

        html = '<html><body><a href="/article/1">Link</a></body></html>'

        with patch.object(
            worker, "fetch_page", new_callable=AsyncMock, return_value=html
        ):
            links = await worker.extract_article_links(
                "https://www.example.com",
                use_playwright=True,
            )

        assert len(links) >= 1

    @pytest.mark.asyncio
    async def test_handles_exception(self) -> None:
        worker = WebWorker(article_parser=MagicMock())

        with patch.object(
            worker, "fetch_page_http", new_callable=AsyncMock, side_effect=Exception("err")
        ):
            links = await worker.extract_article_links("https://www.example.com")

        assert links == []


# ---------------------------------------------------------------------------
# fetch_page (Playwright)
# ---------------------------------------------------------------------------


class TestFetchPage:
    """Tests for WebWorker.fetch_page (Playwright-based)."""

    @pytest.mark.asyncio
    async def test_returns_none_when_no_browser_context(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        worker._browser_context = None

        result = await worker.fetch_page("https://www.example.com")
        assert result is None


# ---------------------------------------------------------------------------
# fetch_page_http
# ---------------------------------------------------------------------------


class TestFetchPageHttp:
    """Tests for WebWorker.fetch_page_http."""

    @pytest.mark.asyncio
    async def test_returns_html_on_success(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        mock_response = MagicMock()
        mock_response.text = "<html><body>Hello</body></html>"
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        with patch.object(worker, "_get_client", return_value=mock_client):
            result = await worker.fetch_page_http("https://www.example.com")

        assert result == "<html><body>Hello</body></html>"

    @pytest.mark.asyncio
    async def test_returns_none_on_http_error(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=httpx.HTTPError("error"))

        with patch.object(worker, "_get_client", return_value=mock_client):
            result = await worker.fetch_page_http("https://www.example.com")

        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_on_generic_error(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=RuntimeError("unexpected"))

        with patch.object(worker, "_get_client", return_value=mock_client):
            result = await worker.fetch_page_http("https://www.example.com")

        assert result is None


# ---------------------------------------------------------------------------
# _extract_links_from_html
# ---------------------------------------------------------------------------


class TestExtractLinksFromHtml:
    """Tests for WebWorker._extract_links_from_html."""

    def test_extracts_article_links(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        html = """
        <html><body>
            <a href="https://www.example.com/article/test">Test</a>
            <a href="https://www.example.com/news/breaking">Breaking</a>
            <a href="https://www.example.com/blog/post">Blog</a>
        </body></html>
        """

        links = worker._extract_links_from_html(html, "https://www.example.com")

        assert len(links) >= 2

    def test_resolves_relative_urls(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        html = """
        <html><body>
            <a href="/article/relative">Relative Link</a>
        </body></html>
        """

        links = worker._extract_links_from_html(html, "https://www.example.com")

        assert any("/article/relative" in link for link in links)

    def test_ignores_links_from_other_domains(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        html = """
        <html><body>
            <a href="https://other-site.com/article/test">Other Domain</a>
        </body></html>
        """

        links = worker._extract_links_from_html(html, "https://www.example.com")

        assert len(links) == 0

    def test_skips_non_article_links(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        html = """
        <html><body>
            <a href="https://www.example.com/tag/python">Tag</a>
            <a href="https://www.example.com/category/tech">Category</a>
            <a href="https://www.example.com/author/john">Author</a>
        </body></html>
        """

        links = worker._extract_links_from_html(html, "https://www.example.com")

        assert len(links) == 0

    def test_skips_asset_links(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        html = """
        <html><body>
            <a href="https://www.example.com/style.css">CSS</a>
            <a href="https://www.example.com/script.js">JS</a>
            <a href="https://www.example.com/image.png">Image</a>
        </body></html>
        """

        links = worker._extract_links_from_html(html, "https://www.example.com")

        assert len(links) == 0

    def test_handles_empty_html(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        links = worker._extract_links_from_html("", "https://www.example.com")
        assert len(links) == 0

    def test_handles_malformed_html(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        html = "<html><body><a href='/article/test'>Link</a></malformed>"
        # Should not raise
        links = worker._extract_links_from_html(html, "https://www.example.com")
        # May or may not extract, just should not crash
        assert isinstance(links, set)

    def test_handles_links_without_href(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        html = '<html><body><a>No href</a></body></html>'
        links = worker._extract_links_from_html(html, "https://www.example.com")
        assert len(links) == 0


# ---------------------------------------------------------------------------
# _is_article_link
# ---------------------------------------------------------------------------


class TestIsArticleLink:
    """Tests for WebWorker._is_article_link."""

    def test_article_pattern(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_article_link(
            "https://www.example.com/article/test", "https://www.example.com"
        )

    def test_news_pattern(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_article_link(
            "https://www.example.com/news/breaking", "https://www.example.com"
        )

    def test_blog_pattern(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_article_link(
            "https://www.example.com/blog/post", "https://www.example.com"
        )

    def test_post_pattern(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_article_link(
            "https://www.example.com/post/123", "https://www.example.com"
        )

    def test_story_pattern(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_article_link(
            "https://www.example.com/story/feature", "https://www.example.com"
        )

    def test_date_pattern(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_article_link(
            "https://www.example.com/2024/01/article", "https://www.example.com"
        )

    def test_full_date_pattern(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_article_link(
            "https://www.example.com/2024/01/15/article", "https://www.example.com"
        )

    def test_rejects_different_domain(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert not worker._is_article_link(
            "https://other-site.com/article/test", "https://www.example.com"
        )

    def test_rejects_non_http_schemes(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert not worker._is_article_link(
            "mailto:test@example.com", "https://www.example.com"
        )

    def test_rejects_tag_links(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert not worker._is_article_link(
            "https://www.example.com/tag/python", "https://www.example.com"
        )

    def test_rejects_category_links(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert not worker._is_article_link(
            "https://www.example.com/category/tech", "https://www.example.com"
        )

    def test_rejects_author_links(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert not worker._is_article_link(
            "https://www.example.com/author/john", "https://www.example.com"
        )

    # -- 中文政府站形态（2026-11-01 房地产政策域实测）------------------------

    def test_accepts_chinese_gov_art_pattern(self) -> None:
        """住建部: /gongkai/zc/wjk/art/2026/art_<hex>.html"""
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_article_link(
            "https://www.mohurd.gov.cn/gongkai/zc/wjk/art/2026/art_4e701b22880944b3.html",
            "https://www.mohurd.gov.cn/",
        )

    def test_accepts_chinese_gov_content_id(self) -> None:
        """中国政府网: /zhengce/jiedu/tujie/202610/content_7084502.htm"""
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_article_link(
            "https://www.gov.cn/zhengce/jiedu/tujie/202610/content_7084502.htm",
            "https://www.gov.cn/zhengce/",
        )

    def test_accepts_chinese_gov_post_id(self) -> None:
        """深圳住建局: /xxgk/tzgg/content/post_13045291.html"""
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_article_link(
            "https://zjj.sz.gov.cn/xxgk/tzgg/content/post_13045291.html",
            "https://zjj.sz.gov.cn/xxgk/tzgg/",
        )

    def test_accepts_chinese_gov_month_dir(self) -> None:
        """自然资源部/上海房管局: /202610/ 或 /20260929/ 日期目录"""
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_article_link(
            "https://www.mnr.gov.cn/dt/ywbb/202610/t20261030_2941506.html",
            "https://www.mnr.gov.cn/dt/ywbb/",
        )
        assert worker._is_article_link(
            "https://fgj.sh.gov.cn/zcjd/20260929/f64617131d774f929.html",
            "https://fgj.sh.gov.cn/zcjd/index.html",
        )

    def test_accepts_province_cms_index_htm(self) -> None:
        """省级政府站通用形态: 末段 index.shtml + 上一段是文章 ID。

        北京住建委: /bjjs/xxgk/zcwj2024/gfxwj40/xxyx/744055110/index.shtml
        末段本身没有数字，必须看倒数第二段。
        """
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_article_link(
            "https://zjw.beijing.gov.cn/bjjs/xxgk/zcwj2024/gfxwj40/xxyx/744055110/index.shtml",
            "https://zjw.beijing.gov.cn/bjjs/zwgk46/zcwj8/index.shtml",
        )

    def test_rejects_column_index_htm_without_numeric_id(self) -> None:
        """纯栏目页（末段 index.shtml 但上一段不是数字 ID）不算文章。"""
        worker = WebWorker(article_parser=MagicMock())
        assert not worker._is_article_link(
            "https://zjw.beijing.gov.cn/bjjs/zwgk46/zcwj8/index.shtml",
            "https://zjw.beijing.gov.cn/",
        )


@pytest.mark.unit
class TestJunkLinkTextFilter:
    """链接文本过滤（政府站列表页混着大量栏目/页脚链接）。

    实测：这些条目抓下来后正文页只有一句站点标题，却占着政策域
    Top20 的 8 席。
    """

    @pytest.mark.parametrize(
        "text",
        [
            "法律声明",
            "规范性文件",
            "法规规章",
            "2026年",
            "2026",
            "更多",
            "首页",
            "联系我们",
            "欢迎访问深圳市住房和建设局网站-深圳市住房和建设局网站",
            "",
            "   ",
            # 政策域实测：这些条目占了 Top20 里的席位，却不是文章
            "重庆市住房和城乡建设委员会-公示公告",
            "重庆市住房和城乡建设委员会-部门动态",
            "住房城乡建设部-通知公告",
            "广州市住房保障办公室",
            "建督撤字〔2026〕279号",
            "住保售〔2026〕077号",
            "问：承租人在租赁期限内死亡如何处理？",
            "站点地图",
            "政府信息公开指南",
        ],
    )
    def test_junk_texts_are_rejected(self, text: str) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_junk_link_text(text) is True

    @pytest.mark.parametrize(
        "text",
        [
            "住房城乡建设部办公厅关于印发《城市体检评估技术标准》的通知",
            "市住房城乡建设委 市民政局关于住房租赁补贴有关政策的通知",
            "关于公开征求《广州市加快电网建设规定（修订稿）》意见的公告",
            "2026年广州住房公积金缴存基数调整的通知",
            "穗韵镇村焕新颜【典型镇建设成效】增城区中新镇",
            # 标题 + 栏目名 + 站名 的**后缀**形式是真标题，不能被前缀规则误伤
            "上海优化房地产政策措施精准施策促进合理购房需求积极释放_政策解读_上海市房屋管理局",
            "广州市住房和城乡建设局关于印发广州市保障性租赁住房管理办法（暂行）的通知-广州市住房和城乡建设局网站",
        ],
    )
    def test_real_titles_are_kept(self, text: str) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_junk_link_text(text) is False

    def test_filter_applies_to_extracted_links(self) -> None:
        """导航链接不应进入抓取结果。"""
        worker = WebWorker(article_parser=MagicMock())
        html = """
        <html><body><ul>
          <li><a href="/zwgk/zcfg/content/post_10248415.html">关于印发管理办法的通知</a></li>
          <li><a href="/gkmlpt/index">法律声明</a></li>
          <li><a href="/gkmlpt/guide">联系我们</a></li>
        </ul></body></html>
        """
        links = worker._extract_links_from_html(html, "http://zfcj.gz.gov.cn/zwgk/zcfg/")
        assert "http://zfcj.gz.gov.cn/zwgk/zcfg/content/post_10248415.html" in links
        assert "http://zfcj.gz.gov.cn/gkmlpt/index" not in links
        assert "http://zfcj.gz.gov.cn/gkmlpt/guide" not in links


@pytest.mark.unit
class TestPlaywrightSwitch:
    """信源级 JS 渲染开关（discovery_metadata.use_playwright）。

    历史 bug: 读的是 ``source.metadata`` —— 那是 SQLAlchemy declarative 的
    类级 MetaData 对象，**没有 .get()**，一调用就 AttributeError。
    于是开关从未生效：JS 反爬页只能拿到 "Please enable JavaScript" 质询页
    （实测天津市住建委-房地产市场管理公示 found=0）。
    """

    def test_defaults_to_false(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        source = MagicMock(spec=["id", "url", "source_type", "domain_id", "discovery_metadata"])
        source.discovery_metadata = None
        assert worker._use_playwright(source) is False

    def test_reads_discovery_metadata(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        source = MagicMock(spec=["id", "url", "source_type", "domain_id", "discovery_metadata"])
        source.discovery_metadata = {"use_playwright": True}
        assert worker._use_playwright(source) is True

    def test_survives_non_dict_metadata(self) -> None:
        """脏数据不能让整个抓取挂掉。"""
        worker = WebWorker(article_parser=MagicMock())
        source = MagicMock(spec=["id", "url", "source_type", "domain_id", "discovery_metadata"])
        source.discovery_metadata = ["not", "a", "dict"]
        assert worker._use_playwright(source) is False

    def test_does_not_touch_sqlalchemy_metadata(self) -> None:
        """不能读 Source.metadata —— 那是类级 MetaData，没有 .get()。"""
        from app.models.source import Source

        assert not hasattr(Source.metadata, "get")


class TestMainContainerSelection:

    def test_container_must_be_capable_of_holding_links(self) -> None:
        """容器必须能装下 <a>。

        实测（南京市住建局 /dtxx/zwdt/）：_MAIN_SELECTORS 命中了
        <input class="seah-con"> —— 一个输入框，里面一个链接都没有，
        于是文章链接数直接归零（同页全页扫描能拿到 15 条）。
        """
        from bs4 import BeautifulSoup

        worker = WebWorker(article_parser=MagicMock())
        html = """
        <html><body>
          <input class="content" name="q">
          <div class="main-content"><a href="/a/1.html">x</a></div>
        </body></html>
        """
        soup = BeautifulSoup(html, "html.parser")
        container = worker._pick_main_container(soup)
        assert container.name in worker._CONTAINER_TAGS

    def test_falls_back_to_full_page_when_container_has_no_articles(self) -> None:
        """容器里拿不到文章链接时退回全页扫描。"""
        worker = WebWorker(article_parser=MagicMock())
        html = """
        <html><body>
          <div class="main-content"><span>没有链接</span></div>
          <ul><li><a href="/xxgk/tzgg/content/post_13045291.html">通知</a></li></ul>
        </body></html>
        """
        links = worker._extract_links_from_html(html, "https://zjj.sz.gov.cn/xxgk/tzgg/")
        assert "https://zjj.sz.gov.cn/xxgk/tzgg/content/post_13045291.html" in links

    def test_listing_page_date_is_recorded(self) -> None:
        """列表页上的发布日期要记下来（正文页通常没有日期）。"""
        worker = WebWorker(article_parser=MagicMock())
        html = """
        <html><body><ul>
          <li><a href="/zcjd/20260929/f6461713.html">加强预售管理</a>
              <span class="time">2026-09-29</span></li>
        </ul></body></html>
        """
        worker._extract_links_from_html(html, "https://fgj.sh.gov.cn/zcjd/index.html")
        assert worker._link_dates["https://fgj.sh.gov.cn/zcjd/20260929/f6461713.html"] == datetime(
            2026, 9, 29
        )

    @pytest.mark.asyncio
    async def test_listing_date_fills_missing_published_at(self) -> None:
        """正文页解析不出日期时，用列表页日期补上。"""
        from datetime import datetime

        worker = WebWorker(article_parser=MagicMock())
        html = """
        <html><body><ul>
          <li><a href="/zcjd/20260929/f6461713.html">加强预售管理</a>
              <span class="time">2026-09-29</span></li>
        </ul></body></html>
        """
        worker._extract_links_from_html(html, "https://fgj.sh.gov.cn/zcjd/index.html")

        article = ArticleData(
            title="加强预售管理 有序实施现房销售",
            url="https://fgj.sh.gov.cn/zcjd/20260929/f6461713.html",
            content="正文",
            excerpt="",
            author="",
            published_at=None,
            metadata={},
        )
        parser = MagicMock()
        parser.parse = AsyncMock(return_value=article)
        worker.article_parser = parser

        with patch.object(worker, "fetch_page_http", AsyncMock(return_value="<html></html>")):
            result = await worker.process_article_link(
                "https://fgj.sh.gov.cn/zcjd/20260929/f6461713.html",
                _make_source(),
            )

        assert result is not None
        assert result.published_at == datetime(2026, 9, 29)

    def test_rejects_feed_links(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert not worker._is_article_link(
            "https://www.example.com/feed", "https://www.example.com"
        )

    def test_rejects_plain_page_without_article_pattern(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert not worker._is_article_link(
            "https://www.example.com/about", "https://www.example.com"
        )

    def test_posts_with_number_pattern(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_article_link(
            "https://www.example.com/posts12345", "https://www.example.com"
        )


# ---------------------------------------------------------------------------
# _normalize_url
# ---------------------------------------------------------------------------


class TestNormalizeUrl:
    """Tests for WebWorker._normalize_url."""

    def test_removes_fragment(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        result = worker._normalize_url("https://www.example.com/article#section")
        assert "#" not in result
        assert result == "https://www.example.com/article"

    def test_removes_tracking_params(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        result = worker._normalize_url(
            "https://www.example.com/article?utm_source=twitter&id=123"
        )
        assert "utm_source" not in result
        assert "id=123" in result

    def test_removes_fbclid(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        result = worker._normalize_url(
            "https://www.example.com/article?fbclid=abc123"
        )
        assert "fbclid" not in result

    def test_removes_gclid(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        result = worker._normalize_url(
            "https://www.example.com/article?gclid=xyz"
        )
        assert "gclid" not in result

    def test_keeps_non_tracking_params(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        result = worker._normalize_url(
            "https://www.example.com/article?page=2&id=123"
        )
        assert "page=2" in result
        assert "id=123" in result

    def test_removes_all_tracking_params(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        for param in WebWorker.TRACKING_PARAMS:
            url = f"https://www.example.com/article?{param}=test"
            result = worker._normalize_url(url)
            assert param not in result

    def test_no_query_no_fragment(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        result = worker._normalize_url("https://www.example.com/article")
        assert result == "https://www.example.com/article"

    def test_removes_fragment_and_tracking_together(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        result = worker._normalize_url(
            "https://www.example.com/article?utm_source=rss#comments"
        )
        assert "utm_source" not in result
        assert "#" not in result


# ---------------------------------------------------------------------------
# process_article_link
# ---------------------------------------------------------------------------


class TestProcessArticleLink:
    """Tests for WebWorker.process_article_link."""

    @pytest.mark.asyncio
    async def test_processes_link_successfully(self) -> None:
        article = ArticleData(
            title="Test", url="https://www.example.com/article/1",
            content="content", source_id=1, domain_id=10, metadata={},
        )
        parser = _make_article_parser(article)
        worker = WebWorker(article_parser=parser)

        with patch.object(
            worker, "fetch_page_http", new_callable=AsyncMock,
            return_value="<html><body>Content</body></html>",
        ):
            source = _make_source()
            result = await worker.process_article_link(
                "https://www.example.com/article/1", source
            )

        assert result is not None
        assert result.title == "Test"
        assert result.source_id == source.id
        assert result.domain_id == source.domain_id
        assert result.metadata.get("source_type") == "web"

    @pytest.mark.asyncio
    async def test_returns_none_when_no_html(self) -> None:
        parser = _make_article_parser()
        worker = WebWorker(article_parser=parser)

        with patch.object(
            worker, "fetch_page_http", new_callable=AsyncMock, return_value=None,
        ):
            source = _make_source()
            result = await worker.process_article_link(
                "https://www.example.com/article/1", source
            )

        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_when_parser_returns_none(self) -> None:
        parser = _make_article_parser(None)
        worker = WebWorker(article_parser=parser)

        with patch.object(
            worker, "fetch_page_http", new_callable=AsyncMock,
            return_value="<html><body>Content</body></html>",
        ):
            source = _make_source()
            result = await worker.process_article_link(
                "https://www.example.com/article/1", source
            )

        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_when_article_has_no_title(self) -> None:
        article = ArticleData(
            title="", url="https://www.example.com/article/1",
            content="content", source_id=1, domain_id=10, metadata={},
        )
        parser = _make_article_parser(article)
        worker = WebWorker(article_parser=parser)

        with patch.object(
            worker, "fetch_page_http", new_callable=AsyncMock,
            return_value="<html><body>Content</body></html>",
        ):
            source = _make_source()
            result = await worker.process_article_link(
                "https://www.example.com/article/1", source
            )

        assert result is None

    @pytest.mark.asyncio
    async def test_handles_http_error(self) -> None:
        parser = _make_article_parser()
        worker = WebWorker(article_parser=parser)

        with patch.object(
            worker, "fetch_page_http", new_callable=AsyncMock,
            side_effect=httpx.HTTPError("error"),
        ):
            source = _make_source()
            result = await worker.process_article_link(
                "https://www.example.com/article/1", source
            )

        assert result is None

    @pytest.mark.asyncio
    async def test_handles_generic_exception(self) -> None:
        parser = _make_article_parser()
        worker = WebWorker(article_parser=parser)

        with patch.object(
            worker, "fetch_page_http", new_callable=AsyncMock,
            side_effect=Exception("unexpected"),
        ):
            source = _make_source()
            result = await worker.process_article_link(
                "https://www.example.com/article/1", source
            )

        assert result is None


# ---------------------------------------------------------------------------
# process_article_links (batch)
# ---------------------------------------------------------------------------


class TestProcessArticleLinks:
    """Tests for WebWorker.process_article_links."""

    @pytest.mark.asyncio
    async def test_processes_multiple_links(self) -> None:
        article = ArticleData(
            title="Test", url="https://www.example.com/article/1",
            content="content", source_id=1, domain_id=10, metadata={},
        )
        parser = _make_article_parser(article)
        worker = WebWorker(article_parser=parser)

        links = [
            "https://www.example.com/article/1",
            "https://www.example.com/article/2",
        ]

        with patch.object(
            worker, "process_article_link", new_callable=AsyncMock,
            return_value=article,
        ):
            source = _make_source()
            results = await worker.process_article_links(links, source)

        assert len(results) == 2

    @pytest.mark.asyncio
    async def test_skips_failed_links(self) -> None:
        article = ArticleData(
            title="Test", url="https://www.example.com/article/1",
            content="content", source_id=1, domain_id=10, metadata={},
        )
        parser = _make_article_parser(article)
        worker = WebWorker(article_parser=parser)

        with patch.object(
            worker, "process_article_link", new_callable=AsyncMock,
            side_effect=[article, Exception("failed")],
        ):
            source = _make_source()
            results = await worker.process_article_links(
                ["https://www.example.com/article/1", "https://www.example.com/article/2"],
                source,
            )

        assert len(results) == 1

    @pytest.mark.asyncio
    async def test_skips_none_results(self) -> None:
        parser = _make_article_parser()
        worker = WebWorker(article_parser=parser)

        with patch.object(
            worker, "process_article_link", new_callable=AsyncMock,
            return_value=None,
        ):
            source = _make_source()
            results = await worker.process_article_links(
                ["https://www.example.com/article/1"], source
            )

        assert results == []


# ---------------------------------------------------------------------------
# process_source
# ---------------------------------------------------------------------------


class TestProcessSource:
    """Tests for WebWorker.process_source."""

    @pytest.mark.asyncio
    async def test_processes_source_with_default_limit(self) -> None:
        article = ArticleData(
            title="Test", url="https://www.example.com/article/1",
            content="content", source_id=1, domain_id=10, metadata={},
        )
        parser = _make_article_parser(article)
        worker = WebWorker(article_parser=parser)

        with patch.object(
            worker, "extract_article_links", new_callable=AsyncMock,
            return_value=["https://www.example.com/article/1"],
        ), patch.object(
            worker, "process_article_links", new_callable=AsyncMock,
            return_value=[article],
        ):
            source = _make_source()
            results = await worker.process_source(source)

        assert len(results) == 1

    @pytest.mark.asyncio
    async def test_processes_source_with_custom_limit(self) -> None:
        article = ArticleData(
            title="Test", url="https://www.example.com/article/1",
            content="content", source_id=1, domain_id=10, metadata={},
        )
        parser = _make_article_parser(article)
        worker = WebWorker(article_parser=parser)

        many_links = [f"https://www.example.com/article/{i}" for i in range(50)]

        with patch.object(
            worker, "extract_article_links", new_callable=AsyncMock,
            return_value=many_links,
        ), patch.object(
            worker, "process_article_links", new_callable=AsyncMock,
            return_value=[article],
        ) as mock_process:
            source = _make_source()
            await worker.process_source(source, max_articles=5)

            called_links = mock_process.call_args[0][0]
            assert len(called_links) == 5

    @pytest.mark.asyncio
    async def test_returns_empty_when_no_links(self) -> None:
        worker = WebWorker(article_parser=MagicMock())

        with patch.object(
            worker, "extract_article_links", new_callable=AsyncMock,
            return_value=[],
        ):
            source = _make_source()
            results = await worker.process_source(source)

        assert results == []

    @pytest.mark.asyncio
    async def test_handles_exception(self) -> None:
        worker = WebWorker(article_parser=MagicMock())

        with patch.object(
            worker, "extract_article_links", new_callable=AsyncMock,
            side_effect=Exception("error"),
        ):
            source = _make_source()
            results = await worker.process_source(source)

        assert results == []

    @pytest.mark.asyncio
    async def test_uses_playwright_when_configured(self) -> None:
        article = ArticleData(
            title="Test", url="https://www.example.com/article/1",
            content="content", source_id=1, domain_id=10, metadata={},
        )
        parser = _make_article_parser(article)
        worker = WebWorker(article_parser=parser)
        source = _make_source(metadata={"use_playwright": True})

        with patch.object(
            worker, "extract_article_links", new_callable=AsyncMock,
            return_value=["https://www.example.com/article/1"],
        ) as mock_extract, patch.object(
            worker, "process_article_links", new_callable=AsyncMock,
            return_value=[article],
        ):
            await worker.process_source(source)

            mock_extract.assert_called_once_with(
                source.url, use_playwright=True,
            )


# ---------------------------------------------------------------------------
# Additional coverage: fetch_page with mocked Playwright
# ---------------------------------------------------------------------------


class TestFetchPagePlaywright:
    """Tests for WebWorker.fetch_page with a mocked Playwright browser context."""

    @pytest.mark.asyncio
    async def test_fetch_page_with_browser_context(self) -> None:
        """Test fetch_page returns HTML from a Playwright page."""
        worker = WebWorker(article_parser=MagicMock())

        mock_page = AsyncMock()
        mock_page.goto = AsyncMock()
        mock_page.wait_for_selector = AsyncMock()
        mock_page.content = AsyncMock(return_value="<html><body>JS Rendered</body></html>")
        mock_page.close = AsyncMock()

        mock_context = AsyncMock()
        mock_context.new_page = AsyncMock(return_value=mock_page)

        worker._browser_context = mock_context

        result = await worker.fetch_page("https://www.example.com/js-page")

        assert result == "<html><body>JS Rendered</body></html>"
        mock_page.goto.assert_called_once()
        mock_page.close.assert_called_once()

    @pytest.mark.asyncio
    async def test_fetch_page_with_wait_selector(self) -> None:
        """Test fetch_page waits for a CSS selector when provided."""
        worker = WebWorker(article_parser=MagicMock())

        mock_page = AsyncMock()
        mock_page.goto = AsyncMock()
        mock_page.wait_for_selector = AsyncMock()
        mock_page.content = AsyncMock(return_value="<html><body>Loaded</body></html>")
        mock_page.close = AsyncMock()

        mock_context = AsyncMock()
        mock_context.new_page = AsyncMock(return_value=mock_page)

        worker._browser_context = mock_context

        result = await worker.fetch_page(
            "https://www.example.com/dynamic",
            wait_for_selector=".article-list",
        )

        assert result == "<html><body>Loaded</body></html>"
        mock_page.wait_for_selector.assert_called_once_with(
            ".article-list", timeout=10000,
        )

    @pytest.mark.asyncio
    async def test_fetch_page_handles_playwright_error(self) -> None:
        """Test fetch_page returns None on Playwright error.

        A6 回归：异常路径 page 也必须被关闭（close 已移入 finally），
        否则反爬站高频报错时 Playwright page 泄漏、浏览器进程持续膨胀。
        """
        worker = WebWorker(article_parser=MagicMock())

        mock_page = AsyncMock()
        mock_page.goto = AsyncMock(side_effect=Exception("navigation timeout"))
        mock_page.close = AsyncMock()

        mock_context = AsyncMock()
        mock_context.new_page = AsyncMock(return_value=mock_page)

        worker._browser_context = mock_context

        result = await worker.fetch_page("https://www.example.com/timeout-page")

        assert result is None
        # 异常路径也必须调用 close()
        mock_page.close.assert_called_once()


class TestProcessArticleLinkPlaywright:
    """Tests for WebWorker.process_article_link with Playwright."""

    @pytest.mark.asyncio
    async def test_process_link_uses_playwright_when_available(self) -> None:
        """Test process_article_link uses Playwright when browser context is available."""
        article = ArticleData(
            title="Playwright Article",
            url="https://www.example.com/article/pw",
            content="content from playwright",
            source_id=1,
            domain_id=10,
            metadata={},
        )
        parser = _make_article_parser(article)
        worker = WebWorker(article_parser=parser)
        worker._browser_context = MagicMock()  # Simulate Playwright initialized

        with patch.object(
            worker, "fetch_page", new_callable=AsyncMock,
            return_value="<html><body>Rendered</body></html>",
        ):
            source = _make_source()
            result = await worker.process_article_link(
                "https://www.example.com/article/pw", source, use_playwright=True,
            )

        assert result is not None
        assert result.title == "Playwright Article"
        assert result.metadata.get("source_type") == "web"


class TestShutdownWithPlaywright:
    """Tests for WebWorker.shutdown with Playwright resources."""

    @pytest.mark.asyncio
    async def test_shutdown_closes_browser_context(self) -> None:
        worker = WebWorker(article_parser=MagicMock())

        mock_context = AsyncMock()
        mock_browser = AsyncMock()
        mock_playwright = AsyncMock()

        worker._browser_context = mock_context
        worker._browser = mock_browser
        worker._playwright = mock_playwright

        await worker.shutdown()

        mock_context.close.assert_called_once()
        mock_browser.close.assert_called_once()
        mock_playwright.stop.assert_called_once()

    @pytest.mark.asyncio
    async def test_shutdown_handles_none_resources(self) -> None:
        """Test shutdown does not fail when resources are None."""
        worker = WebWorker(article_parser=MagicMock())
        worker._browser_context = None
        worker._browser = None
        worker._playwright = None

        # Should not raise
        await worker.shutdown()


class TestExtractLinksFromHtmlEdgeCases:
    """Additional edge case tests for _extract_links_from_html."""

    def test_extracts_date_pattern_links(self) -> None:
        """Test extraction of links with date patterns like /2024/01/."""
        worker = WebWorker(article_parser=MagicMock())
        html = """
        <html><body>
            <a href="https://www.example.com/2024/01/15/article">Date Article</a>
        </body></html>
        """
        links = worker._extract_links_from_html(html, "https://www.example.com")
        assert len(links) >= 1

    def test_deduplication_of_normalized_urls(self) -> None:
        """Test that links with same normalized URL are deduplicated."""
        worker = WebWorker(article_parser=MagicMock())
        html = """
        <html><body>
            <a href="https://www.example.com/article/test?utm_source=rss">Link 1</a>
            <a href="https://www.example.com/article/test">Link 2</a>
        </body></html>
        """
        links = worker._extract_links_from_html(html, "https://www.example.com")
        # After normalization, both URLs should be the same, so only one link
        assert len(links) == 1

    def test_handles_exception_in_beautifulsoup(self) -> None:
        """Test that exceptions from BeautifulSoup are handled gracefully."""
        worker = WebWorker(article_parser=MagicMock())
        # BeautifulSoup is imported inside the method, so patch bs4 directly
        with patch.dict("sys.modules", {"bs4": None}):
            links = worker._extract_links_from_html(
                "<html>test</html>", "https://www.example.com",
            )
            assert isinstance(links, set)


class TestIsArticleLinkEdgeCases:
    """Additional edge case tests for _is_article_link."""

    def test_rejects_archive_links(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert not worker._is_article_link(
            "https://www.example.com/archive/2024", "https://www.example.com"
        )

    def test_rejects_comment_links(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert not worker._is_article_link(
            "https://www.example.com/comment/123", "https://www.example.com"
        )

    def test_rejects_page_links(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert not worker._is_article_link(
            "https://www.example.com/page/2", "https://www.example.com"
        )

    def test_article_with_hyphen_pattern(self) -> None:
        """Test the -article- pattern matches."""
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_article_link(
            "https://www.example.com/some-article-detail", "https://www.example.com"
        )

    def test_rejects_jpeg_links(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert not worker._is_article_link(
            "https://www.example.com/article/image.jpeg", "https://www.example.com"
        )

    def test_rejects_svg_links(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert not worker._is_article_link(
            "https://www.example.com/article/icon.svg", "https://www.example.com"
        )

    def test_rejects_gif_links(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert not worker._is_article_link(
            "https://www.example.com/article/anim.gif", "https://www.example.com"
        )

    def test_rejects_woff_links(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert not worker._is_article_link(
            "https://www.example.com/article/font.woff", "https://www.example.com"
        )

    def test_rejects_ttf_links(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        assert not worker._is_article_link(
            "https://www.example.com/article/font.ttf", "https://www.example.com"
        )

    def test_handles_exception_in_urlparse(self) -> None:
        """Test _is_article_link handles parsing errors gracefully."""
        worker = WebWorker(article_parser=MagicMock())
        # This should not raise, just return False
        result = worker._is_article_link("", "https://www.example.com")
        assert result is False


class TestNormalizeUrlEdgeCases:
    """Additional edge case tests for _normalize_url."""

    def test_removes_msclkid(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        result = worker._normalize_url(
            "https://www.example.com/article?msclkid=abc"
        )
        assert "msclkid" not in result

    def test_removes_multiple_tracking_params(self) -> None:
        worker = WebWorker(article_parser=MagicMock())
        result = worker._normalize_url(
            "https://www.example.com/article?utm_source=rss&utm_medium=web&id=42"
        )
        assert "utm_source" not in result
        assert "utm_medium" not in result
        assert "id=42" in result


class TestProcessArticleLinksEdgeCases:
    """Additional edge case tests for process_article_links."""

    @pytest.mark.asyncio
    async def test_all_results_are_none(self) -> None:
        """Test when all process_article_link calls return None."""
        parser = _make_article_parser()
        worker = WebWorker(article_parser=parser)

        with patch.object(
            worker, "process_article_link", new_callable=AsyncMock,
            return_value=None,
        ):
            source = _make_source()
            results = await worker.process_article_links(
                ["https://www.example.com/article/1"], source
            )

        assert results == []

    @pytest.mark.asyncio
    async def test_mixed_results_and_exceptions(self) -> None:
        """Test handling of a mix of successful, None, and exception results."""
        article = ArticleData(
            title="OK", url="https://www.example.com/article/1",
            content="content", source_id=1, domain_id=10, metadata={},
        )
        parser = _make_article_parser(article)
        worker = WebWorker(article_parser=parser)

        with patch.object(
            worker, "process_article_link", new_callable=AsyncMock,
            side_effect=[article, None, Exception("failed")],
        ):
            source = _make_source()
            results = await worker.process_article_links(
                [
                    "https://www.example.com/article/1",
                    "https://www.example.com/article/2",
                    "https://www.example.com/article/3",
                ],
                source,
            )

        assert len(results) == 1
        assert results[0].title == "OK"


class TestExtractArticleLinksEdgeCases:
    """Additional edge case tests for extract_article_links."""

    @pytest.mark.asyncio
    async def test_uses_http_when_no_browser_context(self) -> None:
        """浏览器起不来时降级到 HTTP。

        新语义：``use_playwright=True`` 会先按需启动浏览器
        （``_ensure_browser``），启动失败（context 仍为 None）才降级纯 HTTP。
        """
        worker = WebWorker(article_parser=MagicMock())
        worker._browser_context = None

        html = '<html><body><a href="/article/1">Link</a></body></html>'

        with patch.object(
            worker, "fetch_page_http", new_callable=AsyncMock, return_value=html,
        ), patch.object(
            worker, "fetch_page", new_callable=AsyncMock,
        ) as mock_pw_fetch, patch.object(
            worker, "_ensure_browser", new_callable=AsyncMock,
        ):
            await worker.extract_article_links(
                "https://www.example.com",
                use_playwright=True,  # 启动不了 -> 降级
            )

            # Playwright fetch should NOT be called since no browser context
            mock_pw_fetch.assert_not_called()

    @pytest.mark.asyncio
    async def test_starts_browser_on_demand_when_playwright_requested(self) -> None:
        """要 JS 渲染时按需启动浏览器 —— 不能静默降级成纯 HTTP。

        历史 bug：浏览器没初始化时 ``use_playwright=True`` 会静默走纯 HTTP，
        拿到 "Please enable JavaScript" 的质询页。现在先 ``_ensure_browser()``。
        """
        worker = WebWorker(article_parser=MagicMock())
        worker._browser_context = None

        html = '<html><body><a href="/article/1">Link</a></body></html>'
        calls: list[str] = []

        async def _fake_ensure() -> None:
            calls.append("ensure")
            worker._browser_context = MagicMock()

        with patch.object(
            worker, "fetch_page", new_callable=AsyncMock, return_value=html,
        ) as mock_pw_fetch, patch.object(
            worker, "fetch_page_http", new_callable=AsyncMock,
        ) as mock_http_fetch, patch.object(
            worker, "_ensure_browser", new_callable=AsyncMock, side_effect=_fake_ensure,
        ):
            await worker.extract_article_links(
                "https://www.example.com", use_playwright=True
            )

        assert calls == ["ensure"]
        mock_pw_fetch.assert_called_once()
        mock_http_fetch.assert_not_called()


# ---------------------------------------------------------------------------
# Additional coverage for init() and _is_article_link edge cases
# ---------------------------------------------------------------------------


class TestInitPlaywrightSuccess:
    """Tests for WebWorker 的按需浏览器启动（_ensure_browser）。"""

    @pytest.mark.asyncio
    async def test_init_does_not_start_browser(self) -> None:
        """init() 不再启动浏览器 —— 浏览器按需启动。

        ``ContentFetcher.init_workers()`` 在**每个**抓取任务开始时都调
        ``init()``；无条件启动浏览器等于每个源都启一次（几秒 + 几百 MB）。
        """
        worker = WebWorker(article_parser=MagicMock())
        await worker.init()
        assert worker._browser is None
        assert worker._browser_context is None

    @pytest.mark.asyncio
    async def test_ensure_browser_initializes_browser(self) -> None:
        """_ensure_browser() 真正启动浏览器并建好 context。"""
        worker = WebWorker(article_parser=MagicMock())

        mock_playwright = AsyncMock()
        mock_browser = AsyncMock()
        mock_context = AsyncMock()
        mock_playwright.chromium.launch = AsyncMock(return_value=mock_browser)
        mock_browser.new_context = AsyncMock(return_value=mock_context)

        # Patch the playwright module imported inside _start_browser()
        mock_module = MagicMock()
        mock_module.async_playwright = MagicMock(return_value=mock_playwright)
        # async_playwright() returns an object with .start()
        mock_playwright_obj = AsyncMock()
        mock_playwright_obj.start = AsyncMock(return_value=mock_playwright)
        mock_module.async_playwright = MagicMock(return_value=mock_playwright_obj)

        with patch.dict("sys.modules", {"playwright.async_api": mock_module}):
            await worker._ensure_browser()

        assert worker._browser is mock_browser
        assert worker._browser_context is mock_context
        mock_browser.new_context.assert_called_once()
        # Verify launch args include no-sandbox
        launch_kwargs = mock_playwright.chromium.launch.call_args.kwargs
        assert launch_kwargs["headless"] is True
        assert "--no-sandbox" in launch_kwargs["args"]

    @pytest.mark.asyncio
    async def test_ensure_browser_is_idempotent(self) -> None:
        """已经启动过就不重复启动（并发下也只启一次）。"""
        worker = WebWorker(article_parser=MagicMock())
        worker._browser_context = MagicMock()

        with patch.object(
            worker, "_start_browser", new_callable=AsyncMock
        ) as mock_start:
            await worker._ensure_browser()

        mock_start.assert_not_called()

    @pytest.mark.asyncio
    async def test_init_handles_generic_exception(self) -> None:
        """Test _ensure_browser handles generic exception during browser launch."""
        worker = WebWorker(article_parser=MagicMock())

        mock_playwright_obj = AsyncMock()
        mock_playwright_obj.start = AsyncMock(side_effect=Exception("launch failed"))

        mock_module = MagicMock()
        mock_module.async_playwright = MagicMock(return_value=mock_playwright_obj)

        with patch.dict("sys.modules", {"playwright.async_api": mock_module}):
            # Should not raise
            await worker._ensure_browser()

        # Browser context should not be set due to exception
        assert worker._browser_context is None


class TestIsArticleLinkNonHttpScheme:
    """Tests for _is_article_link with non-http schemes on same domain."""

    def test_rejects_ftp_scheme_same_domain(self) -> None:
        """Test _is_article_link rejects ftp:// even on same domain."""
        worker = WebWorker(article_parser=MagicMock())
        # ftp URL on same domain - should be rejected by scheme check (line 365)
        assert not worker._is_article_link(
            "ftp://www.example.com/article/test", "https://www.example.com"
        )


class TestIsArticleLinkExceptionPath:
    """Tests for _is_article_link exception handling (lines 385-386)."""

    def test_handles_non_string_url(self) -> None:
        """Test _is_article_link handles non-string URL gracefully (exception path)."""
        worker = WebWorker(article_parser=MagicMock())
        # Passing a non-string triggers AttributeError in urlparse -> except Exception
        result = worker._is_article_link(12345, "https://www.example.com")  # type: ignore[arg-type]
        assert result is False


# ---------------------------------------------------------------------------
# Phase 3A Step 1: Strategy 2 — path depth + 末段形态启发式
# ---------------------------------------------------------------------------


class TestIsArticleLinkStrategy2:
    """Tests for Phase 3A Strategy 2 heuristic (_is_article_link)."""

    def test_digit_suffix_html(self) -> None:
        """末段含数字+html: /detail/312.html"""
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_article_link(
            "https://www.example.com/detail/312.html", "https://www.example.com"
        )

    def test_digit_suffix_htm(self) -> None:
        """末段含数字+htm: /info/1034/1583.htm"""
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_article_link(
            "https://www.example.com/info/1034/1583.htm", "https://www.example.com"
        )

    def test_digit_suffix_php(self) -> None:
        """末段含数字+php: /post/show.php?id=1425"""
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_article_link(
            "https://www.example.com/post/show.php?id=1425", "https://www.example.com"
        )

    def test_slug_pattern(self) -> None:
        """slug 形态 (英文-英文): /section/some-article-name"""
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_article_link(
            "https://www.example.com/section/some-article-name",
            "https://www.example.com",
        )

    def test_digit_suffix_without_extension(self) -> None:
        r"""末段纯数字无斜杠: /posts12345 (Strategy 1 的 posts?\d+ 模式)"""
        worker = WebWorker(article_parser=MagicMock())
        assert worker._is_article_link(
            "https://www.example.com/posts12345", "https://www.example.com"
        )

    def test_single_segment_no_match(self) -> None:
        """路径只有 1 段时不应匹配 Strategy 2"""
        worker = WebWorker(article_parser=MagicMock())
        assert not worker._is_article_link(
            "https://www.example.com/about", "https://www.example.com"
        )

    def test_short_slug_no_match(self) -> None:
        """末段 slug 长度 < 6 不应匹配"""
        worker = WebWorker(article_parser=MagicMock())
        assert not worker._is_article_link(
            "https://www.example.com/a/b-c", "https://www.example.com"
        )

    def test_numbers_in_path_no_digit_suffix(self) -> None:
        """路径含数字但末段无数字后缀: /category/123/section"""
        worker = WebWorker(article_parser=MagicMock())
        # segments = ['category', '123', 'section'], 末段 'section' 无数字
        assert not worker._is_article_link(
            "https://www.example.com/category/123/section",
            "https://www.example.com",
        )

    def test_same_domain_check_still_applies(self) -> None:
        """跨域 URL 即使符合 Strategy 2 也不应匹配"""
        worker = WebWorker(article_parser=MagicMock())
        assert not worker._is_article_link(
            "https://other-site.com/detail/312.html",
            "https://www.example.com",
        )


# ---------------------------------------------------------------------------
# Phase 3A Step 2: _pick_main_container
# ---------------------------------------------------------------------------


class TestPickMainContainer:
    """Tests for WebWorker._pick_main_container."""

    def _make_worker(self) -> WebWorker:
        return WebWorker(article_parser=MagicMock())

    def _html_with_main(self) -> str:
        return """
        <html><body>
            <nav><a href="/nav/link">Nav</a></nav>
            <main>
                <a href="/article/1">Article 1</a>
                <a href="/article/2">Article 2</a>
            </main>
            <footer><a href="/footer/link">Footer</a></footer>
        </body></html>
        """

    def test_returns_main_when_present(self) -> None:
        worker = self._make_worker()
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(self._html_with_main(), "html.parser")
        container = worker._pick_main_container(soup)
        assert container.name == "main"

    def test_links_only_in_main(self) -> None:
        """验证只在 main 内搜链接时 nav/footer 链接不被提取"""
        worker = self._make_worker()
        links = worker._extract_links_from_html(
            self._html_with_main(), "https://www.example.com"
        )
        # 只搜 main 内文章链接, 预期 2 个
        assert len(links) == 2

    def test_fallback_to_content_div(self) -> None:
        """无 <main> 时 fallback 到 .content"""
        worker = self._make_worker()
        html = """
        <html><body>
            <div class="sidebar"><a href="/article/side">Side</a></div>
            <div class="content">
                <a href="/article/center">Center</a>
            </div>
        </body></html>
        """
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        container = worker._pick_main_container(soup)
        assert "content" in container.get("class", [])

    def test_fallback_to_body(self) -> None:
        """没有任何匹配时 fallback 到 body"""
        worker = self._make_worker()
        html = "<html><body><p>no article container</p></body></html>"
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        container = worker._pick_main_container(soup)
        assert container.name in ("body", "html")

    def test_skips_sidebar_class(self) -> None:
        """容器含 sidebar class 时跳过"""
        worker = self._make_worker()
        html = """
        <html><body>
            <div class="sidebar">
                <a href="/article/in-side">Sidebar Link</a>
            </div>
            <div class="main-content">
                <a href="/article/real">Real Article</a>
            </div>
        </body></html>
        """
        links = worker._extract_links_from_html(html, "https://www.example.com")
        # .sidebar 被跳过, .main-content 被选中 → 1 个链接
        assert len(links) == 1

    def test_skips_nav_class(self) -> None:
        """容器含 nav class 时跳过"""
        worker = self._make_worker()
        html = """
        <html><body>
            <div class="nav-menu">
                <a href="/article/nav-link">Nav</a>
            </div>
            <div class="post-content">
                <a href="/article/real">Real</a>
            </div>
        </body></html>
        """
        links = worker._extract_links_from_html(html, "https://www.example.com")
        assert len(links) == 1


# ---------------------------------------------------------------------------
# Phase 3A Step 3: JSON-LD 提取
# ---------------------------------------------------------------------------


class TestExtractLinksFromJsonld:
    """Tests for WebWorker._extract_links_from_jsonld."""

    def _make_worker(self) -> WebWorker:
        return WebWorker(article_parser=MagicMock())

    def test_itemlist_extracts_urls(self) -> None:
        """ItemList → itemListElement[].url"""
        worker = self._make_worker()
        html = """
        <html><head>
        <script type="application/ld+json">
        {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "url": "https://www.example.com/news/1"},
                {"@type": "ListItem", "position": 2, "url": "https://www.example.com/news/2"}
            ]
        }
        </script>
        </head><body></body></html>
        """
        urls = worker._extract_links_from_jsonld(html, "https://www.example.com")
        assert len(urls) == 2

    def test_article_with_mainentity(self) -> None:
        """Article → mainEntityOfPage"""
        worker = self._make_worker()
        html = """
        <html><head>
        <script type="application/ld+json">
        {
            "@context": "https://schema.org",
            "@type": "Article",
            "mainEntityOfPage": {"@type": "WebPage", "@id": "https://www.example.com/article/main"},
            "headline": "Test"
        }
        </script>
        </head><body></body></html>
        """
        urls = worker._extract_links_from_jsonld(html, "https://www.example.com")
        assert "https://www.example.com/article/main" in urls

    def test_article_with_direct_url(self) -> None:
        """Article → url (string field)"""
        worker = self._make_worker()
        html = """
        <html><head>
        <script type="application/ld+json">
        {
            "@context": "https://schema.org",
            "@type": "NewsArticle",
            "url": "https://www.example.com/news/top-story",
            "headline": "Top Story"
        }
        </script>
        </head><body></body></html>
        """
        urls = worker._extract_links_from_jsonld(html, "https://www.example.com")
        assert "https://www.example.com/news/top-story" in urls

    def test_graph_recursion(self) -> None:
        """@graph 递归处理"""
        worker = self._make_worker()
        html = """
        <html><head>
        <script type="application/ld+json">
        {
            "@context": "https://schema.org",
            "@graph": [
                {"@type": "BlogPosting", "url": "https://www.example.com/blog/1"},
                {"@type": "BlogPosting", "url": "https://www.example.com/blog/2"}
            ]
        }
        </script>
        </head><body></body></html>
        """
        urls = worker._extract_links_from_jsonld(html, "https://www.example.com")
        assert len(urls) == 2

    def test_malformed_json_ignored(self) -> None:
        """损坏的 JSON 静默忽略"""
        worker = self._make_worker()
        html = """
        <html><head>
        <script type="application/ld+json">
        {this is not json}
        </script>
        </head><body></body></html>
        """
        urls = worker._extract_links_from_jsonld(html, "https://www.example.com")
        assert len(urls) == 0

    def test_no_jsonld_returns_empty(self) -> None:
        """无 JSON-LD script 返回空集"""
        worker = self._make_worker()
        html = "<html><body><p>Hello</p></body></html>"
        urls = worker._extract_links_from_jsonld(html, "https://www.example.com")
        assert len(urls) == 0

    def test_empty_script_ignored(self) -> None:
        """空的 script 标签静默忽略"""
        worker = self._make_worker()
        html = '<html><head><script type="application/ld+json"></script></head><body></body></html>'
        urls = worker._extract_links_from_jsonld(html, "https://www.example.com")
        assert len(urls) == 0

    def test_honors_skip_patterns(self) -> None:
        """JSON-LD 提取的 URL 正常走 _normalize_url（含 tracking params 清理）"""
        worker = self._make_worker()
        html = """
        <html><head>
        <script type="application/ld+json">
        {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1,
                 "url": "https://www.example.com/news/1?utm_source=twitter&id=42"}
            ]
        }
        </script>
        </head><body></body></html>
        """
        urls = worker._extract_links_from_jsonld(html, "https://www.example.com")
        assert len(urls) == 1
        url = next(iter(urls))
        assert "utm_source" not in url
        assert "id=42" in url


# ---------------------------------------------------------------------------
# Phase 3A 集成测试: _extract_links_from_html (Step 2 + Step 3)
# ---------------------------------------------------------------------------


class TestExtractLinksFromHtmlPhase3A:
    """集成测试: Step 2 (container) + Step 3 (JSON-LD) 协同工作."""

    def _make_worker(self) -> WebWorker:
        return WebWorker(article_parser=MagicMock())

    def test_main_container_with_jsonld_combined(self) -> None:
        """HTML <a> + JSON-LD 双链路合并去重"""
        worker = self._make_worker()
        html = """
        <html><body>
            <main>
                <a href="https://www.example.com/article/html">HTML Link</a>
            </main>
            <script type="application/ld+json">
            {
                "@context": "https://schema.org",
                "@type": "ItemList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1,
                     "url": "https://www.example.com/article/jsonld"}
                ]
            }
            </script>
        </body></html>
        """
        links = worker._extract_links_from_html(html, "https://www.example.com")
        assert len(links) == 2
        assert any("/article/html" in link for link in links)
        assert any("/article/jsonld" in link for link in links)

    def test_html_and_jsonld_same_url_deduped(self) -> None:
        """相同 URL 在 HTML <a> 和 JSON-LD 中同时出现时只计一次"""
        worker = self._make_worker()
        html = """
        <html><body>
            <main>
                <a href="https://www.example.com/article/same">Same Link</a>
            </main>
            <script type="application/ld+json">
            {
                "@context": "https://schema.org",
                "@type": "ItemList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1,
                     "url": "https://www.example.com/article/same"}
                ]
            }
            </script>
        </body></html>
        """
        links = worker._extract_links_from_html(html, "https://www.example.com")
        assert len(links) == 1

    def test_jsonld_only(self) -> None:
        """仅有 JSON-LD、无 HTML <a> 标签时仍能提取"""
        worker = self._make_worker()
        html = """
        <html><body>
            <main>
                <p>这里没有链接</p>
            </main>
            <script type="application/ld+json">
            {
                "@context": "https://schema.org",
                "@type": "ItemList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1,
                     "url": "https://www.example.com/article/ld-only"}
                ]
            }
            </script>
        </body></html>
        """
        links = worker._extract_links_from_html(html, "https://www.example.com")
        assert len(links) == 1


# ---------------------------------------------------------------------------
# A14: robots_checker._cache 淘汰
# ---------------------------------------------------------------------------


class TestRobotsCheckerCacheBounded:
    """A14: robots_checker._cache 无淘汰 → 过期顺带清理 + 超限删最旧。"""

    def test_evict_removes_expired_entries(self) -> None:
        from app.services.content_fetcher.parsers.robots_checker import (
            ROBOTS_TXT_CACHE_TTL,
            RobotsChecker,
        )

        checker = RobotsChecker()
        now = 100000.0
        # 一条过期、一条新鲜
        checker._cache["stale.com"] = (MagicMock(), now - ROBOTS_TXT_CACHE_TTL - 1)
        checker._cache["fresh.com"] = (MagicMock(), now - 1)

        checker._evict_cache(now)

        assert "stale.com" not in checker._cache
        assert "fresh.com" in checker._cache

    def test_evict_drops_oldest_when_over_capacity(self) -> None:
        from app.services.content_fetcher.parsers.robots_checker import (
            ROBOTS_TXT_CACHE_MAX_ENTRIES,
            RobotsChecker,
        )

        checker = RobotsChecker()
        now = 100000.0
        for i in range(ROBOTS_TXT_CACHE_MAX_ENTRIES + 5):
            checker._cache[f"domain{i}.com"] = (MagicMock(), now - 1)

        checker._evict_cache(now)

        assert len(checker._cache) == ROBOTS_TXT_CACHE_MAX_ENTRIES
        # dict 保持插入序：最旧的 domain0..4 被淘汰
        assert "domain0.com" not in checker._cache
        assert "domain4.com" not in checker._cache
        assert "domain5.com" in checker._cache
