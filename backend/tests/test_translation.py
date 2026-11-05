"""翻译服务的单元测试。"""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.translation.translator import (
    _extract_json,
    detect_source_lang,
    needs_translation,
    translate_article,
)


@pytest.mark.unit
class TestNeedsTranslation:
    """是否需要翻译的判定。"""

    def test_english_title_needs_translation(self) -> None:
        assert needs_translation("Build a Large Language Model From Scratch") is True

    def test_chinese_title_does_not(self) -> None:
        assert needs_translation("住房城乡建设部关于印发管理办法的通知") is False

    def test_already_translated_is_skipped(self) -> None:
        assert needs_translation("Some English Title", title_zh="已有译文") is False

    def test_empty_title_does_not(self) -> None:
        assert needs_translation("") is False
        assert needs_translation(None) is False

    def test_mixed_title_counts_as_chinese(self) -> None:
        """标题里只要有中文就算中文（哪怕夹杂英文）。"""
        assert needs_translation("OpenAI 发布 GPT-5 模型") is False


@pytest.mark.unit
class TestDetectSourceLang:
    def test_chinese(self) -> None:
        assert detect_source_lang("住房政策") == "zh"

    def test_english(self) -> None:
        assert detect_source_lang("Housing policy update") == "en"

    def test_unknown(self) -> None:
        assert detect_source_lang("") == "unknown"


@pytest.mark.unit
class TestExtractJson:
    """模型输出可能是围栏 JSON，也可能前后带一句话。"""

    def test_plain_json(self) -> None:
        data = _extract_json('{"title": "标题", "excerpt": "摘要"}')
        assert data["title"] == "标题"

    def test_markdown_fence(self) -> None:
        raw = '```json\n{"title": "标题", "excerpt": "摘要"}\n```'
        assert _extract_json(raw)["title"] == "标题"

    def test_surrounding_prose(self) -> None:
        raw = '好的，翻译结果如下：\n{"title": "标题", "excerpt": "摘要"}\n希望有帮助。'
        assert _extract_json(raw)["title"] == "标题"

    def test_no_json_raises(self) -> None:
        with pytest.raises(ValueError):
            _extract_json("这里没有 JSON")


@pytest.mark.unit
class TestTranslateArticle:
    """单篇翻译。"""

    @pytest.mark.asyncio
    async def test_translates_title_and_excerpt(self) -> None:
        llm = MagicMock()
        llm.chat = AsyncMock(
            return_value='{"title": "住房政策更新", "excerpt": "这是摘要"}'
        )

        result = await translate_article(
            "Housing policy update", "Some summary", client=llm
        )

        assert result["title"] == "住房政策更新"
        assert result["excerpt"] == "这是摘要"
        assert result["source_lang"] == "en"

        # 提示词里必须带上原文
        prompt = llm.chat.call_args[0][0]
        assert "Housing policy update" in prompt
        assert "Some summary" in prompt

    @pytest.mark.asyncio
    async def test_empty_excerpt_allowed(self) -> None:
        llm = MagicMock()
        llm.chat = AsyncMock(return_value='{"title": "标题", "excerpt": ""}')

        result = await translate_article("English title", None, client=llm)

        assert result["title"] == "标题"
        assert result["excerpt"] == ""

    @pytest.mark.asyncio
    async def test_missing_title_raises(self) -> None:
        llm = MagicMock()
        llm.chat = AsyncMock(return_value='{"excerpt": "只有摘要"}')

        with pytest.raises(ValueError):
            await translate_article("English", "summary", client=llm)

    @pytest.mark.asyncio
    async def test_long_excerpt_is_truncated(self) -> None:
        """超长摘要要截断，否则一次请求的 token 会失控。"""
        llm = MagicMock()
        llm.chat = AsyncMock(return_value='{"title": "标题", "excerpt": ""}')

        long_excerpt = "x" * 5000
        await translate_article("English", long_excerpt, client=llm)

        prompt = llm.chat.call_args[0][0]
        assert "x" * 5000 not in prompt
        assert len(prompt) < 2000


