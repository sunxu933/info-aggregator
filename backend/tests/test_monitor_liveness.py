"""worker / beat 存活探针的判定语义。

2026-11-25 生产实测的误报: 队列全空、任务照常执行(24h 成功率 95.8%),
仅因 34 分钟没有新消息投递, worker 与 beat 双双报 critical, 整体状态被压成
down, PC 端全站挂红幅。根因: beat 的派发间隔本身就是 15~30 分钟,
「最近 N 分钟没有新投递」是低负载的常态, 不是宕机。

规则改成: 只有「队列里有消息在等, 却无人消费」才是真停滞;
队列空 + 长时间无投递 = 空闲(healthy); beat 停滞(推不出心跳)只降级 warn。
"""
from typing import Any

import pytest

from app.services.monitoring import checks


class _FakeRedis:
    """zcard/zrange/llen 的最小桩, 把 unacked/队列状态写死。"""

    def __init__(self, unacked_ts: float | None, pending: int):
        self._unacked_ts = unacked_ts
        self._pending = pending

    async def zcard(self, _key: str) -> int:
        return 1 if self._unacked_ts is not None else 0

    async def zrange(self, _key: str, _a: int, _b: int, *, withscores: bool = False):
        if self._unacked_ts is None:
            return []
        return [("entry", self._unacked_ts)] if withscores else ["entry"]

    async def llen(self, _key: str) -> int:
        return self._pending

    async def aclose(self) -> None:
        pass


def _install_fake(monkeypatch: pytest.MonkeyPatch, fake: _FakeRedis) -> None:
    monkeypatch.setattr(checks, "from_url", lambda *_a, **_k: fake)


async def _run_worker_probe(unacked_ts: float | None, pending: int, monkeypatch) -> dict[str, Any]:
    _install_fake(monkeypatch, _FakeRedis(unacked_ts, pending))
    return await checks.check_workers()


@pytest.mark.asyncio
async def test_worker_idle_with_stale_dispatch_is_healthy(monkeypatch):
    """队列空 + 34 分钟无投递 -> healthy(空闲), 这是当天误报的确切形态。"""
    import time

    stale_ts = time.time() - 34 * 60
    result = await _run_worker_probe(stale_ts, pending=0, monkeypatch=monkeypatch)
    assert result["status"] == "healthy"
    assert result["alarm"] is False


@pytest.mark.asyncio
async def test_worker_backlog_without_consumption_is_critical(monkeypatch):
    """队列有积压 + 长时间无消费 -> critical(真停滞)。"""
    import time

    stale_ts = time.time() - 34 * 60
    result = await _run_worker_probe(stale_ts, pending=5, monkeypatch=monkeypatch)
    assert result["status"] == "down"  # critical() 的 status 字段是 down
    assert "5" in result["message"]


@pytest.mark.asyncio
async def test_worker_backlog_with_fresh_consumption_is_healthy(monkeypatch):
    """队列有积压但正在消费 -> healthy。"""
    import time

    fresh_ts = time.time() - 30
    result = await _run_worker_probe(fresh_ts, pending=5, monkeypatch=monkeypatch)
    assert result["status"] == "healthy"


@pytest.mark.asyncio
async def test_worker_no_unacked_with_backlog_is_critical(monkeypatch):
    """unacked 为空 + 队列有消息 -> critical(worker 不在运行)。"""
    result = await _run_worker_probe(None, pending=3, monkeypatch=monkeypatch)
    assert result["status"] == "down"  # critical() 的 status 字段是 down


@pytest.mark.asyncio
async def test_worker_no_unacked_no_backlog_is_healthy(monkeypatch):
    """unacked 为空 + 队列空 -> healthy(空闲)。"""
    result = await _run_worker_probe(None, pending=0, monkeypatch=monkeypatch)
    assert result["status"] == "healthy"


@pytest.mark.asyncio
async def test_beat_stale_dispatch_with_empty_queues_is_informational():
    """beat 推不出真实心跳: 空队列+长间隔无投递 = 信息级, 不参与告警。"""
    import time

    stale = time.time() - 34 * 60
    result = await checks.check_beat_activity(recent_dispatch=stale, queue_total=0)
    assert result["status"] == "healthy"
    assert result["alarm"] is False
    assert result.get("beat_signal") == "indeterminate"


@pytest.mark.asyncio
async def test_beat_fresh_dispatch_is_healthy():
    import time

    fresh = time.time() - 30
    result = await checks.check_beat_activity(recent_dispatch=fresh, queue_total=2)
    assert result["status"] == "healthy"


@pytest.mark.asyncio
async def test_beat_no_signal_no_queue_is_informational():
    result = await checks.check_beat_activity(recent_dispatch=None, queue_total=0)
    assert result["status"] == "healthy"
    assert result["alarm"] is False
