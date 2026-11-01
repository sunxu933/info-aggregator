"""Tests for the beat catch-up mechanism.

Celery beat does not replay the tasks it missed, so a machine sleep or a
crash silently drops every scheduled task in that window. These tests pin
the behaviour of the re-issue logic.
"""
from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock

import pytest

from app.tasks.celery_app import (
    DAILY_WORKFLOW_MARKER_KEY,
    _catch_up_if_needed,
)


@pytest.mark.unit
class TestBeatCatchUp:
    """beat 重启后补跑当日每日工作流。"""

    @pytest.mark.asyncio
    async def test_reissues_when_today_has_not_run(self) -> None:
        """今天还没跑过 -> 补发一次每日工作流, 并打上标记。"""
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
        assert redis.set.await_args.args[0] == DAILY_WORKFLOW_MARKER_KEY
        assert redis.set.await_args.args[1] == datetime.now(UTC).strftime("%Y-%m-%d")

    @pytest.mark.asyncio
    async def test_skips_when_today_already_ran(self) -> None:
        """今天已经跑过 -> 不重复触发(一天内多次重启 beat 不会反复烧预算)。"""
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        redis = AsyncMock()
        redis.get = AsyncMock(return_value=today)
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
