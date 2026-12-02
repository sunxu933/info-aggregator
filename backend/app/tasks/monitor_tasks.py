"""
Monitoring tasks for platform health checks.

P0 #11 (2026-06-30): 四维监控指标.
每个指标独立 task, 由 orchestrator (run_monitoring_task) 统一触发.
出口: logger.warning (项目暂无外部通知基建, 后续可接钉钉/企微/webhook).

指标:
  1. 采集成功率 < 95%   — FetchTask 最近 24h 失败率
  2. 队列堆积 > 1000     — Celery 队列积压 (Redis LLEN)
  3. LLM 失败率 > 10%    — 文章 phase1/phase2 空分率
  4. 信源失效率 > 20%    — Source 连续失败 >= 5
"""

import asyncio
import contextlib
from datetime import timedelta
from typing import Any

from redis.asyncio import from_url
from sqlalchemy import func, select

from app.core.config import settings
from app.db.base import get_db_context
from app.models.article import Article
from app.models.source import Source
from app.tasks.celery_app import celery_app
from app.utils.logger import get_logger
from app.utils.timeutils import utcnow_naive

logger = get_logger(__name__)

# 阈值常量
FETCH_SUCCESS_THRESHOLD = 0.95        # 采集成功率 >= 95%
QUEUE_BACKLOG_THRESHOLD = 1000         # 队列堆积 <= 1000
LLM_FAILURE_THRESHOLD = 0.10           # LLM 失败率 <= 10%
SOURCE_FAILURE_THRESHOLD = 0.20        # 信源失效率 <= 20%

# Celery 已知队列
CELERY_QUEUES = ["celery", "fetch", "scoring", "discovery"]


# ---------------------------------------------------------------------------
# 指标 1: 采集成功率
# ---------------------------------------------------------------------------


@celery_app.task(name="app.tasks.monitor_tasks.check_fetch_success_rate")
def check_fetch_success_rate() -> dict[str, Any]:
    """
    检查过去 24h 的采集成功率.

    查询 FetchTask 表, 按 status=failed 计数.
    若成功率 < 95%, logger.warning.

    Returns:
        Dict with monitoring result
    """
    try:
        return asyncio.run(_check_fetch_success_rate_async())
    except Exception as e:
        logger.error(f"check_fetch_success_rate failed: {e}", exc_info=True)
        return {"metric": "fetch_success_rate", "alarm": False, "error": str(e)}


async def _check_fetch_success_rate_async() -> dict[str, Any]:
    """Async implementation.

    口径与 orchestrator 完全一致（当前健康度：最近 1 小时 + 停滞判据），
    避免同一个指标有两套算法。详见
    ``app/services/monitoring/metrics.py``。
    """
    from app.services.monitoring.metrics import compute_fetch_success_metric

    async with get_db_context() as db:
        result = await compute_fetch_success_metric(db)

    rate = result.get("value", 1.0)
    failed = result.get("failed", 0)
    total = result.get("total", 0)

    if result.get("alarm"):
        logger.warning(
            f"[MONITOR] {result.get('message', '采集成功率异常')} "
            f"({failed}/{total} failed)"
        )
    else:
        logger.info(
            f"[monitor] fetch_success_rate: {rate:.1%} "
            f"({failed}/{total} failed, 最近 {result.get('window_hours', 1)} 小时)"
        )

    return {"metric": "fetch_success_rate", **result}


# ---------------------------------------------------------------------------
# 指标 2: Celery 队列堆积
# ---------------------------------------------------------------------------


@celery_app.task(name="app.tasks.monitor_tasks.check_queue_backlog")
def check_queue_backlog() -> dict[str, Any]:
    """
    检查 Celery 各队列积压大小.

    用 Redis LLEN 查询每个已知队列的消息数.
    任一队列 > 1000 则报警.

    Returns:
        Dict with monitoring result
    """
    try:
        return asyncio.run(_check_queue_backlog_async())
    except Exception as e:
        logger.error(f"check_queue_backlog failed: {e}", exc_info=True)
        return {"metric": "queue_backlog", "alarm": False, "error": str(e)}


