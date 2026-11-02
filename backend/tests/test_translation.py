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