@pytest.mark.unit
class TestTranslationQuota:
    """日配额：翻译不能把评分的日配额吃光。"""

    @pytest.mark.asyncio
    async def test_daily_limit_blocks_round(self, db_session) -> None:
        from contextlib import asynccontextmanager

        from app.services.translation import service

        @asynccontextmanager
        async def _mock_ctx():
            yield db_session

        redis = MagicMock()
        redis.get = AsyncMock(return_value="200")  # 今天已用满
        redis.aclose = AsyncMock()

        with patch.object(service, "get_db_context", _mock_ctx), patch.object(
            service.settings, "translation_daily_limit", 200
        ):
            result = await service.translate_pending_articles(
                limit=10, redis_client=redis
            )

        assert result["success"] is True
        assert result["translated"] == 0
        assert "limit" in result["message"].lower()

    @pytest.mark.asyncio
    async def test_zero_limit_means_unlimited(self, db_session) -> None:
        from contextlib import asynccontextmanager

        from app.services.translation import service

        @asynccontextmanager
        async def _mock_ctx():
            yield db_session

        redis = MagicMock()
        redis.get = AsyncMock(return_value="0")
        redis.incrby = AsyncMock()
        redis.expire = AsyncMock()

        with patch.object(service, "get_db_context", _mock_ctx), patch.object(
            service.settings, "translation_daily_limit", 0
        ):
            result = await service.translate_pending_articles(
                limit=10, redis_client=redis
            )

        assert result["success"] is True
        assert result["daily_limit"] == 0

    @pytest.mark.asyncio
    async def test_chinese_articles_are_marked_decided(self, db_session) -> None:
        """中文文章要被标记成"已处理"，否则永远挡在扫描队列前面。

        实测：早期几千篇中文文章把后面的英文文章全堵死了，翻译任务直接
        报 "Nothing to translate"，而当时还有 1500+ 篇英文文章没翻。
        """
        from contextlib import asynccontextmanager

        from sqlalchemy import select

        from app.models.article import Article
        from app.services.translation import service

        @asynccontextmanager
        async def _mock_ctx():
            yield db_session

        db_session.add(
            Article(
                id=99001,
                domain_id=1,
                source_id=1,
                title="住房城乡建设部关于印发管理办法的通知",
                url="https://example.com/zh/99001",
                content="内容",
                processing_status="stage1_completed",
                translation_checked=False,
            )
        )
        await db_session.commit()

        redis = MagicMock()
        redis.get = AsyncMock(return_value="0")
        redis.incrby = AsyncMock()
        redis.expire = AsyncMock()

        with patch.object(service, "get_db_context", _mock_ctx), patch.object(
            service.settings, "translation_daily_limit", 0
        ):
            result = await service.translate_pending_articles(
                limit=10, redis_client=redis
            )

        assert result["translated"] == 0
        assert result["skipped"] == 1

        await db_session.refresh(
            (await db_session.execute(
                select(Article).where(Article.id == 99001)
            )).scalar_one()
        )
        row = (
            await db_session.execute(select(Article).where(Article.id == 99001))
        ).scalar_one()
        assert row.translation_checked is True
        assert row.title_zh is None


@pytest.mark.unit
class TestSearchFindsTranslation:
    """搜索要能搜到译文 —— 内容流显示的是译文，用户按中文找。"""

    @pytest.mark.asyncio
    async def test_translation_columns_are_searchable(self, db_session) -> None:
        from sqlalchemy import select

        from app.models.article import Article

        db_session.add(
            Article(
                id=911,
                source_id=1,
                domain_id=1,
                title="How AI Will Change Chip Design",
                title_zh="AI将如何改变芯片设计",
                excerpt="An English excerpt.",
                excerpt_zh="一段中文摘要。",
                url="https://example.com/trans/911",
                content="English body",
                processing_status="stage1_completed",
                translation_checked=True,
            )
        )
        await db_session.commit()

        hits = (
            await db_session.execute(
                select(Article.id).where(Article.title_zh.ilike("%芯片设计%"))
            )
        ).all()
        assert [h[0] for h in hits] == [911]


@pytest.mark.unit
class TestBeatSchedule:
    """beat 必须注册翻译任务。"""

    def test_translation_task_registered(self) -> None:
        from app.tasks.celery_app import celery_app

        schedule = celery_app.conf.beat_schedule
        assert "translate-pending-articles" in schedule
        entry = schedule["translate-pending-articles"]
        assert (
            entry["task"]
            == "app.tasks.translation_tasks.translate_pending_articles_task"
        )

    def test_task_arguments_live_in_top_level_kwargs(self) -> None:
        """任务参数必须在顶层 kwargs，放进 options 里任务根本不会被派发。

        Celery 的 beat 入口是 ``apply_async(args, kwargs, **options)`` ——
        options 里再带一个 "kwargs" 键就会抛
        ``Task.apply_async() got multiple values for argument 'kwargs'``，
        beat 每次都报 "Couldn't apply scheduled task"，任务一次都没跑过。
        """
        from app.tasks.celery_app import celery_app

        schedule = celery_app.conf.beat_schedule
        for name in (
            "translate-pending-articles",
            "backfill-published-dates",
            "monitor-cleanup-daily",
        ):
            entry = schedule[name]
            assert "kwargs" not in entry.get("options", {}), (
                f"{name}: kwargs must not live in options"
            )
            assert "kwargs" in entry, f"{name}: kwargs must be top-level"
