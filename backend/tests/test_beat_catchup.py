"""Tests for the beat catch-up mechanism.

Celery beat does not replay the tasks it missed, so a machine sleep or a
crash silently drops every scheduled task in that window. These tests pin
the behaviour of the re-issue logic.
"""
from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock

import pytest

from app.tasks.celery_app import (
    DAILY_WORKFLOW_IDS_KEY,
    DAILY_WORKFLOW_MARKER_KEY,
    DAILY_WORKFLOW_STARTED_AT_KEY,
    _catch_up_if_needed,
)


@pytest.mark.unit
class TestBeatCatchUp:
    """beat 重启后补跑当日每日工作流。"""

    @pytest.mark.asyncio
    async def test_reissues_when_today_has_not_run(self) -> None:
        """未执行 -> 补发并记录启动时间，不能提前写成功日期。"""
        redis = AsyncMock()
        redis.get = AsyncMock(return_value=None)
        redis.set = AsyncMock()
        app = Mock()
        app.send_task = Mock()

        assert await _catch_up_if_needed(app, redis) is True
        app.send_task.assert_called_once_with(
            "app.tasks.scoring_tasks.batch_daily_workflow"
        )
        redis.set.assert_awaited_once()
        assert redis.set.await_args.args[0] == DAILY_WORKFLOW_STARTED_AT_KEY
        assert all(call.args[0] != DAILY_WORKFLOW_MARKER_KEY for call in redis.set.await_args_list)

    @pytest.mark.asyncio
    async def test_skips_when_today_already_ran(self, monkeypatch) -> None:
        """父任务与最终链均成功 -> 不重复触发。"""
        import json

        class SuccessfulResult:
            def __init__(self, task_id, app):
                self.status = "SUCCESS"
                self.result = (
                    {"success": True, "workflow_id": "final"}
                    if task_id == "parent"
                    else {"success": True}
                )

        monkeypatch.setattr("celery.result.AsyncResult", SuccessfulResult)
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        redis = AsyncMock()
        redis.get = AsyncMock(side_effect=lambda key: {
            DAILY_WORKFLOW_MARKER_KEY: today,
            DAILY_WORKFLOW_IDS_KEY: json.dumps(["parent"]),
            DAILY_WORKFLOW_STARTED_AT_KEY: "0",
        }.get(key))
        redis.set = AsyncMock()
        app = Mock()
        app.send_task = Mock()

        assert await _catch_up_if_needed(app, redis) is False
        app.send_task.assert_not_called()
        redis.set.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_reissues_when_marker_is_from_a_previous_day(self) -> None:
        """标记是昨天的 -> 今天的还没跑, 补跑。"""
        yesterday = "2026-10-30"
        redis = AsyncMock()
        redis.get = AsyncMock(return_value=yesterday)
        redis.set = AsyncMock()
        app = Mock()
        app.send_task = Mock()

        assert await _catch_up_if_needed(app, redis) is True
        app.send_task.assert_called_once()


# ---------------------------------------------------------------------------
# 维护任务错峰补跑（MAINTENANCE_CATCHUP_TASKS）
#
# 机器夜里关机 8h+，凌晨调度的每日任务整段丢失。调度时刻挪到白天
# 09:00-09:50 之外，还要靠 beat 启动时的标记判定补跑错过的轮次。
# ---------------------------------------------------------------------------
from zoneinfo import ZoneInfo  # noqa: E402

from celery.schedules import crontab  # noqa: E402

from app.tasks.celery_app import (  # noqa: E402
    MAINTENANCE_CATCHUP_TASKS,
    _catch_up_missed_maintenance_tasks,
    _maintenance_period_id,
    _scheduled_time_passed,
    daily_task_marker_key,
)

SH_TZ = ZoneInfo("Asia/Shanghai")


@pytest.mark.unit
class TestMaintenancePeriodId:
    """周期标识：daily 用日期、weekly 用 ISO 年-周。"""

    def test_daily_uses_date(self) -> None:
        now = datetime(2026, 11, 5, 10, 0, tzinfo=SH_TZ)
        assert _maintenance_period_id(now, "daily") == "2026-11-05"

    def test_weekly_uses_iso_week(self) -> None:
        # 2026-11-05 是周四，ISO 第 45 周
        now = datetime(2026, 11, 5, 10, 0, tzinfo=SH_TZ)
        assert _maintenance_period_id(now, "weekly") == "2026-W45"

    def test_weekly_across_year_boundary(self) -> None:
        # 2027-01-01 是周五，其所在周（周四 2026-12-31）属 2026 年第 53 周
        now = datetime(2027, 1, 1, 10, 0, tzinfo=SH_TZ)
        assert _maintenance_period_id(now, "weekly") == "2026-W53"


