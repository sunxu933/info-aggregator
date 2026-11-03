"""回填发布日期任务的回归测试。

重点锁住一个曾经真实存在的空转缺陷：候选查询是「published_at IS NULL 按 id
排序」，取不到日期的文章会永远排在队头被每小时重抓一次（实测连续 9 小时
0/100，后面几千篇轮不到）。修复靠 ``articles.published_at_checked_at``：
每篇文章无论成功失败都落「已尝试」标记，重试要走窗口。
"""
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source
from app.tasks.fetch_tasks import (
    _backfill_published_dates_async,
    backfill_published_dates_task,
)


def _make_db_context_patch(db_session):
    """Create a patch for get_db_context that yields the test db_session."""

    @asynccontextmanager
    async def _mock_get_db_context():
        yield db_session

    return _mock_get_db_context


class _FakeResponse:
    """最小 httpx.Response 替身。"""

    def __init__(self, text: str, status_code: int = 200):
        self.text = text
        self.status_code = status_code
        self.encoding = "utf-8"
        self.apparent_encoding = "utf-8"


def _fake_client(pages: dict[str, str], requested: list[str]):
    """构造一个按 URL 返回固定 HTML 的 httpx.AsyncClient 替身。

    ``requested`` 会被填入真正请求过的 URL —— 断言"哪些文章被抓过"靠它。
    """

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, url, *args, **kwargs):
            requested.append(url)
            if url in pages:
                return _FakeResponse(pages[url])
            raise TimeoutError(f"no route for {url}")

    return _FakeClient


def _no_date_extractor():
    """patch 用的 extractor：永远抽不到日期。"""
    return patch(
        "app.services.content_fetcher.parsers.article_parser."
        "ArticleParser.extract_metadata",
        return_value={},
    )


async def _make_source(db_session, name: str = "web source") -> Source:
    domain = Domain(name=f"{name} domain")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        domain_id=domain.id,
        name=name,
        url="https://example.com",
        source_type="web",
        fetch_strategy="web_scrape",
        status="active",
        is_active=True,
    )
    db_session.add(source)
    await db_session.flush()
    return source


async def _make_article(
    db_session,
    source: Source,
    url: str,
    *,
    published_at: datetime | None = None,
    checked_at: datetime | None = None,
    is_deleted: bool = False,
    is_duplicate: bool = False,
) -> Article:
    article = Article(
        source_id=source.id,
        title=f"article {url}",
        url=url,
        content="x" * 500,
        excerpt="excerpt",
        published_at=published_at,
        fetched_at=datetime.now(UTC).replace(tzinfo=None),
        published_at_checked_at=checked_at,
        is_deleted=is_deleted,
        is_duplicate=is_duplicate,
    )
    db_session.add(article)
    await db_session.flush()
    return article


