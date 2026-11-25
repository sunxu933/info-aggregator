"""Top20 高频刷新（fast-track）的测试。

背景：beat 的 Top20 生成只有每天 01:00 一次（generate-top20-daily）。
"及时了解各地房地产新政"要求新政抓进来后榜单立刻跟上，所以给时效敏感域
开快车道（refresh_fast_track_top20_task，默认每 30 分钟）。

不配置时必须完全空转 —— 其余 6 个域的行为一个字都不能变。
"""
from datetime import date as date_cls
from unittest.mock import patch

import pytest


def _make_db_context_patch(db_session):
    """Create a patch for get_db_context that yields the test db_session."""
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _mock_get_db_context():
        yield db_session

    return _mock_get_db_context


@pytest.mark.unit
class TestFastTrackDomainIdParsing:
    """配置解析：非法项跳过而不是让整个 beat 任务失败。"""

    def test_empty_setting_yields_no_domains(self) -> None:
        from app.tasks.scoring_tasks import _parse_fast_track_domain_ids

        with patch("app.tasks.scoring_tasks.settings") as mock_settings:
            mock_settings.top20_fast_track_domain_ids = ""
            assert _parse_fast_track_domain_ids() == []
            mock_settings.top20_fast_track_domain_ids = "   "
            assert _parse_fast_track_domain_ids() == []

    def test_single_and_multiple_ids(self) -> None:
        from app.tasks.scoring_tasks import _parse_fast_track_domain_ids

        with patch("app.tasks.scoring_tasks.settings") as mock_settings:
            mock_settings.top20_fast_track_domain_ids = "23"
            assert _parse_fast_track_domain_ids() == [23]
            mock_settings.top20_fast_track_domain_ids = "21, 22 ,23"
            assert _parse_fast_track_domain_ids() == [21, 22, 23]

    def test_invalid_entries_are_skipped(self) -> None:
        """写错的项跳过，其余照常生效。"""
        from app.tasks.scoring_tasks import _parse_fast_track_domain_ids

        with patch("app.tasks.scoring_tasks.settings") as mock_settings:
            mock_settings.top20_fast_track_domain_ids = "21,abc,22, ,23"
            assert _parse_fast_track_domain_ids() == [21, 22, 23]


