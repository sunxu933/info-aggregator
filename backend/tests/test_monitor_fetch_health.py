"""采集健康度的「当前」口径。

核心约定：**当前健康就不该挂着历史的报警**。

24 小时窗口下，一次 3 小时的外部断网会把告警拖住 21 小时 —— 实测
2026-11-04 凌晨 5-8 点断网，那 3 小时成功率 0%（198/198 失败），
其余 20 小时都是 95-100%，但告警一直挂到窗口完全滑出。

所以判定改成：

- 主判据 = 最近 1 小时的采集成功率（样本足够时）
- 停滞判据 = 最近一次**成功**抓取距今超过 2 小时（与样本量无关）
- 24 小时数字只作为参考字段，不参与判定
"""
from datetime import UTC, datetime, timedelta

import pytest

from app.services.monitoring.metrics import (
    FETCH_STALL_HOURS,
    FETCH_SUCCESS_MIN_SAMPLES,
    FETCH_SUCCESS_THRESHOLD,
    build_fetch_success_metric,
)

NOW = datetime(2026, 11, 4, 12, 0, tzinfo=UTC)


def _metric(**kwargs):
    base = {
        "window_total": 100,
        "window_failed": 2,
        "day_total": 1000,
        "day_failed": 200,
        "last_success_at": NOW - timedelta(minutes=5),
        "now": NOW,
    }
    base.update(kwargs)
    return build_fetch_success_metric(**base)


@pytest.mark.unit
class TestCurrentHealthNotHistory:
    """当前健康 → 不报警，哪怕 24 小时里有大量历史失败。"""

    def test_healthy_now_ignores_historical_failures(self) -> None:
        """24h 里有 20% 历史失败，但最近 1 小时 98% —— 不该报警。"""
        result = _metric(window_total=100, window_failed=2, day_total=1000, day_failed=200)
        assert result["alarm"] is False
        assert result["status"] == "healthy"

    def test_historical_rate_kept_as_reference(self) -> None:
        """24h 的数字仍然返回，但只是参考字段。"""
        result = _metric(window_total=100, window_failed=2, day_total=1000, day_failed=200)
        assert result["last_24h_success_rate"] == pytest.approx(0.8, abs=1e-3)
        assert result["last_24h_failed"] == 200
        assert result["last_24h_total"] == 1000
        # 告警判定用的是窗口值
        assert result["value"] == pytest.approx(0.98, abs=1e-3)
        assert result["window_hours"] == 1

    def test_current_failure_does_alarm(self) -> None:
        """当前窗口失败率超阈值 → 报警。"""
        result = _metric(window_total=100, window_failed=30, day_total=1000, day_failed=30)
        assert result["alarm"] is True
        assert result["status"] == "down"
        assert "采集成功率" in result["message"]

    def test_message_shows_window_and_day(self) -> None:
        """告警消息要能看出当前窗口和 24 小时参考。"""
        result = _metric(window_total=100, window_failed=30, day_total=1000, day_failed=30)
        assert "最近 1 小时" in result["message"]
        assert "24 小时" in result["message"]


@pytest.mark.unit
class TestSampleGuard:
    """样本太少时不用失败率判定（低流量时段噪声大）。"""

    def test_small_sample_does_not_alarm(self) -> None:
        result = _metric(window_total=3, window_failed=3, day_total=1000, day_failed=30)
        assert result["alarm"] is False
        assert "样本" not in result["message"] or "不足" in result["message"]

    def test_small_sample_mentions_count(self) -> None:
        result = _metric(window_total=3, window_failed=0, day_total=1000, day_failed=30)
        assert result["alarm"] is False
        assert str(FETCH_SUCCESS_MIN_SAMPLES) in result["message"]

    def test_large_sample_uses_rate(self) -> None:
        result = _metric(
            window_total=FETCH_SUCCESS_MIN_SAMPLES,
            window_failed=FETCH_SUCCESS_MIN_SAMPLES,
            day_total=1000,
            day_failed=30,
        )
        assert result["alarm"] is True


