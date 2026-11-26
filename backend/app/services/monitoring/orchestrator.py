"""
Monitoring orchestrator.

Runs all health probes, aggregates them into a single snapshot dict, persists
it via the store layer, and returns the result. This is the single entry point
called by the Celery monitoring task.
"""
from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from app.db.base import get_db_context
from app.services.monitoring import checks as C
from app.services.monitoring.metrics import compute_fetch_success_metric
from app.services.monitoring.store import save_snapshot
from app.utils.logger import get_logger

logger = get_logger(__name__)

# Existing business metrics (threshold-based, reused from monitor_tasks logic).
# 采集成功率的阈值在 app/services/monitoring/metrics.py（判定口径也在那里）。
LLM_FAILURE_THRESHOLD = 0.10
SOURCE_FAILURE_THRESHOLD = 0.20
# 真实调用失败率的降级门槛与最小样本数（样本太少不判, 避免一两篇噪声报警）。
LLM_CALL_FAIL_RATE_THRESHOLD = 0.5
LLM_CALL_MIN_SAMPLES = 3
# 7 天窗口精排覆盖率的告警门槛: 刻度统一后 final 只属于精排过的文章,
# 覆盖率直接决定各域榜单/门槛能否满员。窗口配额 500/天 vs 日均抓取约 190,
# 稳态应接近 100%; 低于 60% 说明配额/选文/LLM 链路出了问题。
LLM_COVERAGE_WARN_THRESHOLD = 0.60


async def _check_llm_coverage(db: Any) -> dict[str, Any]:
    """7 天窗口内文章的 LLM 精排覆盖率 (刻度统一后榜单健康的核心指标)。"""
    from datetime import timedelta

    from sqlalchemy import and_, func, select

    from app.models.article import Article, ProcessingStatus

    cutoff_date = (datetime.now(UTC) - timedelta(days=7)).date()
    base = and_(
        Article.score_date >= cutoff_date,
        Article.is_duplicate == False,  # noqa: E712
        Article.is_deleted == False,  # noqa: E712
        Article.p1_raw_score.is_not(None),
        Article.processing_status.in_([
            ProcessingStatus.STAGE1_COMPLETED,
            ProcessingStatus.STAGE2_COMPLETED,
            ProcessingStatus.COMPLETED,
            ProcessingStatus.STAGE2_FAILED,
        ]),
    )
    total_r = await db.execute(select(func.count(Article.id)).where(base))
    total = total_r.scalar() or 0
    covered_r = await db.execute(
        select(func.count(Article.id)).where(base, Article.p2_raw_score.is_not(None))
    )
    covered = covered_r.scalar() or 0
    if total == 0:
        return C.ok(value=1.0, covered=0, total=0, note="7 天窗口内暂无候选文章")
    ratio = covered / total
    if ratio < LLM_COVERAGE_WARN_THRESHOLD:
        return C.warn(
            f"7 天窗口精排覆盖率 {ratio:.0%} < {LLM_COVERAGE_WARN_THRESHOLD:.0%}"
            f"（{covered}/{total}）—— 配额/选文/LLM 链路需检查",
            value=round(ratio, 4), covered=covered, total=total,
            threshold=LLM_COVERAGE_WARN_THRESHOLD,
        )
    return C.ok(
        value=round(ratio, 4), covered=covered, total=total,
        threshold=LLM_COVERAGE_WARN_THRESHOLD,
    )


async def _check_llm_call_health() -> dict[str, Any]:
    from app.services.llm_scoring.health import llm_call_snapshot

    snap = await llm_call_snapshot()
    if snap.get("account_error"):
        return C.critical(
            f"LLM 账户异常（密钥失效或余额不足）: {snap['account_error']}",
            ok_calls=snap.get("ok"), failed_calls=snap.get("failed"),
            last_success=snap.get("last_success"),
        )
    ok_count = snap.get("ok")
    fail_count = snap.get("failed")
    if ok_count is None or fail_count is None:
        return C.ok(note="LLM 调用计数不可用（Redis 不可达或尚无调用）")
    total = ok_count + fail_count
    if total >= LLM_CALL_MIN_SAMPLES:
        fail_rate = fail_count / total
        if fail_rate > LLM_CALL_FAIL_RATE_THRESHOLD:
            return C.warn(
                f"LLM 调用失败率 {fail_rate:.0%}（{fail_count}/{total}）",
                ok_calls=ok_count, failed_calls=fail_count, last_success=snap.get("last_success"),
            )
    return C.ok(
        ok_calls=ok_count, failed_calls=fail_count, last_success=snap.get("last_success"),
    )