@pytest.mark.unit
class TestBackfillPublishedDates:
    """回填任务：候选选择 + 日期写回。"""

    @pytest.mark.asyncio
    async def test_fills_date_when_extractor_returns_one(self, db_session):
        """能抽出日期时要写回 published_at。"""
        source = await _make_source(db_session)
        article = await _make_article(db_session, source, "https://example.com/a1")

        found = datetime(2026, 3, 4, 5, 6, 7)
        requested: list[str] = []
        with (
            patch(
                "app.tasks.fetch_tasks.get_db_context",
                _make_db_context_patch(db_session),
            ),
            patch(
                "httpx.AsyncClient",
                _fake_client({"https://example.com/a1": "<html></html>"}, requested),
            ),
            patch(
                "app.services.content_fetcher.parsers.article_parser."
                "ArticleParser.extract_metadata",
                return_value={"published_at": found},
            ),
        ):
            result = await _backfill_published_dates_async(10)

        assert result["success"] is True
        assert result["filled"] == 1
        await db_session.refresh(article)
        assert article.published_at == found
        assert article.published_at_checked_at is not None

    @pytest.mark.asyncio
    async def test_marks_attempt_even_when_no_date_found(self, db_session):
        """抽不到日期也必须落「已尝试」标记 —— 否则队头永远轮不到后面的。"""
        source = await _make_source(db_session)
        article = await _make_article(db_session, source, "https://example.com/a2")

        requested: list[str] = []
        with (
            patch(
                "app.tasks.fetch_tasks.get_db_context",
                _make_db_context_patch(db_session),
            ),
            patch(
                "httpx.AsyncClient",
                _fake_client({"https://example.com/a2": "<html></html>"}, requested),
            ),
            _no_date_extractor(),
        ):
            result = await _backfill_published_dates_async(10)

        assert result["filled"] == 0
        assert result["still_missing"] == 1
        await db_session.refresh(article)
        assert article.published_at is None
        assert article.published_at_checked_at is not None

    @pytest.mark.asyncio
    async def test_recently_checked_article_is_not_retried(self, db_session):
        """刚试过的文章下一轮不再被抓 —— 这就是空转的修复点。"""
        source = await _make_source(db_session)
        article = await _make_article(
            db_session,
            source,
            "https://example.com/a3",
            checked_at=datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=1),
        )

        requested: list[str] = []
        with (
            patch(
                "app.tasks.fetch_tasks.get_db_context",
                _make_db_context_patch(db_session),
            ),
            patch("httpx.AsyncClient", _fake_client({}, requested)),
            _no_date_extractor(),
        ):
            result = await _backfill_published_dates_async(10)

        assert result["processed"] == 0
        assert requested == []
        await db_session.refresh(article)
        # 标记没被刷新 —— 说明这一轮根本没碰它
        assert article.published_at_checked_at is not None

    @pytest.mark.asyncio
    async def test_stale_checked_article_is_retried_after_window(self, db_session):
        """超过重试窗口的文章允许再试一次。"""
        source = await _make_source(db_session)
        article = await _make_article(
            db_session,
            source,
            "https://example.com/a4",
            checked_at=datetime.now(UTC).replace(tzinfo=None) - timedelta(days=30),
        )

        found = datetime(2026, 1, 2, 3, 4, 5)
        requested: list[str] = []
        with (
            patch(
                "app.tasks.fetch_tasks.get_db_context",
                _make_db_context_patch(db_session),
            ),
            patch(
                "httpx.AsyncClient",
                _fake_client({"https://example.com/a4": "<html></html>"}, requested),
            ),
            patch(
                "app.services.content_fetcher.parsers.article_parser."
                "ArticleParser.extract_metadata",
                return_value={"published_at": found},
            ),
        ):
            result = await _backfill_published_dates_async(10)

        assert result["filled"] == 1
        assert requested == ["https://example.com/a4"]
        await db_session.refresh(article)
        assert article.published_at == found

    @pytest.mark.asyncio
    async def test_untried_articles_are_picked_before_stale_ones(self, db_session):
        """候选排序：没试过的优先，其次是最久没试过的。"""
        source = await _make_source(db_session)
        stale = await _make_article(
            db_session,
            source,
            "https://example.com/stale",
            checked_at=datetime.now(UTC).replace(tzinfo=None) - timedelta(days=30),
        )
        untried = await _make_article(db_session, source, "https://example.com/untried")

        requested: list[str] = []
        with (
            patch(
                "app.tasks.fetch_tasks.get_db_context",
                _make_db_context_patch(db_session),
            ),
            patch(
                "httpx.AsyncClient",
                _fake_client(
                    {
                        "https://example.com/stale": "<html></html>",
                        "https://example.com/untried": "<html></html>",
                    },
                    requested,
                ),
            ),
            _no_date_extractor(),
        ):
            result = await _backfill_published_dates_async(1)

        assert result["processed"] == 1
        assert requested == ["https://example.com/untried"]
        await db_session.refresh(untried)
        await db_session.refresh(stale)
        assert untried.published_at_checked_at is not None
        # 旧的标记还在（30 天前），本轮没碰它
        assert stale.published_at_checked_at is not None
        assert stale.published_at_checked_at < datetime.now(UTC).replace(tzinfo=None)

    @pytest.mark.asyncio
    async def test_deleted_and_duplicate_articles_are_skipped(self, db_session):
        """软删除 / 已判重的条目不参与回填。"""
        source = await _make_source(db_session)
        deleted = await _make_article(
            db_session, source, "https://example.com/del", is_deleted=True
        )
        dup = await _make_article(
            db_session, source, "https://example.com/dup", is_duplicate=True
        )

        requested: list[str] = []
        with (
            patch(
                "app.tasks.fetch_tasks.get_db_context",
                _make_db_context_patch(db_session),
            ),
            patch("httpx.AsyncClient", _fake_client({}, requested)),
            _no_date_extractor(),
        ):
            result = await _backfill_published_dates_async(10)

        assert result["processed"] == 0
        await db_session.refresh(deleted)
        await db_session.refresh(dup)
        assert deleted.published_at_checked_at is None
        assert dup.published_at_checked_at is None

    @pytest.mark.asyncio
    async def test_rss_sources_are_not_touched(self, db_session):
        """RSS 来源几乎不缺日期，不参与 web_scrape 回填。"""
        domain = Domain(name="rss domain")
        db_session.add(domain)
        await db_session.flush()
        source = Source(
            domain_id=domain.id,
            name="rss source",
            url="https://example.com",
            source_type="rss",
            fetch_strategy="rss",
            status="active",
            is_active=True,
        )
        db_session.add(source)
        await db_session.flush()
        article = await _make_article(db_session, source, "https://example.com/feed-item")

        requested: list[str] = []
        with (
            patch(
                "app.tasks.fetch_tasks.get_db_context",
                _make_db_context_patch(db_session),
            ),
            patch("httpx.AsyncClient", _fake_client({}, requested)),
            _no_date_extractor(),
        ):
            result = await _backfill_published_dates_async(10)

        assert result["processed"] == 0
        await db_session.refresh(article)
        assert article.published_at_checked_at is None

    @pytest.mark.asyncio
    async def test_budget_stops_the_run(self, db_session, monkeypatch):
        """单轮墙钟预算用尽就收手，不能把 worker 占满。"""
        from app.core.config import settings

        monkeypatch.setattr(settings, "published_date_backfill_max_seconds", 0)
        source = await _make_source(db_session)
        article = await _make_article(db_session, source, "https://example.com/budget")

        requested: list[str] = []
        with (
            patch(
                "app.tasks.fetch_tasks.get_db_context",
                _make_db_context_patch(db_session),
            ),
            patch("httpx.AsyncClient", _fake_client({}, requested)),
            _no_date_extractor(),
        ):
            result = await _backfill_published_dates_async(10)

        assert result["budget_hit"] is True
        assert result["processed"] == 0
        await db_session.refresh(article)
        assert article.published_at_checked_at is None

    @pytest.mark.asyncio
    async def test_failed_fetch_still_marks_attempt(self, db_session):
        """网络异常（连不上）也必须落标记，否则死链会永远霸占队头。"""
        source = await _make_source(db_session)
        article = await _make_article(db_session, source, "https://example.com/dead")

        requested: list[str] = []
        with (
            patch(
                "app.tasks.fetch_tasks.get_db_context",
                _make_db_context_patch(db_session),
            ),
            patch("httpx.AsyncClient", _fake_client({}, requested)),
            _no_date_extractor(),
        ):
            result = await _backfill_published_dates_async(10)

        assert result["processed"] == 1
        assert result["filled"] == 0
        await db_session.refresh(article)
        assert article.published_at_checked_at is not None


