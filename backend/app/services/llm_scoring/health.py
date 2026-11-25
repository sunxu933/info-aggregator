"""记录 LLM 真实调用的结果（fail-open，绝不影响调用方）。

LLM 链路的监控原来只有两个代理信号: 探针发一条 "hi"（只验证连通性，
且旧逻辑把 402 也当健康），以及文章空分率（只覆盖评分管线的一段）。
2026-11-25 余额耗尽事故里两者同时"健康"，而所有真实调用已 402 了一整天。

这里把**每一次真实调用**的成败写进 Redis，供监控读取:

- ``llm:calls_ok:<date>`` / ``llm:calls_fail:<date>``  当日成败计数（48h 过期）
- ``llm:account_error``                               最近一次 401/402/403（24h 过期）
- ``llm:last_success``                                最近一次成功时间（48h 过期）

所有函数吞掉自己的异常: 记录是护栏，不是链路的前置条件。
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)

CALLS_OK_KEY = "llm:calls_ok:{date}"
CALLS_FAIL_KEY = "llm:calls_fail:{date}"
ACCOUNT_ERROR_KEY = "llm:account_error"
LAST_SUCCESS_KEY = "llm:last_success"

# 账户层故障: 密钥失效 (401) / 余额耗尽 (402) / 无权限 (403)。
# 这类错误重试没有意义, 必须让人去充值或换密钥。
ACCOUNT_ERROR_STATUSES = frozenset({401, 402, 403})


def _today() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


async def record_llm_call(
    provider: str,
    model: str,
    success: bool,
    status_code: int | None = None,
) -> None:
    """记录一次真实调用的结果。任何异常都吞掉。"""
    try:
        from app.db.redis import get_redis

        redis = await get_redis()
        if success:
            await redis.incr(CALLS_OK_KEY.format(date=_today()))
            await redis.expire(CALLS_OK_KEY.format(date=_today()), 48 * 3600)
            await redis.set(LAST_SUCCESS_KEY, datetime.now(UTC).isoformat(), ex=48 * 3600)
            return

        fail_key = CALLS_FAIL_KEY.format(date=_today())
        await redis.incr(fail_key)
        await redis.expire(fail_key, 48 * 3600)
        if status_code in ACCOUNT_ERROR_STATUSES:
            await redis.set(
                ACCOUNT_ERROR_KEY,
                f"{provider}/{model} HTTP {status_code} @ {datetime.now(UTC).isoformat(timespec='seconds')}",
                ex=24 * 3600,
            )
    except Exception as exc:  # noqa: BLE001 - 记录失败不应影响业务链路
        logger.debug("record_llm_call failed (ignored): %s", exc)


async def llm_call_snapshot() -> dict[str, Any]:
    """读取当日调用计数与账户错误状态（监控用）。Redis 不可用时返回 unknown。"""
    try:
        from app.db.redis import get_redis

        redis = await get_redis()
        ok_key = CALLS_OK_KEY.format(date=_today())
        fail_key = CALLS_FAIL_KEY.format(date=_today())
        ok_count = int(await redis.get(ok_key) or 0)
        fail_count = int(await redis.get(fail_key) or 0)
        account_error = await redis.get(ACCOUNT_ERROR_KEY)
        last_success = await redis.get(LAST_SUCCESS_KEY)
        return {
            "ok": ok_count,
            "failed": fail_count,
            "account_error": account_error,
            "last_success": last_success,
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": None, "failed": None, "account_error": None, "last_success": None, "error": str(exc)}