@pytest.mark.unit
class TestRefreshFastTrackTop20:
    """刷新任务本身的行为。"""

    def test_no_domains_configured_is_noop(self) -> None:
        """未配置时直接空转，不碰任何域。"""
        from app.tasks.scoring_tasks import refresh_fast_track_top20_task

        with patch("app.tasks.scoring_tasks._parse_fast_track_domain_ids", return_value=[]):
            result = refresh_fast_track_top20_task()

        assert result["success"] is True
        assert result["domains_processed"] == 0

    @pytest.mark.asyncio
    async def test_aggregates_before_ranking(self, db_session) -> None:
        """聚合必须先于排序 —— 两个独立消息在多 worker 上可能乱序。"""
        from app.tasks.scoring_tasks import _refresh_top20_for_domain

        calls: list[str] = []

        async def _fake_aggregate(domain_id, date, **kwargs):
            calls.append("aggregate")
            return {"articles_updated": 7}

        async def _fake_top20(domain_id, date, **kwargs):
            calls.append("top20")
            return {"success": True, "top20_count": 3}

        with patch(
            "app.tasks.scoring_tasks._aggregate_scores_async", _fake_aggregate
        ), patch("app.tasks.scoring_tasks._generate_top20_async", _fake_top20):
            result = await _refresh_top20_for_domain(23, None)

        assert calls == ["aggregate", "top20"]
        assert result["aggregated"] == 7
        assert result["top20_count"] == 3
        assert result["success"] is True

    @pytest.mark.asyncio
    async def test_fast_track_recomputes_timeliness(self) -> None:
        """fast-track 必须按时效性重算排序。

        p1_raw_score 存的是首次评分那天的时效性，昨天"今天发布"的文章
        会一直压着今天新抓的政策。刻度统一后聚合只认精排过的文章
        （不再有 include_stage1_only 口径）。
        """
        from app.tasks.scoring_tasks import _refresh_top20_for_domain

        seen: dict[str, object] = {}

        async def _fake_aggregate(domain_id, date, **kwargs):
            seen.update(kwargs)
            return {"articles_updated": 1}

        async def _fake_top20(domain_id, date, **kwargs):
            return {"success": True, "top20_count": 1}

        with patch(
            "app.tasks.scoring_tasks._aggregate_scores_async", _fake_aggregate
        ), patch("app.tasks.scoring_tasks._generate_top20_async", _fake_top20):
            await _refresh_top20_for_domain(23, None)

        assert "include_stage1_only" not in seen      # 双刻度口径已移除
        assert seen.get("recompute_timeliness") is True

    @pytest.mark.asyncio
    async def test_fast_track_uses_rolling_window(self) -> None:
        """榜单要保留最近几天的新政，不能只留当天评分的。

        ``score_date`` 记的是**首次评分那天**，严格按当天取时，
        时效敏感域的榜单隔天就只剩两三篇（实测策展后只剩 3 篇）。
        """
        from app.tasks.scoring_tasks import (
            TOP20_ROLLING_WINDOW_DAYS,
            _refresh_top20_for_domain,
        )

        seen: dict[str, object] = {}

        async def _fake_aggregate(domain_id, date, **kwargs):
            return {"articles_updated": 1}

        async def _fake_top20(domain_id, date, **kwargs):
            seen.update(kwargs)
            return {"success": True, "top20_count": 1}

        with patch(
            "app.tasks.scoring_tasks._aggregate_scores_async", _fake_aggregate
        ), patch("app.tasks.scoring_tasks._generate_top20_async", _fake_top20):
            await _refresh_top20_for_domain(23, None)

        assert seen.get("rolling_days") == TOP20_ROLLING_WINDOW_DAYS
        assert TOP20_ROLLING_WINDOW_DAYS > 0

    @pytest.mark.asyncio
    async def test_one_domain_failure_does_not_stop_others(self) -> None:
        """单个域失败不影响其他域 —— 政策域挂了不能让别的域也刷不了。"""
        from app.tasks.scoring_tasks import _refresh_fast_track_top20_async

        async def _fake_refresh(domain_id, date):
            if domain_id == 21:
                raise RuntimeError("boom")
            return {
                "domain_id": domain_id,
                "aggregated": 1,
                "top20_count": 1,
                "success": True,
            }

        with patch("app.tasks.scoring_tasks._refresh_top20_for_domain", _fake_refresh):
            result = await _refresh_fast_track_top20_async([21, 22], None)

        assert result["success"] is True
        assert result["domains_processed"] == 2
        assert result["domains_succeeded"] == 1
        assert result["per_domain"][0]["success"] is False
        assert "boom" in result["per_domain"][0]["error"]
        assert result["per_domain"][1]["success"] is True

    def test_task_error_path_returns_failure_dict(self) -> None:
        from app.tasks.scoring_tasks import refresh_fast_track_top20_task

        with patch(
            "app.tasks.scoring_tasks._parse_fast_track_domain_ids", return_value=[23]
        ), patch(
            "app.tasks.scoring_tasks.asyncio.run", side_effect=RuntimeError("boom")
        ):
            result = refresh_fast_track_top20_task()

        assert result["success"] is False
        assert "boom" in result["error"]