@pytest.mark.unit
class TestBackfillPublishedDatesTask:
    """任务入口：默认批量来自配置，异常不外泄。"""

    def test_default_limit_comes_from_settings(self, monkeypatch):
        from app.core.config import settings

        monkeypatch.setattr(settings, "published_date_backfill_batch_size", 7)
        captured: dict[str, int] = {}

        async def _fake_async(limit: int):
            captured["limit"] = limit
            return {"success": True}

        with patch(
            "app.tasks.fetch_tasks._backfill_published_dates_async",
            side_effect=_fake_async,
        ):
            result = backfill_published_dates_task()

        assert captured["limit"] == 7
        assert result["success"] is True

    def test_error_is_captured(self):
        async def _boom(limit: int):
            raise RuntimeError("boom")

        with patch(
            "app.tasks.fetch_tasks._backfill_published_dates_async",
            side_effect=_boom,
        ):
            result = backfill_published_dates_task(limit=3)

        assert result["success"] is False
        assert "boom" in result["error"]


@pytest.mark.unit
class TestBeatSchedule:
    """beat 派发约定：kwargs 必须在顶层，否则任务永远不被派发。"""

    def test_backfill_entry_has_top_level_kwargs(self):
        from app.tasks.celery_app import celery_app

        entry = celery_app.conf.beat_schedule["backfill-published-dates"]
        assert "kwargs" in entry
        assert "limit" in entry["kwargs"]
        assert "kwargs" not in entry.get("options", {})


@pytest.mark.unit
class TestModelField:
    """模型字段与迁移对齐。"""

    def test_article_has_checked_at_column(self):
        assert "published_at_checked_at" in Article.__table__.columns

    def test_checked_at_is_nullable(self):
        assert Article.__table__.columns["published_at_checked_at"].nullable is True