@pytest.mark.unit
class TestStallDetection:
    """停滞判据：与样本量无关。"""

    def test_recent_success_is_healthy(self) -> None:
        result = _metric(window_total=2, window_failed=2, last_success_at=NOW - timedelta(minutes=3))
        assert result["alarm"] is False

    def test_stalled_alarms(self) -> None:
        """很久没有成功抓取 → 报警（哪怕窗口里一个任务都没有）。"""
        result = _metric(
            window_total=0,
            window_failed=0,
            day_total=1000,
            day_failed=30,
            last_success_at=NOW - timedelta(hours=FETCH_STALL_HOURS + 1),
        )
        assert result["alarm"] is True
        assert "停滞" in result["message"]

    def test_stalled_minutes_reported(self) -> None:
        result = _metric(
            window_total=0,
            window_failed=0,
            last_success_at=NOW - timedelta(hours=4),
        )
        assert result["stalled_minutes"] == pytest.approx(240, abs=1)

    def test_never_succeeded_alarms(self) -> None:
        """有任务但从来没有一条成功 —— 更严重。"""
        result = _metric(
            window_total=0,
            window_failed=0,
            day_total=50,
            day_failed=50,
            last_success_at=None,
        )
        assert result["alarm"] is True

    def test_no_tasks_and_no_history_is_healthy(self) -> None:
        """从来没有过任务（全新库）→ 不报警。"""
        result = _metric(
            window_total=0,
            window_failed=0,
            day_total=0,
            day_failed=0,
            last_success_at=None,
        )
        assert result["alarm"] is False


@pytest.mark.unit
class TestBothConditions:
    """失败率与停滞同时触发。"""

    def test_both_alarm(self) -> None:
        result = _metric(
            window_total=100,
            window_failed=50,
            last_success_at=NOW - timedelta(hours=5),
        )
        assert result["alarm"] is True
        assert "采集成功率" in result["message"]
        assert "没有成功抓取" in result["message"]

    def test_threshold_is_95_percent(self) -> None:
        """阈值仍是 95%。"""
        result = _metric(window_total=100, window_failed=5)
        assert result["threshold"] == FETCH_SUCCESS_THRESHOLD
        assert result["alarm"] is False  # 95% == 95%，不小于
        result = _metric(window_total=100, window_failed=6)
        assert result["alarm"] is True


@pytest.mark.unit
class TestNaiveTimestampCompatibility:
    """fetch_tasks.completed_at 是 naive UTC 列 —— 不能与 aware 的 now 直接相减。

    线上症状: 监控任务整条抛
    "can't subtract offset-naive and offset-aware datetimes",
    于是抓取健康度指标一直是缺失状态。
    """

    def test_naive_last_success_at_does_not_raise(self) -> None:
        """naive 的 last_success_at (UTC 语义) 应能正常算出停滞分钟数。"""
        result = _metric(last_success_at=(NOW - timedelta(minutes=5)).replace(tzinfo=None))
        assert result["status"] == "healthy"
        assert result["stalled_minutes"] == pytest.approx(5.0, abs=0.01)

    def test_naive_and_aware_give_same_result(self) -> None:
        """naive 与 aware 表示同一时刻时, 结果必须一致。"""
        aware = _metric(last_success_at=NOW - timedelta(minutes=5))
        naive = _metric(last_success_at=(NOW - timedelta(minutes=5)).replace(tzinfo=None))
        assert aware["stalled_minutes"] == naive["stalled_minutes"]
        assert aware["status"] == naive["status"]

    def test_naive_last_success_at_detects_stall(self) -> None:
        """naive 且很久没成功 -> 判定停滞。"""
        result = _metric(
            last_success_at=(NOW - timedelta(hours=FETCH_STALL_HOURS + 1)).replace(tzinfo=None)
        )
        assert result["alarm"] is True