@pytest.mark.unit
class TestScheduledTimePassed:
    """补跑只补「已错过」的：调度时刻未到就等正常调度。"""

    def test_daily_before_schedule(self) -> None:
        now = datetime(2026, 11, 5, 8, 0, tzinfo=SH_TZ)  # 09:10 之前开机
        assert _scheduled_time_passed(now, 9, 10, "daily") is False

    def test_daily_after_schedule(self) -> None:
        now = datetime(2026, 11, 5, 9, 11, tzinfo=SH_TZ)
        assert _scheduled_time_passed(now, 9, 10, "daily") is True

    def test_weekly_monday_before_schedule(self) -> None:
        # 2026-11-02 是周一；调度时刻 09:20 之前开机不补
        now = datetime(2026, 11, 2, 8, 0, tzinfo=SH_TZ)
        assert _scheduled_time_passed(now, 9, 20, "weekly") is False

    def test_weekly_monday_after_schedule(self) -> None:
        now = datetime(2026, 11, 2, 10, 0, tzinfo=SH_TZ)
        assert _scheduled_time_passed(now, 9, 20, "weekly") is True

    def test_weekly_later_in_week(self) -> None:
        # 周四开机（周一全天没开）→ 本周调度时刻已过 → 补
        now = datetime(2026, 11, 5, 8, 0, tzinfo=SH_TZ)
        assert _scheduled_time_passed(now, 9, 20, "weekly") is True


@pytest.mark.unit
class TestMaintenanceScheduleWindows:
    """注册表与 beat 调度必须一致，且全部落在白天窗口。"""

    def test_registry_matches_beat_schedule(self) -> None:
        from app.tasks.celery_app import celery_app

        schedule = celery_app.conf.beat_schedule
        assert len(MAINTENANCE_CATCHUP_TASKS) >= 5
        for name, task_path, hour, minute, cadence in MAINTENANCE_CATCHUP_TASKS:
            entry = schedule[name]
            assert entry["task"] == task_path
            expected = (
                crontab(hour=hour, minute=minute, day_of_week=1)
                if cadence == "weekly"
                else crontab(hour=hour, minute=minute)
            )
            assert entry["schedule"] == expected, f"{name}: 调度时刻与注册表不一致"
            assert hour >= 9, f"{name}: 维护任务必须排在白天（机器夜里关机）"

    def test_no_daily_kwargs_in_options(self) -> None:
        """kwargs 必须在顶层（options 里的 kwargs 会让任务从未被派发）。"""
        from app.tasks.celery_app import celery_app

        schedule = celery_app.conf.beat_schedule
        for name in ("monitor-cleanup-daily",):
            entry = schedule[name]
            assert "kwargs" not in entry.get("options", {})
            assert "kwargs" in entry


@pytest.mark.asyncio
class TestCatchUpMaintenanceTasks:
    """_catch_up_missed_maintenance_tasks 的补发/跳过判定。"""

    @pytest.fixture
    def freeze_beat_now(self, monkeypatch):
        """冻结 beat 时钟：周四 10:00（09:00-09:50 维护窗口全部已过）。"""
        from app.tasks import celery_app as celery_app_mod

        frozen = datetime(2026, 11, 5, 10, 0, tzinfo=SH_TZ)
        monkeypatch.setattr(celery_app_mod, "_now_beat_tz", lambda: frozen)
        return frozen

    @staticmethod
    def _current_markers(now) -> dict[str, str]:
        """按冻结时刻算出「本周期已跑过」的标记值。"""
        return {
            name: _maintenance_period_id(now, cadence)
            for name, _p, _h, _m, cadence in MAINTENANCE_CATCHUP_TASKS
        }

    async def test_reissues_all_when_never_ran(self, freeze_beat_now) -> None:
        """标记全空且调度时刻已过 → 全部补发，成功标记由任务自身写入。"""
        redis = AsyncMock()
        redis.get = AsyncMock(return_value=None)
        redis.set = AsyncMock()
        app = Mock()
        app.send_task = Mock()

        reissued = await _catch_up_missed_maintenance_tasks(app, redis)

        assert reissued == [name for name, *_ in MAINTENANCE_CATCHUP_TASKS]
        assert app.send_task.call_count == len(MAINTENANCE_CATCHUP_TASKS)
        redis.set.assert_not_awaited()

    async def test_skips_all_when_current_period_ran(self, freeze_beat_now) -> None:
        """本周期已跑过（标记齐）→ 不补发。"""
        markers = self._current_markers(freeze_beat_now)

        async def fake_get(key: str):
            for name, value in markers.items():
                if key == daily_task_marker_key(name):
                    return value
            return None

        redis = AsyncMock()
        redis.get = AsyncMock(side_effect=fake_get)
        redis.set = AsyncMock()
        app = Mock()
        app.send_task = Mock()

        reissued = await _catch_up_missed_maintenance_tasks(app, redis)

        assert reissued == []
        app.send_task.assert_not_called()
        redis.set.assert_not_awaited()