async def _check_queue_backlog_async() -> dict[str, Any]:
    """Async implementation using Redis LLEN."""
    redis_client = from_url(settings.redis_url, decode_responses=True, protocol=2)
    try:
        queue_sizes: dict[str, int] = {}
        alarm = False
        max_size = 0
        worst_queue = ""

        for q in CELERY_QUEUES:
            # Celery uses two key patterns for queues:
            #   celery (default): unacked + reserved
            #   named queues:     <name> (list)
            try:
                size = await redis_client.llen(q)
                queue_sizes[q] = size
                if size > max_size:
                    max_size = size
                    worst_queue = q
                if size > QUEUE_BACKLOG_THRESHOLD:
                    alarm = True
            except Exception as e:
                queue_sizes[q] = -1
                logger.debug(f"[monitor] Redis LLEN {q} failed: {e}")

        if alarm:
            logger.warning(
                f"[MONITOR] Celery 队列堆积: {worst_queue}={max_size}, "
                f"阈值={QUEUE_BACKLOG_THRESHOLD}. 队列状态: {queue_sizes}"
            )
        else:
            logger.info(f"[monitor] queue backlog: {queue_sizes}")

        return {
            "metric": "queue_backlog",
            "queues": queue_sizes,
            "max_queue": worst_queue,
            "max_size": max_size,
            "threshold": QUEUE_BACKLOG_THRESHOLD,
            "alarm": alarm,
        }
    finally:
        # 【真 bug 修复】contextlib.suppress 是同步上下文管理器，``async with``
        # 在 Python 3.13 上必抛 TypeError（无 __aenter__），导致每次队列堆积
        # 检查都在 finally 里失败、任务永远返回 error dict 且 Redis 连接不被
        # 关闭。改回同步 ``with``（内部 await 正常工作，异常仍被吞掉）。
        with contextlib.suppress(Exception):
            await redis_client.close()


# ---------------------------------------------------------------------------
# 指标 3: LLM 评分失败率
# ---------------------------------------------------------------------------


@celery_app.task(name="app.tasks.monitor_tasks.check_llm_failure_rate")
def check_llm_failure_rate() -> dict[str, Any]:
    """
    检查 LLM 自动评分失败率.

    查询过去 24h 已处理的文章 (processing_status != 'pending').
    若 final_score 为空的文章比例 > 10% 则报警.
    这间接反映 LLM 评分/embedding 环节的失败率.

    Returns:
        Dict with monitoring result
    """
    try:
        return asyncio.run(_check_llm_failure_rate_async())
    except Exception as e:
        logger.error(f"check_llm_failure_rate failed: {e}", exc_info=True)
        return {"metric": "llm_failure_rate", "alarm": False, "error": str(e)}


async def _check_llm_failure_rate_async() -> dict[str, Any]:
    """Async implementation."""
    cutoff = utcnow_naive() - timedelta(hours=24)

    async with get_db_context() as db:
        # Total processed articles in last 24h
        total_result = await db.execute(
            select(func.count(Article.id)).where(
                Article.fetched_at >= cutoff,
                Article.processing_status != "pending",
            )
        )
        total = total_result.scalar() or 0

        if total == 0:
            logger.info("[monitor] llm_failure_rate: no processed articles in last 24h")
            return {"metric": "llm_failure_rate", "value": 0.0, "threshold": LLM_FAILURE_THRESHOLD, "alarm": False}

        # Articles where all scoring is None (scoring failed entirely)
        failed_result = await db.execute(
            select(func.count(Article.id)).where(
                Article.fetched_at >= cutoff,
                Article.processing_status != "pending",
                Article.p1_raw_score.is_(None),
                Article.p2_raw_score.is_(None),
                Article.final_rank_score.is_(None),
            )
        )
        failed = failed_result.scalar() or 0

        failure_rate = failed / total
        threshold = LLM_FAILURE_THRESHOLD
        alarm = failure_rate > threshold

        if alarm:
            logger.warning(
                f"[MONITOR] LLM 失败率 {failure_rate:.1%} > {threshold:.0%} "
                f"({failed}/{total} 文章全维度评分空白)"
            )
        else:
            logger.info(
                f"[monitor] llm_failure_rate: {failure_rate:.1%} "
                f"({failed}/{total} failed)"
            )

        return {
            "metric": "llm_failure_rate",
            "value": round(failure_rate, 4),
            "threshold": threshold,
            "total_articles": total,
            "failed_articles": failed,
            "alarm": alarm,
        }


# ---------------------------------------------------------------------------
# 指标 4: 信源失效率
# ---------------------------------------------------------------------------


@celery_app.task(name="app.tasks.monitor_tasks.check_source_failure_rate")
def check_source_failure_rate() -> dict[str, Any]:
    """
    检查活跃信源的失效率.

    活跃信源 (is_active=True) 中 consecutives_failures >= 5 的比例.
    若 > 20% 则报警.

    Returns:
        Dict with monitoring result
    """
    try:
        return asyncio.run(_check_source_failure_rate_async())
    except Exception as e:
        logger.error(f"check_source_failure_rate failed: {e}", exc_info=True)
        return {"metric": "source_failure_rate", "alarm": False, "error": str(e)}