@pytest.mark.unit
class TestStage1OnlyLegacyCleanup:
    """刻度统一 (2026-11-25): 只有阶段一分数的文章不再持有 final。

    旧口径曾给它们 final = p1 兜底, 与精排过的 0.3*p1+0.7*p2 不可比
    (榜单前排=被 LLM 看过的而非更好的)。聚合现在每轮主动清掉这类
    旧刻度残留 (stale_stage1_only_cleared), 迁移不依赖一次性脚本。
    """

    @staticmethod
    async def _seed(db_session, domain_id: int, source_id: int, article_id: int):
        from app.models.article import Article
        from app.models.domain import Domain
        from app.models.source import Source

        db_session.add(Domain(id=domain_id, name=f"聚合口径测试{domain_id}"))
        db_session.add(
            Source(
                id=source_id,
                domain_id=domain_id,
                name="测试源",
                url=f"https://example.com/policy/{source_id}",
                source_type="web",
                status="active",
                is_active=True,
                consecutive_failures=0,
            )
        )
        await db_session.flush()
        article = Article(
            id=article_id,
            source_id=source_id,
            domain_id=domain_id,
            title="只有阶段一分数的政策",
            url=f"https://example.com/policy/{article_id}",
            content="内容",
            processing_status="stage1_completed",
            p1_raw_score=0.8,
            p2_raw_score=None,
            score_date=date_cls(2026, 11, 2),
        )
        db_session.add(article)
        await db_session.commit()
        return article

    @pytest.mark.asyncio
    async def test_default_excludes_stage1_only_articles(self, db_session) -> None:
        from sqlalchemy import select

        from app.models.article import Article
        from app.tasks.scoring_tasks import _aggregate_scores_async

        await self._seed(db_session, 901, 9101, 9001)

        with patch(
            "app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)
        ):
            result = await _aggregate_scores_async(901, "2026-11-02")

        assert result["articles_updated"] == 0

        rows = (await db_session.execute(select(Article))).scalars().all()
        assert rows[0].final_rank_score is None

    @pytest.mark.asyncio
    async def test_legacy_stage1_only_final_is_cleared(self, db_session) -> None:
        from sqlalchemy import select

        from app.models.article import Article
        from app.tasks.scoring_tasks import _aggregate_scores_async

        seed = await self._seed(db_session, 902, 9102, 9002)
        # 模拟旧刻度残留: 这篇文章带着 final = p1 的历史分
        seed.final_rank_score = 0.8
        await db_session.commit()

        with patch(
            "app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)
        ):
            result = await _aggregate_scores_async(902, "2026-11-02")

        assert result["articles_updated"] == 0           # 无精排候选
        assert result["stale_stage1_only_cleared"] == 1  # 旧刻度残留被清

        rows = (await db_session.execute(select(Article))).scalars().all()
        assert rows[0].final_rank_score is None


@pytest.mark.unit
class TestStage1WeightOverride:
    """阶段一三维权重的域级覆盖。

    默认权重（相关性0.4/时效0.3/重要0.3）下，"新且长"能压过"对题"：
    实测政策域 Top20 里一篇相关性 0.335 的时政新闻（1800字、今天发布）
    排第 2，而相关性 0.797 的真政策只排第 4。
    """

    def test_default_weights_unchanged(self) -> None:
        from app.tasks.scoring_tasks import (
            DEFAULT_STAGE1_WEIGHTS,
            _resolve_stage1_weights,
        )

        assert _resolve_stage1_weights(None) == DEFAULT_STAGE1_WEIGHTS
        assert _resolve_stage1_weights({}) == DEFAULT_STAGE1_WEIGHTS
        assert _resolve_stage1_weights({"other": {"x": 1}}) == DEFAULT_STAGE1_WEIGHTS

    def test_override_is_normalized(self) -> None:
        from app.tasks.scoring_tasks import _resolve_stage1_weights

        weights = _resolve_stage1_weights(
            {"scoring_weights": {"relevance": 0.6, "timeliness": 0.2, "importance": 0.2}}
        )
        assert weights["relevance"] == pytest.approx(0.6)
        assert sum(weights.values()) == pytest.approx(1.0)

    def test_partial_override_keeps_defaults(self) -> None:
        from app.tasks.scoring_tasks import _resolve_stage1_weights

        weights = _resolve_stage1_weights({"scoring_weights": {"relevance": 0.9}})
        assert weights["relevance"] > weights["timeliness"]
        assert sum(weights.values()) == pytest.approx(1.0)

    def test_invalid_values_ignored(self) -> None:
        from app.tasks.scoring_tasks import (
            DEFAULT_STAGE1_WEIGHTS,
            _resolve_stage1_weights,
        )

        weights = _resolve_stage1_weights(
            {"scoring_weights": {"relevance": "high", "timeliness": -1, "importance": True}}
        )
        assert weights == DEFAULT_STAGE1_WEIGHTS


