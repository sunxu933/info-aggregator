"""
Health-check probes for the monitoring system.

Each probe returns a :class:`MetricResult` dict describing the health of one
component. The orchestrator aggregates these into a snapshot and raises alerts.

All probes are async and self-contained (own DB/Redis/HTTP connections) so they
can run inside a Celery worker's ``asyncio.run`` without leaking sessions.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, TypeVar, cast

import asyncpg
import httpx
from redis.asyncio import from_url

from app.core.config import settings
from app.core.queues import BUSINESS_QUEUES

# ---------------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------------
FRESHNESS_FETCH_WARN = timedelta(hours=2)
FRESHNESS_FETCH_CRIT = timedelta(hours=6)
FRESHNESS_SCORE_WARN = timedelta(hours=6)
WORKER_HEARTBEAT_TIMEOUT = timedelta(minutes=10)
BEAT_HEARTBEAT_TIMEOUT = timedelta(minutes=10)
QUEUE_BACKLOG_WARN = 500
QUEUE_BACKLOG_CRIT = 1000
EXTERNAL_TIMEOUT = 15.0

# 探针返回值类型（check_redis/check_workers/check_queues 的 probe 闭包各不相同）
_T = TypeVar("_T")


def _utcnow() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------------------
# Result helpers
# ---------------------------------------------------------------------------

def ok(value: Any = None, **extra: Any) -> dict[str, Any]:
    """Build a healthy metric result."""
    return {"status": "healthy", "alarm": False, **({"value": value} if value is not None else {}), **extra}


def warn(message: str, value: Any = None, **extra: Any) -> dict[str, Any]:
    """Build a degraded (warning) metric result."""
    r: dict[str, Any] = {"status": "degraded", "alarm": True, "message": message, **extra}
    if value is not None:
        r["value"] = value
    return r


def critical(message: str, value: Any = None, **extra: Any) -> dict[str, Any]:
    """Build a down (critical) metric result."""
    r: dict[str, Any] = {"status": "down", "alarm": True, "message": message, **extra}
    if value is not None:
        r["value"] = value
    return r


# ---------------------------------------------------------------------------
# Layer 1: infrastructure probes
# ---------------------------------------------------------------------------

def _parse_dsn_port(dsn: str, default: int) -> int:
    """Extract a TCP port from a SQLAlchemy/redis DSN for raw ping fallback."""
    try:
        # postgresql+asyncpg://user:pw@host:5433/db  ->  host:5433
        host_part = dsn.split("@", 1)[1].split("/", 1)[0]
        if ":" in host_part:
            return int(host_part.rsplit(":", 1)[1])
    except Exception:
        pass
    return default


async def check_postgres() -> dict[str, Any]:
    """Probe PostgreSQL via a real SELECT 1."""
    start = time.monotonic()
    try:
        conn = await asyncio.wait_for(
            asyncpg.connect(settings.database_url.replace("+asyncpg", "")),
            timeout=10,
        )
        try:
            await conn.fetchval("SELECT 1")
        finally:
            await conn.close()
        latency = round((time.monotonic() - start) * 1000, 1)
        return ok(latency_ms=latency)
    except Exception as e:
        return critical(f"PostgreSQL 不可达: {type(e).__name__}", error=str(e))


async def _redis_probe_with_retry(
    operation: Callable[[], Awaitable[_T]],
    attempts: int = 3,
    delay: float = 0.6,
) -> _T:
    """Run a fresh Redis probe, retrying transient WSL2 localhost-forwarding
    failures (Windows error 64: network name no longer available).

    A single failed handshake is not evidence that Redis is down; only a
    persistent failure should raise a critical alert.
    """
    last_exc: Exception | None = None
    for attempt in range(attempts):
        try:
            return await operation()
        except Exception as exc:  # noqa: BLE001 - probe must not crash the monitor
            last_exc = exc
            if attempt < attempts - 1:
                await asyncio.sleep(delay)
    assert last_exc is not None
    raise last_exc


async def check_redis() -> dict[str, Any]:
    """Probe Redis via PING over the configured broker URL."""
    start = time.monotonic()
    # redis_url is db 0; broker is db 1 but a ping works on any db.
    redis_url = settings.redis_url
    try:
        async def _ping() -> bool:
            client = from_url(redis_url, decode_responses=True, protocol=2)
            try:
                return bool(await asyncio.wait_for(client.ping(), timeout=10))
            finally:
                await client.aclose()

        pong = await _redis_probe_with_retry(_ping)
        latency = round((time.monotonic() - start) * 1000, 1)
        return ok(latency_ms=latency) if pong else critical("Redis PING 未返回 PONG")
    except Exception as e:
        return critical(f"Redis 不可达: {type(e).__name__}", error=str(e))


async def check_workers() -> dict[str, Any]:
    """Probe Celery worker liveness via the ``unacked_index`` sorted set.

    Workers run with ``--without-gossip`` and write no heartbeat keys. Instead
    we infer liveness from the ``unacked_index`` zset that Kombu updates with a
    timestamp each time a message is delivered to a worker. If the newest entry
    is newer than WORKER_HEARTBEAT_TIMEOUT, at least one worker is actively
    consuming.

    Returns the metric result and the newest unacked timestamp (for beat
    inference) via the ``unacked_ts`` field.
    """
    try:
        async def _probe() -> tuple[int, float | None, int]:
            client = from_url(settings.celery_broker_url, decode_responses=True, protocol=2)
            try:
                unacked_count = await client.zcard("unacked_index")
                latest_ts = None
                if unacked_count:
                    top = await client.zrange("unacked_index", -1, -1, withscores=True)
                    if top:
                        latest_ts = float(top[0][1])
                # 队列积压: unacked 为空只说明"此刻没有任务在执行" —— 深夜
                # 队列清空的健康状态曾被误报成 worker 宕机 critical。只有
                # "有消息在排队却无人消费"才是真宕机信号。
                pending = 0
                for q in BUSINESS_QUEUES:
                    pending += int(await client.llen(q) or 0)
                return unacked_count, latest_ts, pending
            finally:
                await client.aclose()

        unacked_count, latest_ts, pending_total = await _redis_probe_with_retry(_probe)
    except Exception as e:
        return critical(f"无法查询 worker 活动: {type(e).__name__}", error=str(e))

    if latest_ts is None:
        if pending_total > 0:
            return critical(
                f"有 {pending_total} 条消息排队但无 worker 消费（unacked 为空），worker 可能未在运行",
                unacked=0, pending=pending_total,
            )
        return ok(
            alive_workers="idle",
            unacked=0,
            pending=pending_total,
            note="队列空闲且无任务在执行 —— 正常低负载状态，不代表 worker 宕机",
        )

    age = _utcnow().timestamp() - latest_ts
    stale = age > WORKER_HEARTBEAT_TIMEOUT.total_seconds()

    # 「最近 N 分钟没有新消息投递」不是宕机: beat 的派发间隔本身就是 15~30
    # 分钟, 低负载时段超过 10 分钟没有任何投递是常态。真正要抓的是
    # 「队列里有消息在等, 却没有人来拿」 —— 那才是 worker 停滞。
    # (实测 2026-11-25: 队列全空、任务正常执行, 仅因 34 分钟没有新投递
    # 就报了双 critical, PC 端全站挂红幅。)
    if pending_total == 0:
        return ok(
            alive_workers="active" if not stale else "idle",
            unacked=unacked_count,
            pending=pending_total,
            last_consume_age_s=round(age, 0),
            unacked_ts=latest_ts,
            note=(
                "队列空闲且最近无新投递 —— 正常低负载状态, 不代表 worker 宕机"
                if stale else None
            ),
        )
    if stale:
        return critical(
            f"有 {pending_total} 条消息排队但 {int(age/60)} 分钟无人消费，worker 疑似停滞",
            unacked=unacked_count, last_consume_age_s=round(age, 0), unacked_ts=latest_ts,
        )
    return ok(
        alive_workers="active",
        unacked=unacked_count,
        pending=pending_total,
        last_consume_age_s=round(age, 0),
        unacked_ts=latest_ts,
    )


async def check_beat_activity(recent_dispatch: float | None, queue_total: int) -> dict[str, Any]:
    """Probe Celery beat liveness.

    Beat writes no heartbeat. We infer liveness from two signals:
      1. ``recent_dispatch``: timestamp of newest task delivered (from worker
         unacked probe) — if recent, both worker and beat are clearly alive.
      2. ``queue_total``: total pending messages. Beat is a producer; if
         queues are empty AND no recent dispatch, beat may be stopped. This is
         only informational (empty queues can be healthy when workers keep up).
    """
    # 两处"推不出 beat 信号"都是**信息级**而非告警: beat 无心跳, 空队列+
    # 无投递 / 低负载长间隔都是常态, 真停滞会由 worker 探针 (队列积压无人
    # 消费) 与数据新鲜度探针抓住。alarm=True 曾让整体常驻 degraded,
    # 淹没真告警 (2026-11-28 生产实测: 告警列表被它每天刷一遍)。
    if recent_dispatch is None and queue_total == 0:
        return ok(
            note="无法确定 beat 状态：无任务且队列为空 (beat 无心跳, 信息级)",
            beat_signal="indeterminate",
        )
    if recent_dispatch is not None:
        age = _utcnow().timestamp() - recent_dispatch
        if age > BEAT_HEARTBEAT_TIMEOUT.total_seconds():
            return ok(
                note=(
                    f"最近 {int(age/60)} 分钟无任务投递 —— 队列空时属正常低负载, "
                    "不判定 beat 停滞 (信息级)"
                ),
                beat_signal="indeterminate",
                last_dispatch_age_s=round(age, 0),
            )
    return ok(last_dispatch_age_s=round(_utcnow().timestamp() - (recent_dispatch or _utcnow().timestamp()), 0))


# ---------------------------------------------------------------------------
# Layer 2: data freshness probes
# ---------------------------------------------------------------------------

async def _get_freshness(conn: asyncpg.Connection) -> dict[str, datetime | int | None]:
    rows = await conn.fetch(
        r"""
        SELECT
          -- "最近一次采集" = **系统最近一次尝试采集的时刻**，不是"最近一篇文章
          -- 自称的发布时间"。
          --
          -- 之前用 ``max(fetched_at) FROM articles`` —— 那是文章**原文的发布
          -- 时间**。抓一批规范性文件库里的旧文件（发布于几个月前）时，
          -- max(fetched_at) 就停在那个老日期上，于是报出
          -- "采集停滞 9.2 小时（最后采集于 11-04 15:35）" —— 实际那 9.2
          -- 小时里系统一直在正常抓取（每分钟都有新文章入库）。
          --
          -- ``sources.last_fetch_at`` 才是"采集管道还在动"的准确信号：每次
          -- 抓取尝试都会更新它（``record_crawl_result`` 里无条件设置）。
          (SELECT max(last_fetch_at) FROM sources)                AS last_fetch,
          (SELECT max(updated_at)   FROM articles WHERE "p2_raw_score" IS NOT NULL) AS last_score,
          -- 今日文章数: created_at 是 timestamptz, 直接 ::date 会按**会话时区**
          -- 取日历日, 而右侧按 UTC 取日 —— 会话时区非 UTC 时"今日"边界错位
          -- 最长 24h。两侧统一先 AT TIME ZONE 'UTC' 再取日期。
          (SELECT count(*)          FROM articles WHERE (created_at AT TIME ZONE 'UTC')::date = (now() AT TIME ZONE 'UTC')::date) AS today_count,
          (SELECT count(*)          FROM articles)                     AS total
        """
    )
    return dict(rows[0]) if rows else {}


async def check_data_freshness() -> dict[str, Any]:
    """Probe whether the pipeline is actively producing data."""
    try:
        conn = await asyncio.wait_for(
            asyncpg.connect(settings.database_url.replace("+asyncpg", "")),
            timeout=10,
        )
        try:
            data = await _get_freshness(conn)
        finally:
            await conn.close()
    except Exception as e:
        return critical(f"无法查询数据新鲜度: {type(e).__name__}", error=str(e))

    now = _utcnow()
    last_fetch = data.get("last_fetch")
    last_score = data.get("last_score")
    today = data.get("today_count") or 0
    total = data.get("total") or 0

    # Determine fetch freshness.
    if last_fetch is None:
        fetch = critical("从未采集过任何文章")
    else:
        # asyncpg 对 timestamptz 返回 datetime；dict 的值类型是逐键联合，这里收窄
        fetch_at = cast(datetime, last_fetch)
        # asyncpg returns tz-aware for timestamptz; ensure tz-aware.
        if fetch_at.tzinfo is None:
            fetch_at = fetch_at.replace(tzinfo=UTC)
        age = now - fetch_at
        if age > FRESHNESS_FETCH_CRIT:
            fetch = critical(
                f"采集停滞 {format_age(age)}（最后采集于 {fetch_at:%m-%d %H:%M}）",
                last_fetch_age_h=round(age.total_seconds() / 3600, 1),
            )
        elif age > FRESHNESS_FETCH_WARN:
            fetch = warn(
                f"采集缓慢，已 {format_age(age)} 未更新",
                last_fetch_age_h=round(age.total_seconds() / 3600, 1),
            )
        else:
            fetch = ok(last_fetch_age_min=round(age.total_seconds() / 60, 1))

    # Today's throughput as a soft signal.
    throughput = ok(today_count=today, total_articles=total)
    # last_score 键运行时是 datetime（max(updated_at)），同样从逐键联合里收窄
    return {
        "last_fetch": fetch,
        "throughput": throughput,
        "last_score": _score_freshness(now, cast("datetime | None", last_score)),
    }


def _score_freshness(now: datetime, last_score: datetime | None) -> dict[str, Any]:
    if last_score is None:
        return warn("尚无 LLM 评分数据")
    if last_score.tzinfo is None:
        last_score = last_score.replace(tzinfo=UTC)
    age = now - last_score
    if age > FRESHNESS_SCORE_WARN:
        return warn(f"评分停滞 {format_age(age)}", last_score_age_h=round(age.total_seconds() / 3600, 1))
    return ok(last_score_age_min=round(age.total_seconds() / 60, 1))


def format_age(td: timedelta) -> str:
    """Human-readable age like '3.5 小时' or '12 分钟'."""
    mins = td.total_seconds() / 60
    if mins < 60:
        return f"{int(mins)} 分钟"
    return f"{round(mins / 60, 1)} 小时"


# ---------------------------------------------------------------------------
# Layer 3: queue backlog probe (read all known queues)
# ---------------------------------------------------------------------------

async def check_queues(recent_dispatch_ts: float | None = None) -> tuple[dict[str, Any], float | None]:
    """Probe Celery queue lengths from the broker.

    Returns (result, most_recent_dispatch_ts). The timestamp is derived from
    the newest message id present in any queue when available.
    """
    queues = list(BUSINESS_QUEUES)
    try:
        async def _probe() -> dict[str, int]:
            client = from_url(settings.celery_broker_url, decode_responses=True, protocol=2)
            try:
                lengths: dict[str, int] = {}
                for q in queues:
                    lengths[q] = await client.llen(q)
                return lengths
            finally:
                await client.aclose()

        lengths = await _redis_probe_with_retry(_probe)
        total = sum(lengths.values())
        # Recent dispatch: use broker 'unacked_index' score if present, else None.
        recent = recent_dispatch_ts
    except Exception as e:
        return critical(f"无法读取队列: {type(e).__name__}", error=str(e)), recent_dispatch_ts

    if total > QUEUE_BACKLOG_CRIT:
        res = critical(f"队列积压严重：{total} 条", queues=lengths, total=total)
    elif total > QUEUE_BACKLOG_WARN:
        res = warn(f"队列积压：{total} 条", queues=lengths, total=total)
    else:
        res = ok(queues=lengths, total=total)
    return res, recent


# ---------------------------------------------------------------------------
# Layer 4: external dependency probes
# ---------------------------------------------------------------------------

def classify_probe_status(name: str, status_code: int, latency_ms: float) -> dict[str, Any]:
    """把外部依赖的 HTTP 状态码归类成探针结果。

    401/402/403 是**账户层故障**(密钥失效/余额不足): 2026-11-25 DeepSeek
    余额耗尽一整天, 真实调用全部 402, 这个探针却一直返回 healthy ——
    因为旧逻辑把"状态码 < 500"一律当正常。这些码必须直接判 down。
    其余 4xx 是探针自身的请求问题(如探测报文不被接受), 降级即可。
    """
    if status_code < 400:
        return ok(latency_ms=latency_ms, http_status=status_code)
    if status_code in (401, 402, 403):
        return critical(
            f"{name} 认证/计费被拒（HTTP {status_code}）: API key 失效或账户余额不足",
            latency_ms=latency_ms, http_status=status_code,
        )
    return warn(f"{name} 返回 HTTP {status_code}", latency_ms=latency_ms, http_status=status_code)


async def _probe_http(name: str, method: str, url: str, headers: dict | None,
                      json_body: dict | None) -> dict[str, Any]:
    start = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=EXTERNAL_TIMEOUT) as cx:
            resp = await cx.request(method, url, headers=headers, json=json_body)
        latency = round((time.monotonic() - start) * 1000, 1)
        return classify_probe_status(name, resp.status_code, latency)
    except TimeoutError:
        return warn(f"{name} 探活超时（{int(EXTERNAL_TIMEOUT)}s）")
    except Exception as e:
        return warn(f"{name} 不可达: {type(e).__name__}", error=str(e))


async def check_scoring_llm() -> dict[str, Any]:
    """Probe the configured scoring LLM with a minimal chat completion.

    探针跟随 settings.scoring_provider, 不再写死 DeepSeek —— 换提供商
    (GLM/Kimi/DeepSeek) 时健康检查自动跟着走。旧逻辑把「HTTP < 500」
    一律当健康, 余额耗尽 (402) 一整天都显示正常; classify_probe_status
    已把 401/402/403 判 down。
    """
    from app.services.llm_scoring.factory import create_llm_client

    try:
        client = create_llm_client(settings.scoring_provider)
    except ValueError as e:
        return warn(f"评分 LLM ({settings.scoring_provider}) 未配置: {e}")
    result = await _probe_http(
        f"评分LLM({client.provider_name}/{client.model})",
        "POST",
        client.API_URL,
        headers={"Authorization": f"Bearer {client.api_key}"},
        json_body={
            "model": client.model,
            "messages": [{"role": "user", "content": "hi"}],
            "max_tokens": 1,
        },
    )
    # 备用已武装时, 主选的账户级故障不再等于业务中断 —— _post_chat 出口
    # 会自动切备用重发 (GLM 限流时 MiniMax 兜底, 2026-11-25 生产实测:
    # 探针 429 告警与业务健康并存)。down 降一级为 degraded 并注明。
    fallback_armed = bool((settings.llm_fallback_provider or "").strip())
    if fallback_armed and result.get("status") == "down":
        extras = {k: v for k, v in result.items() if k not in ("status", "alarm", "message")}
        result = warn(
            f"{result['message']} —— 备用 {settings.llm_fallback_provider} 已自动接管, 业务不受影响",
            **extras,
        )
    return result


# 兼容别名: 旧调用方/日志里的名字
check_deepseek = check_scoring_llm


async def check_minimax() -> dict[str, Any]:
    """Probe MiniMax (embedding) API with a minimal embedding request."""
    api_key = settings.embedding_api_key
    if not api_key:
        return warn("Embedding API key 未配置")
    return await _probe_http(
        "MiniMax", "POST", "https://api.minimax.chat/v1/embeddings",
        headers={"Authorization": f"Bearer {api_key}"},
        json_body={"model": "embo-01", "texts": ["hi"], "type": "db"},
    )


async def check_wechat_api() -> dict[str, Any]:
    """观测容器到微信 API 的可达性 (仅 warn 级, 不参与 overall 评分)。

    2026-11-24 遗留: 容器到 api.weixin.qq.com 的请求在连接层失败, 小程序
    code2session 路径 502 (登录主路径靠云托管网关注入头, 不受影响; 新增的
    /auth/wechat/bind 在网关通道下同样走注入头)。此前这个故障完全不可观测
    —— 探针只覆盖 DeepSeek/MiniMax。探测点用 sns/oauth2 的空参数请求:
    预期 HTTP 200 + errcode JSON (参数错没关系, 我们只测连通)。
    """
    result = await _probe_http(
        "微信API",
        "GET",
        "https://api.weixin.qq.com/sns/oauth2/access_token?appid=x&secret=x&code=x&grant_type=authorization_code",
        headers=None,
        json_body=None,
    )
    # 信息级探针: 静默登录走云托管网关注入头, 不依赖此通道; TLS 拦截
    # (2026-11-27 查明: 出口自签证书) 对业务无影响。alarm=False 使它
    # 不参与整体状态评分, 只保留诊断可见性。
    if result.get("alarm"):
        result = ok(
            reachable=False,
            note=f"informational: {result.get('message')}",
            **{k: v for k, v in result.items() if k not in ("status", "alarm", "message")},
        )
    return result