async def _check_source_failure_rate_async() -> dict[str, Any]:
    """Async implementation."""
    async with get_db_context() as db:
        # Total active sources
        total_result = await db.execute(
            select(func.count(Source.id)).where(
                Source.is_active == True,
            )
        )
        total = total_result.scalar() or 0

        if total == 0:
            logger.info("[monitor] source_failure_rate: no active sources")
            return {"metric": "source_failure_rate", "value": 0.0, "threshold": SOURCE_FAILURE_THRESHOLD, "alarm": False}

        # Failed sources (consecutive_failures >= 5 or never crawled)
        failed_result = await db.execute(
            select(func.count(Source.id)).where(
                Source.is_active == True,
                Source.consecutive_failures >= 5,
            )
        )
        failed = failed_result.scalar() or 0

        # Also count sources that have never been crawled
        never_crawled_result = await db.execute(
            select(func.count(Source.id)).where(
                Source.is_active == True,
                Source.last_crawl_at.is_(None),
            )
        )
        never_crawled = never_crawled_result.scalar() or 0

        # De-duplicated count: a source may match BOTH conditions.
        from sqlalchemy import or_ as _or
        failing_result = await db.execute(
            select(func.count(Source.id)).where(
                Source.is_active == True,
                _or(Source.consecutive_failures >= 5, Source.last_crawl_at.is_(None)),
            )
        )
        failing_union = failing_result.scalar() or 0
        failure_rate = failing_union / total
        threshold = SOURCE_FAILURE_THRESHOLD
        alarm = failure_rate > threshold

        if alarm:
            logger.warning(
                f"[MONITOR] 信源失效率 {failure_rate:.1%} > {threshold:.0%}: "
                f"{failed} 连续失败 + {never_crawled} 从未爬取 / {total} 总数"
            )
        else:
            logger.info(
                f"[monitor] source_failure_rate: {failure_rate:.1%} "
                f"({failed} consec_fail, {never_crawled} never_crawled / {total})"
            )

        return {
            "metric": "source_failure_rate",
            "value": round(failure_rate, 4),
            "threshold": threshold,
            "total_sources": total,
            "failed_sources": failed,
            "never_crawled": never_crawled,
            "alarm": alarm,
        }


# ---------------------------------------------------------------------------
# Orchestrator: 统一触发所有监控检查
# ---------------------------------------------------------------------------


@celery_app.task(name="app.tasks.monitor_tasks.run_monitoring")
def run_monitoring() -> dict[str, Any]:
    """
    Run the full monitoring pipeline.

    Delegates to :mod:`app.services.monitoring.orchestrator` which probes
    infrastructure, data freshness, external dependencies and business
    metrics, persists a snapshot and reconciles alerts. Scheduled every 5
    minutes by Celery beat.

    任务自身崩溃时也要**留尸**: 把异常写成一条 down 快照。否则监控一挂,
    最新快照就永久停在出事前那一刻 (2026-11-26 生产实测: 快照停在 00:50
    UTC, 24 小时无人发现 —— 因为错误只进了容器 stdout)。
    """
    try:
        return asyncio.run(_run_orchestrator_async())
    except Exception as e:
        logger.error(f"run_monitoring failed: {e}", exc_info=True)
        try:
            import traceback as _tb

            async def _persist_failure() -> None:
                from app.db.base import get_db_context
                from app.services.monitoring.store import save_snapshot

                tb_head = "".join(
                    _tb.format_exception(type(e), e, e.__traceback__)[-4:]
                )[:1500]
                async with get_db_context() as db:
                    await save_snapshot(
                        db,
                        "down",
                        1,
                        {
                            "error": {
                                "status": "down",
                                "alarm": True,
                                "message": f"run_monitoring 崩溃: {type(e).__name__}: {e}",
                                "traceback_tail": tb_head,
                            },
                        },
                    )

            asyncio.run(_persist_failure())
        except Exception as persist_err:  # noqa: BLE001
            logger.error(f"run_monitoring failure-persist also failed: {persist_err}")
        return {"success": False, "error": str(e)}


async def _run_orchestrator_async() -> dict[str, Any]:
    """Async wrapper that runs the monitoring orchestrator."""
    from app.services.monitoring.orchestrator import run_full_monitoring
    result = await run_full_monitoring()
    return {"success": True, **result}


@celery_app.task(name="app.tasks.monitor_tasks.cleanup_snapshots")
def cleanup_snapshots(keep_days: int = 7) -> dict[str, Any]:
    """Delete monitoring snapshots older than ``keep_days`` days."""
    try:
        from app.tasks.celery_app import mark_daily_task_completed

        result = asyncio.run(_cleanup_snapshots_async(keep_days))
        if result.get("success"):
            mark_daily_task_completed("monitor-cleanup-daily")
        return result
    except Exception as e:
        logger.error(f"cleanup_snapshots failed: {e}", exc_info=True)
        return {"success": False, "error": str(e)}


async def _cleanup_snapshots_async(keep_days: int) -> dict[str, Any]:
    from app.db.base import get_db_context
    from app.services.monitoring.store import cleanup_old_snapshots
    async with get_db_context() as db:
        deleted = await cleanup_old_snapshots(db, keep_days=keep_days)
    logger.info(f"[monitor] cleaned up {deleted} snapshots older than {keep_days}d")
    return {"success": True, "deleted": deleted}



__all__ = [
    "check_fetch_success_rate",
    "check_queue_backlog",
    "check_llm_failure_rate",
    "check_source_failure_rate",
    "run_monitoring",
    "cleanup_snapshots",
]