@pytest.mark.unit
class TestOffTopicExclusion:
    """fast-track 口径下，命中跑题组的文章不进榜。

    相关性里的 off_topic 惩罚是乘性的、很轻的（命中两组也只 ×0.925），
    所以"今天发布 + 1800 字的时政新闻"仍能靠时效性和重要性挤进榜单。
    跑题组是域自己声明的清单 —— 命中即不该上榜。
    """

    @pytest.mark.asyncio
    async def test_off_topic_articles_are_excluded(self, db_session) -> None:
        from sqlalchemy import select

        from app.models.article import Article
        from app.models.domain import Domain
        from app.models.source import Source
        from app.tasks.scoring_tasks import _aggregate_scores_async

        db_session.add(
            Domain(
                id=903,
                name="跑题排除测试",
                semantic_config={
                    "off_topic_groups": {"时政": ["从严治党", "党中央"]},
                },
            )
        )
        db_session.add(
            Source(
                id=9103,
                domain_id=903,
                name="测试源",
                url="https://example.com/policy3",
                source_type="web",
                status="active",
                is_active=True,
                consecutive_failures=0,
            )
        )
        await db_session.flush()
        db_session.add_all([
            Article(
                id=9003,
                source_id=9103,
                domain_id=903,
                title="中共中央关于推进全面从严治党的决定",
                url="https://example.com/policy/9003",
                content="时政内容",
                # 刻度统一后聚合只认精排过的文章 (off_topic 硬排除作用在该集合上)
                processing_status="stage2_completed",
                p1_raw_score=0.9,
                p1_relevance_score=0.2,
                p2_raw_score=0.9,
                p2_depth_score=0.9,
                p2_uniqueness_score=0.9,
                p2_relevance_score=0.9,
                score_date=date_cls(2026, 11, 2),
            ),
            Article(
                id=9004,
                source_id=9103,
                domain_id=903,
                title="关于优化房地产政策的通知",
                url="https://example.com/policy/9004",
                content="政策内容",
                processing_status="stage2_completed",
                p1_raw_score=0.6,
                p1_relevance_score=0.8,
                p2_raw_score=0.6,
                p2_depth_score=0.6,
                p2_uniqueness_score=0.6,
                p2_relevance_score=0.6,
                score_date=date_cls(2026, 11, 2),
            ),
        ])
        await db_session.commit()

        with patch(
            "app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)
        ):
            result = await _aggregate_scores_async(903, "2026-11-02")

        assert result["articles_updated"] == 1

        rows = (
            await db_session.execute(select(Article).order_by(Article.id))
        ).scalars().all()
        off_topic, on_topic = rows[0], rows[1]
        # 跑题的被清掉分数 → 进不了 Top20（Top20 要求 final_rank_score 非空）
        assert off_topic.final_rank_score is None
        assert on_topic.final_rank_score is not None


@pytest.mark.unit
class TestBeatSchedule:
    """beat 必须注册 fast-track 任务，且间隔读配置。"""

    def test_fast_track_entry_registered(self) -> None:
        from app.tasks.celery_app import celery_app

        schedule = celery_app.conf.beat_schedule
        assert "generate-top20-fast-track" in schedule
        entry = schedule["generate-top20-fast-track"]
        assert entry["task"] == "app.tasks.scoring_tasks.refresh_fast_track_top20_task"
        assert entry["options"]["queue"] == "scoring"
