"""Top20 高频刷新（fast-track）的测试。

背景：beat 的 Top20 生成只有每天 01:00 一次（generate-top20-daily）。
"及时了解各地房地产新政"要求新政抓进来后榜单立刻跟上，所以给时效敏感域
开快车道（refresh_fast_track_top20_task，默认每 30 分钟）。

不配置时必须完全空转 —— 其余 6 个域的行为一个字都不能变。
"""
from unittest.mock import patch

import pytest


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

        async def _fake_aggregate(domain_id, date):
            calls.append("aggregate")
            return {"articles_updated": 7}

        async def _fake_top20(domain_id, date):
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
class TestBeatSchedule:
    """beat 必须注册 fast-track 任务，且间隔读配置。"""

    def test_fast_track_entry_registered(self) -> None:
        from app.tasks.celery_app import celery_app

        schedule = celery_app.conf.beat_schedule
        assert "generate-top20-fast-track" in schedule
        entry = schedule["generate-top20-fast-track"]
        assert entry["task"] == "app.tasks.scoring_tasks.refresh_fast_track_top20_task"
        assert entry["options"]["queue"] == "scoring"
