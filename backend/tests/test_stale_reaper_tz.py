"""P1-1 回归测试: 僵尸任务回收器的时区契约。

背景 (2026-11-05 诊断):
- ``fetch_tasks.created_at`` 是 timestamptz 列, asyncpg 读回 tz-aware datetime;
- 旧实现用 naive ``datetime.utcnow()`` 构造 cutoff, 在本机 (UTC+8) 下
  asyncpg 把 naive 参数按进程本地时区解释, 「2 小时阈值」实际变成 ~10 小时,
  僵尸行多挂 8 小时才被收 (活体标本: fetch_tasks.id=17732 挂 5h19m 未收)。
- 修复: cutoff 统一用 aware ``datetime.now(UTC)``。

本文件两道闸:
1. 行为级: 3 小时前的 running 锚点必须被 reap (sqlite 下 aware ISO 字符串
   逐字比较, 同样要求 cutoff 与存储值同为 aware)。
2. 源码级: fetch_tasks.py 不允许再出现 naive ``datetime.utcnow()``。
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.models.fetch_task import FetchTask
from app.tasks import fetch_tasks

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _zombie_row(source_id: int, age_hours: float) -> FetchTask:
    """一条 running 状态、created_at 为 aware UTC 的过期锚点 (模拟 asyncpg 读回)。"""
    return FetchTask(
        source_id=source_id,
        domain_id=1,
        task_type="incremental",
        status="running",
        scheduled_at=datetime.now(UTC).replace(tzinfo=None),
        created_at=datetime.now(UTC) - timedelta(hours=age_hours),
    )


@pytest.mark.asyncio
async def test_reaper_uses_aware_cutoff(db_session) -> None:
    """3 小时前的 running 锚点 (aware created_at) 必须被回收 —— STALE_TASK_AFTER=2h。"""
    db_session.add(_zombie_row(source_id=501, age_hours=3))
    db_session.add(_zombie_row(source_id=502, age_hours=1))  # 新鲜锚点, 不应被收
    await db_session.commit()

    with patch.object(fetch_tasks, "_mark_stale_fetches", AsyncMock()):
        reaped = await fetch_tasks._reap_stale_fetch_tasks(db_session)

    assert reaped == 1, "2h 阈值应只回收 3h 前的锚点; 若回收 0 条说明 cutoff 又退回 naive"

    rows = (
        (await db_session.execute(select(FetchTask).order_by(FetchTask.source_id)))
        .scalars()
        .all()
    )
    assert rows[0].status == "failed"
    assert "stale task reaped" in (rows[0].error_message or "")
    assert rows[1].status == "running"


@pytest.mark.asyncio
async def test_reaper_ignores_fresh_rows(db_session) -> None:
    """1.9 小时前的锚点不回收 (阈值边界内)。"""
    db_session.add(_zombie_row(source_id=510, age_hours=1.9))
    await db_session.commit()

    with patch.object(fetch_tasks, "_mark_stale_fetches", AsyncMock()):
        reaped = await fetch_tasks._reap_stale_fetch_tasks(db_session)

    assert reaped == 0


def test_no_naive_utcnow_left_in_fetch_tasks() -> None:
    """源码级闸: fetch_tasks.py 不得再出现 naive datetime.utcnow()。

    fetch_tasks.created_at 是 timestamptz, naive cutoff 在 UTC+8 机器上
    会被放大成 ~10h 阈值 (诊断 P1-1)。新增 naive 用法即测试失败。
    """
    source = (BACKEND_DIR / "app" / "tasks" / "fetch_tasks.py").read_text(
        encoding="utf-8"
    )
    assert "datetime.utcnow()" not in source, (
        "fetch_tasks.py 重新引入了 naive datetime.utcnow(); "
        "timestamptz 列请用 datetime.now(UTC), naive 列请用 utcnow_naive()"
    )