async def _run_infrastructure() -> dict[str, Any]:
    """Run all infrastructure probes concurrently."""
    postgres, redis, workers = await asyncio.gather(
        C.check_postgres(), C.check_redis(), C.check_workers()
    )
    return {"postgres": postgres, "redis": redis, "workers": workers}


async def _run_external() -> dict[str, Any]:
    """Run external dependency probes concurrently."""
    scoring, minimax, wechat = await asyncio.gather(
        C.check_scoring_llm(), C.check_minimax(), C.check_wechat_api()
    )
    # key 用中性名: 评分 LLM 的提供商随 settings.scoring_provider 切换
    return {"scoring_llm": scoring, "minimax": minimax, "wechat_api": wechat}


async def _run_business_metrics() -> dict[str, Any]:
    """Run the legacy threshold-based business checks.

    These reuse the logic originally in monitor_tasks.py (fetch success rate,
    queue backlog is now handled by checks.check_queues, LLM failure rate,
    source failure rate) but are re-implemented here as async helpers reading
    from the same DB so the orchestrator owns a single coherent flow.
    """
    from datetime import timedelta

    from sqlalchemy import func, select

    from app.models.article import Article, ProcessingStatus
    from app.models.source import Source

    results: dict[str, Any] = {}
    cutoff = datetime.now(UTC) - timedelta(hours=24)

    async with get_db_context() as db:
        # Fetch success rate — **当前健康度**口径（最近 1 小时 + 停滞判据）。
        # 不用 24 小时窗口：一次断网会把告警拖住 21 小时，而当前早就健康了。
        # 详见 app/services/monitoring/metrics.py 的说明。
        results["fetch_success_rate"] = await compute_fetch_success_metric(db)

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
            # 只统计**评分链真正处理过**的文章。
            # processing_status='pending' = 刚抓进来还没轮到评分(或被选文规则
            # 挡掉), 它不是 LLM 失败 —— 把它算进分母, 这个指标量的就变成
            # "队列还没消化完", 于是每来几篇抓取噪声就会报 critical。
            # 实测 2026-11-23: 24h 窗口 29 篇里 4 篇是 pending, 空分率
            # 10.7% 触发 critical 把整体状态压成 down; 而这 4 篇没有一篇带
            # error_message, 真正被评分过的 25 篇全部打分成功。
            # 口径修正后 = "处理过但没出分" 的比例, stage1 被跳过
            # (stage1_completed 且 p1_raw_score 为空) 与 stage2_failed
            # 仍然会被算成失败 —— 那才是 LLM 链路真的坏了。
            Article.processing_status != ProcessingStatus.PENDING,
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

        # LLM 真实调用健康（余额/密钥/网络）。空分率只覆盖"评分管线处理过
        # 的文章"，探针只验证连通性 —— 2026-11-25 余额耗尽时两者同时健康,
        # 而所有真实调用已 402 了一整天。这里读 base.py 每次真实调用写入的
        # Redis 计数: 账户层错误(401/402/403)直接判 down; 当日失败率高且
        # 有足够样本时降级。
        results["llm_call_health"] = await _check_llm_call_health()

        # 7 天窗口精排覆盖率: 刻度统一后 final 只属于精排过的文章,
        # 覆盖率直接决定榜单/门槛能否满员 (方案 C 的健康信号)。
        results["llm_coverage"] = await _check_llm_coverage(db)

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


def _iter_leaf(metrics: dict[str, Any]) -> Iterator[dict[str, Any]]:
    for v in metrics.values():
        if isinstance(v, dict):
            if "alarm" in v:
                yield v
            else:
                yield from _iter_leaf(v)
