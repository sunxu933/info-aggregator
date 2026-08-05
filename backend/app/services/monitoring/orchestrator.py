"""
Monitoring orchestrator.

Runs all health probes, aggregates them into a single snapshot dict, persists
it via the store layer, and returns the result. This is the single entry point
called by the Celery monitoring task.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from app.db.base import get_db_context
from app.services.monitoring import checks as C
from app.services.monitoring.store import save_snapshot
from app.utils.logger import get_logger

logger = get_logger(__name__)

# Existing business metrics (threshold-based, reused from monitor_tasks logic).
FETCH_SUCCESS_THRESHOLD = 0.95
LLM_FAILURE_THRESHOLD = 0.10
SOURCE_FAILURE_THRESHOLD = 0.20


async def _run_infrastructure() -> dict[str, Any]:
    """Run all infrastructure probes concurrently."""
    postgres, redis, workers = await asyncio.gather(
        C.check_postgres(), C.check_redis(), C.check_workers()
    )
    return {"postgres": postgres, "redis": redis, "workers": workers}


async def _run_external() -> dict[str, Any]:
    """Run external dependency probes concurrently."""
    deepseek, minimax = await asyncio.gather(C.check_deepseek(), C.check_minimax())
    return {"deepseek": deepseek, "minimax": minimax}


async def _run_business_metrics() -> dict[str, Any]:
    """Run the legacy threshold-based business checks.

    These reuse the logic originally in monitor_tasks.py (fetch success rate,
    queue backlog is now handled by checks.check_queues, LLM failure rate,
    source failure rate) but are re-implemented here as async helpers reading
    from the same DB so the orchestrator owns a single coherent flow.
    """
    from datetime import timedelta

    from sqlalchemy import func, select

    from app.models.article import Article
    from app.models.fetch_task import FetchTask
    from app.models.source import Source

    results: dict[str, Any] = {}
    cutoff = datetime.now(UTC) - timedelta(hours=24)

    async with get_db_context() as db:
        # Fetch success rate over last 24h.
        total_r = await db.execute(
            select(func.count(FetchTask.id)).where(
                FetchTask.created_at >= cutoff,
                FetchTask.status.in_(["completed", "failed"]),
            )
        )
        total = total_r.scalar() or 0
        if total == 0:
            results["fetch_success_rate"] = C.ok(value=1.0, threshold=FETCH_SUCCESS_THRESHOLD, note="24h 内无任务")
        else:
            failed_r = await db.execute(
                select(func.count(FetchTask.id)).where(
                    FetchTask.created_at >= cutoff, FetchTask.status == "failed"
                )
            )
            failed = failed_r.scalar() or 0
            rate = (total - failed) / total
            if rate < FETCH_SUCCESS_THRESHOLD:
                results["fetch_success_rate"] = C.critical(
                    f"采集成功率 {rate:.1%} < {FETCH_SUCCESS_THRESHOLD:.0%}（{failed}/{total} 失败）",
                    value=round(rate, 4), threshold=FETCH_SUCCESS_THRESHOLD,
                    total=total, failed=failed,
                )
            else:
                results["fetch_success_rate"] = C.ok(
                    value=round(rate, 4), threshold=FETCH_SUCCESS_THRESHOLD, total=total, failed=failed
                )

        # LLM failure rate: null-rate among articles ELIGIBLE for scoring.
        # Only count articles the scoring pipeline would actually attempt
        # (content >= 100 chars, not duplicate, not deleted). Articles with
        # empty/near-empty content are fetch-quality issues (paywalls, JS-only
        # pages, anti-scraping blocks), NOT LLM failures -- counting them here
        # would make this metric alarm constantly under normal fetch noise.
        eligible_common = (
            Article.created_at >= cutoff,
            Article.is_duplicate == False,  # noqa: E712
            Article.is_deleted == False,  # noqa: E712
            Article.content.is_not(None),
            func.length(Article.content) >= 100,
        )
        recent_r = await db.execute(
            select(func.count(Article.id)).where(*eligible_common)
        )
        recent_total = recent_r.scalar() or 0
        scored_r = await db.execute(
            select(func.count(Article.id)).where(
                *eligible_common, Article.p1_raw_score.is_not(None)
            )
        )
        scored = scored_r.scalar() or 0
        if recent_total == 0:
            results["llm_failure_rate"] = C.ok(value=0.0, threshold=LLM_FAILURE_THRESHOLD, note="无近期文章")
        else:
            null_rate = 1.0 - (scored / recent_total)
            if null_rate > LLM_FAILURE_THRESHOLD:
                results["llm_failure_rate"] = C.critical(
                    f"LLM 空分率 {null_rate:.1%} > {LLM_FAILURE_THRESHOLD:.0%}",
                    value=round(null_rate, 4), threshold=LLM_FAILURE_THRESHOLD,
                )
            else:
                results["llm_failure_rate"] = C.ok(
                    value=round(null_rate, 4), threshold=LLM_FAILURE_THRESHOLD
                )

        # Source failure rate. Use OR (de-duplicated) so a source that both
        # has high consecutive failures AND was never crawled is counted once.
        s_total_r = await db.execute(select(func.count(Source.id)).where(Source.is_active.is_(True)))
        s_total = s_total_r.scalar() or 0
        if s_total == 0:
            results["source_failure_rate"] = C.ok(value=0.0, threshold=SOURCE_FAILURE_THRESHOLD, note="无活跃信源")
        else:
            from sqlalchemy import or_ as _or
            # total failing (de-duplicated union)
            failing_r = await db.execute(
                select(func.count(Source.id)).where(
                    Source.is_active.is_(True),
                    _or(Source.consecutive_failures >= 5, Source.last_crawl_at.is_(None)),
                )
            )
            failing = failing_r.scalar() or 0
            # component counts for diagnostics (may overlap)
            s_fail_r = await db.execute(
                select(func.count(Source.id)).where(
                    Source.is_active.is_(True), Source.consecutive_failures >= 5
                )
            )
            s_fail = s_fail_r.scalar() or 0
            never_r = await db.execute(
                select(func.count(Source.id)).where(
                    Source.is_active.is_(True), Source.last_crawl_at.is_(None)
                )
            )
            never = never_r.scalar() or 0
            fr = failing / s_total
            if fr > SOURCE_FAILURE_THRESHOLD:
                results["source_failure_rate"] = C.critical(
                    f"信源失效率 {fr:.1%} > {SOURCE_FAILURE_THRESHOLD:.0%}（{failing}/{s_total}）",
                    value=round(fr, 4), threshold=SOURCE_FAILURE_THRESHOLD,
                    failed=s_fail, never_crawled=never, failing_union=failing, total=s_total,
                )
            else:
                results["source_failure_rate"] = C.ok(
                    value=round(fr, 4), threshold=SOURCE_FAILURE_THRESHOLD,
                    failed=s_fail, never_crawled=never, failing_union=failing, total=s_total,
                )

    return results


def _aggregate_status(metrics: dict[str, Any]) -> tuple[str, int]:
    """Compute overall status + alarm count from nested metrics."""
    alarm_count = 0
    has_down = False
    has_degraded = False

    def scan(node: Any) -> None:
        nonlocal alarm_count, has_down, has_degraded
        if isinstance(node, dict):
            if "alarm" in node and node["alarm"]:
                alarm_count += 1
                st = node.get("status")
                if st == "down":
                    has_down = True
                elif st == "degraded":
                    has_degraded = True
            else:
                for v in node.values():
                    scan(v)

    scan(metrics)
    overall = "down" if has_down else ("degraded" if has_degraded else "healthy")
    return overall, alarm_count


async def run_full_monitoring() -> dict[str, Any]:
    """Run every probe, persist the snapshot, return the result dict."""
    start = asyncio.get_event_loop().time()
    now = datetime.now(UTC)

    # Queues first (total informs the beat probe).
    queue_result, _ = await C.check_queues()
    queue_total = queue_result.get("total", 0)

    infrastructure = await _run_infrastructure()
    freshness = await C.check_data_freshness()
    external = await _run_external()
    business = await _run_business_metrics()

    # Worker unacked timestamp is our best signal of recent task dispatch;
    # pass it to the beat probe so both are judged coherently.
    worker_ts = infrastructure.get("workers", {}).get("unacked_ts")
    beat = await C.check_beat_activity(worker_ts, queue_total)

    metrics: dict[str, Any] = {
        "infrastructure": {**infrastructure, "beat": beat},
        "freshness": freshness,
        "external": external,
        "queues": queue_result,
        **business,
    }

    overall_status, alarm_count = _aggregate_status(metrics)
    elapsed = round(asyncio.get_event_loop().time() - start, 2)

    metrics["_meta"] = {
        "checked_at": now.isoformat(),
        "elapsed_s": elapsed,
        "total_metrics": sum(1 for _ in _iter_leaf(metrics)),
    }

    try:
        async with get_db_context() as db:
            snapshot = await save_snapshot(db, overall_status, alarm_count, metrics, now)
        metrics["_meta"]["snapshot_id"] = snapshot.id
    except Exception as e:
        logger.error(f"[monitor] 快照持久化失败: {e}", exc_info=True)
        metrics["_meta"]["persist_error"] = str(e)

    if alarm_count:
        logger.warning(f"[MONITOR] 整体状态={overall_status}, 告警数={alarm_count}, 耗时={elapsed}s")
    else:
        logger.info(f"[monitor] 整体状态={overall_status}, 耗时={elapsed}s")

    return {"overall_status": overall_status, "alarm_count": alarm_count, "metrics": metrics}


def _iter_leaf(metrics: dict[str, Any]):
    for v in metrics.values():
        if isinstance(v, dict):
            if "alarm" in v:
                yield v
            else:
                yield from _iter_leaf(v)
