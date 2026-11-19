"""采集健康度的「当前」口径。

为什么不用 24 小时窗口
----------------------
监控要回答的是「**现在**系统健康吗」，不是复盘过去一天。

24h 窗口下，一次 3 小时的外部断网会把告警拖住 21 小时 —— 实测
2026-11-04 凌晨 5-8 点断网，那 3 小时成功率 0%（198/198 失败），
其余 20 小时都是 95-100%，但那 198 次失败一直占着 24h 分母的 12%，
告警从断网那一刻起一直挂到窗口完全滑出。当前早就健康了，凭什么还
挂着一个历史的报警。

所以判定改成**当前口径**：

- **主判据**：最近 1 小时的采集成功率。断网立刻报警；恢复后 1 小时
  自动解除（``_reconcile_alerts`` 会把不再告警的指标标成 resolved，
  前端横幅随之消失）。
- **停滞判据**：最近一次**成功**抓取距今超过 ``FETCH_STALL_HOURS``。
  这条与样本量无关 —— 深夜低流量时段每小时只有几个任务，1h 窗口的
  失败率噪声太大不适合判定，但「多久没抓到东西了」是明确的停滞信号。
- 24 小时数字保留为**参考字段**（``last_24h_*``），给面板看趋势用，
  但不参与告警判定。

注意这和「信源失效率」的口径不同：那个指标是**存量**性质 —— 坏掉的
源不会自己好，必须被修或被停用，所以它就该用全量口径。
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.fetch_task import FetchTask

# 判定阈值
FETCH_SUCCESS_THRESHOLD = 0.95
# 当前健康度窗口：只看最近 1 小时
FETCH_SUCCESS_WINDOW_HOURS = 1
# 样本保护：窗口内任务数低于这个值就不按失败率判定（低流量时段噪声大）
FETCH_SUCCESS_MIN_SAMPLES = 10
# 停滞判据：最近一次成功抓取距今超过这个小时数就算停滞
FETCH_STALL_HOURS = 2


def build_fetch_success_metric(
    *,
    window_total: int,
    window_failed: int,
    day_total: int,
    day_failed: int,
    last_success_at: datetime | None,
    now: datetime,
) -> dict[str, Any]:
    """把两窗口的原始计数变成一个「当前健康度」指标结果。

    Args:
        window_total: 当前窗口内已完成/失败的任务数
        window_failed: 当前窗口内失败的任务数
        day_total: 最近 24 小时已完成/失败的任务数（参考用）
        day_failed: 最近 24 小时失败的任务数（参考用）
        last_success_at: 最近一次**成功**抓取的时间；None 表示从来没有过
        now: 当前时间

    Returns:
        指标 dict（``status`` / ``alarm`` / ``value`` / ...）
    """
    day_rate = (day_total - day_failed) / day_total if day_total else None
    enough = window_total >= FETCH_SUCCESS_MIN_SAMPLES
    window_rate = (
        (window_total - window_failed) / window_total if window_total else None
    )

    # 停滞：最近一次成功抓取距今太久（或者从来就没成功过）
    stalled = False
    stalled_minutes: float | None = None
    if last_success_at is not None:
        # fetch_tasks.completed_at 是 naive UTC 列 (列约定见 app/utils/timeutils.py),
        # 而 now 是 aware UTC —— 直接相减会抛
        # "can't subtract offset-naive and offset-aware datetimes" (监控任务整条挂掉)。
        # 这里把 naive 值按 UTC 补齐时区再算。
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        last = (
            last_success_at.replace(tzinfo=UTC)
            if last_success_at.tzinfo is None
            else last_success_at.astimezone(UTC)
        )
        stalled_minutes = (now - last).total_seconds() / 60.0
        stalled = stalled_minutes > FETCH_STALL_HOURS * 60
    elif day_total > 0:
        # 有任务但从来没有一条成功 —— 更严重
        stalled = True

    # 失败率告警只在样本足够时判定
    rate_alarm = bool(enough and window_rate is not None and window_rate < FETCH_SUCCESS_THRESHOLD)
    alarm = rate_alarm or stalled

    extra: dict[str, Any] = {
        "threshold": FETCH_SUCCESS_THRESHOLD,
        "window_hours": FETCH_SUCCESS_WINDOW_HOURS,
        "total": window_total,
        "failed": window_failed,
        "last_24h_total": day_total,
        "last_24h_failed": day_failed,
    }
    if day_rate is not None:
        extra["last_24h_success_rate"] = round(day_rate, 4)
    if stalled_minutes is not None:
        extra["stalled_minutes"] = round(stalled_minutes, 1)

    message: str | None = None
    if not alarm:
        if not enough and window_total > 0:
            message = (
                f"最近 {FETCH_SUCCESS_WINDOW_HOURS} 小时仅 {window_total} 个任务"
                f"（不足 {FETCH_SUCCESS_MIN_SAMPLES}），按最近一次成功抓取判定"
            )
        elif window_total == 0:
            message = f"最近 {FETCH_SUCCESS_WINDOW_HOURS} 小时无抓取任务"

    elif rate_alarm and stalled:
        message = (
            f"最近 {FETCH_SUCCESS_WINDOW_HOURS} 小时采集成功率 "
            f"{window_rate:.1%} < {FETCH_SUCCESS_THRESHOLD:.0%}"
            f"（{window_failed}/{window_total} 失败），且已 "
            f"{stalled_minutes:.0f} 分钟没有成功抓取"
        )
    elif rate_alarm:
        message = (
            f"最近 {FETCH_SUCCESS_WINDOW_HOURS} 小时采集成功率 "
            f"{window_rate:.1%} < {FETCH_SUCCESS_THRESHOLD:.0%}"
            f"（{window_failed}/{window_total} 失败）"
        )
    else:
        message = (
            f"采集停滞：最近一次成功抓取距今 "
            f"{(stalled_minutes or 0):.0f} 分钟"
        )

    if day_rate is not None and alarm:
        # alarm=True 时 message 在上面分支里必然已被赋值为 str，cast 仅收窄类型
        message = cast(str, message) + f"；24 小时成功率 {day_rate:.1%}"

    # status 用项目约定的取值（checks.critical -> "down"）。
    # store._severity 只把 "down" 映射成 critical severity，返回 "critical"
    # 会被降级成 warning。
    result: dict[str, Any] = {
        "status": "down" if alarm else "healthy",
        "alarm": alarm,
        "value": round(window_rate, 4) if window_rate is not None else 1.0,
        **extra,
    }
    if message:
        result["message"] = message
    return result


async def compute_fetch_success_metric(
    db: AsyncSession, now: datetime | None = None
) -> dict[str, Any]:
    """查询两窗口的抓取计数，算出「当前健康度」指标。

    Args:
        db: 数据库会话
        now: 当前时间（默认取 UTC now）

    Returns:
        指标 dict
    """
    now = now or datetime.now(UTC)
    window_cut = now - timedelta(hours=FETCH_SUCCESS_WINDOW_HOURS)
    day_cut = now - timedelta(hours=24)

    async def _counts(cut: datetime) -> tuple[int, int]:
        total = (
            await db.execute(
                select(func.count(FetchTask.id)).where(
                    FetchTask.created_at >= cut,
                    FetchTask.status.in_(["completed", "failed"]),
                )
            )
        ).scalar() or 0
        failed = (
            await db.execute(
                select(func.count(FetchTask.id)).where(
                    FetchTask.created_at >= cut, FetchTask.status == "failed"
                )
            )
        ).scalar() or 0
        return total, failed

    window_total, window_failed = await _counts(window_cut)
    day_total, day_failed = await _counts(day_cut)
    last_success_at = (
        await db.execute(
            select(func.max(FetchTask.completed_at)).where(
                FetchTask.status == "completed"
            )
        )
    ).scalar()

    return build_fetch_success_metric(
        window_total=window_total,
        window_failed=window_failed,
        day_total=day_total,
        day_failed=day_failed,
        last_success_at=last_success_at,
        now=now,
    )
