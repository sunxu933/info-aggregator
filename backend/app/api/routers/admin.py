"""
API router for admin endpoints (API key protected in production).

Provides administrative endpoints:
- System statistics and monitoring
- Manual task triggering
- System health checks
- Configuration management
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import require_api_key
from app.core.queues import BUSINESS_QUEUES
from app.core.task_broker import broker_delay
from app.db.base import get_db
from app.models.article import Article
from app.models.domain import Domain
from app.models.fetch_task import FetchTask
from app.models.source import Source
from app.tasks.discovery_tasks import discover_sources_task
from app.tasks.fetch_tasks import batch_fetch_task, fetch_source_task
from app.tasks.scoring_tasks import generate_top20_task, score_stage1_task
from app.utils.timeutils import utcnow_naive

logger = logging.getLogger(__name__)

# Aliases matching the names used in this router's endpoint bodies
discover_sources_for_domain = discover_sources_task
score_domain_articles = score_stage1_task
generate_daily_top20 = generate_top20_task
fetch_from_source = fetch_source_task

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[require_api_key])


@router.get("/stats")
async def get_system_stats(
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Get overall system statistics.

    Returns:
        System-wide statistics across all domains
    """
    # Domain statistics
    domain_result = await db.execute(
        select(func.count(Domain.id))
    )
    total_domains = domain_result.scalar() or 0

    active_domains_result = await db.execute(
        select(func.count(Domain.id))
        .where(Domain.status == "active")
    )
    active_domains = active_domains_result.scalar() or 0

    # Source statistics
    source_result = await db.execute(
        select(func.count(Source.id))
    )
    total_sources = source_result.scalar() or 0

    active_sources_result = await db.execute(
        select(func.count(Source.id))
        .where(Source.is_active)
    )
    active_sources = active_sources_result.scalar() or 0

    # Article statistics
    article_result = await db.execute(
        select(func.count(Article.id))
    )
    total_articles = article_result.scalar() or 0

    top20_result = await db.execute(
        select(func.count(Article.id))
        .where(Article.is_top20)
    )
    top20_count = top20_result.scalar() or 0

    duplicate_result = await db.execute(
        select(func.count(Article.id))
        .where(Article.is_duplicate)
    )
    duplicate_count = duplicate_result.scalar() or 0

    # Task statistics
    task_result = await db.execute(
        select(func.count(FetchTask.id))
    )
    total_tasks = task_result.scalar() or 0

    pending_tasks_result = await db.execute(
        select(func.count(FetchTask.id))
        .where(FetchTask.status == "pending")
    )
    pending_tasks = pending_tasks_result.scalar() or 0

    running_tasks_result = await db.execute(
        select(func.count(FetchTask.id))
        .where(FetchTask.status == "running")
    )
    running_tasks = running_tasks_result.scalar() or 0

    # Average quality scores
    avg_quality_result = await db.execute(
        select(func.avg(Article.final_rank_score))
        .where(Article.final_rank_score.is_not(None))
    )
    avg_quality = avg_quality_result.scalar() or 0.0

    return {
        "domains": {
            "total": total_domains,
            "active": active_domains,
            "inactive": total_domains - active_domains,
        },
        "sources": {
            "total": total_sources,
            "active": active_sources,
            "inactive": total_sources - active_sources,
        },
        "articles": {
            "total": total_articles,
            "top20": top20_count,
            "duplicates": duplicate_count,
            "unique": total_articles - duplicate_count,
            "average_quality": round(float(avg_quality), 3),
        },
        "tasks": {
            "total": total_tasks,
            "pending": pending_tasks,
            "running": running_tasks,
        },
    }


@router.get("/stats/domains")
async def get_domains_stats(
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Get statistics grouped by domain.

    Returns:
        Domain-wise statistics
    """
    result = await db.execute(
        select(Domain)
        .order_by(Domain.name)
    )
    domains = result.scalars().all()

    # 全局分组聚合代替循环内逐域查询（原来每域 4 条 SQL，域多时 N+1 放大）。
    # 两条 group-by 查询各自按 domain_id 聚合一次，Python 侧拼装回域清单。
    source_counts = {
        row.domain_id: row.source_count
        for row in (
            await db.execute(
                select(
                    Source.domain_id.label("domain_id"),
                    func.count(Source.id).label("source_count"),
                ).group_by(Source.domain_id)
            )
        ).all()
    }
    article_stats = {
        row.domain_id: row
        for row in (
            await db.execute(
                select(
                    Article.domain_id.label("domain_id"),
                    func.count(Article.id).label("article_count"),
                    # SUM(CASE WHEN is_top20 THEN 1 ELSE 0 END) 等价于按域数 Top20。
                    func.sum(case((Article.is_top20, 1), else_=0)).label("top20_count"),
                    # AVG 天然忽略 NULL，与原 WHERE final_rank_score IS NOT NULL 等价。
                    func.avg(Article.final_rank_score).label("avg_quality"),
                ).group_by(Article.domain_id)
            )
        ).all()
    }

    domain_stats = []
    for domain in domains:
        stats = article_stats.get(domain.id)
        avg_quality = stats.avg_quality if stats is not None else None

        domain_stats.append({
            "domain_id": domain.id,
            "name": domain.name,
            "is_active": domain.is_active(),
            "sources": source_counts.get(domain.id, 0),
            "articles": stats.article_count if stats is not None else 0,
            "top20_articles": int(stats.top20_count or 0) if stats is not None else 0,
            "average_quality": round(float(avg_quality), 3) if avg_quality is not None else 0.0,
            "created_at": domain.created_at.isoformat() if domain.created_at else None,
        })

    return {
        "total": len(domain_stats),
        "domains": domain_stats,
    }


@router.get("/health")
async def get_system_health(
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Get system health status.

    Checks:
    - Database connectivity
    - Active domain count
    - Task queue status
    - Error rates

    Returns:
        System health report
    """
    health_status = "healthy"
    issues = []

    # 所有依赖 DB 的查询放进同一个 try：连接真挂掉时任何一条都会失败，
    # 统一接住并返回降级响应，而不是让端点 500。
    try:
        # Check database connectivity
        await db.execute(select(func.count()).select_from(Domain))

        # Check for active domains
        active_domains_result = await db.execute(
            select(func.count(Domain.id))
            .where(Domain.status == "active")
        )
        active_domains = active_domains_result.scalar() or 0

        # Check for stuck tasks
        stuck_tasks_result = await db.execute(
            select(func.count(FetchTask.id))
            .where(FetchTask.status == "running")
        )
        running_tasks = stuck_tasks_result.scalar() or 0

        # Check for failed tasks
        from datetime import datetime, timedelta

        recent_failed_result = await db.execute(
            select(func.count(FetchTask.id))
            .where(
                FetchTask.status == "failed",
                FetchTask.created_at >= datetime.now(UTC) - timedelta(hours=1)
            )
        )
        recent_failed = recent_failed_result.scalar() or 0
    except Exception:
        # 异常细节（可能带连接串/驱动内部信息）只进日志；响应只给状态标记，
        # 计数保持 int 类型（DB 不可用时无法度量，置 0）。
        logger.exception("Admin health check: database is unreachable")
        return {
            "status": "critical",
            "issues": ["Database connectivity issue"],
            "active_domains": 0,
            "running_tasks": 0,
            "recent_failures": 0,
        }

    if active_domains == 0:
        health_status = "warning"
        issues.append("No active domains configured")

    if running_tasks > 50:
        health_status = "warning"
        issues.append(f"High number of running tasks: {running_tasks}")

    if recent_failed > 10:
        health_status = "warning"
        issues.append(f"High recent task failures: {recent_failed} in last hour")

    # Celery worker / broker 状态 —— "任务派发成功却没人执行" 这类问题只有这里能看出来
    worker_info = await _worker_status()

    if not worker_info["broker_reachable"]:
        health_status = "critical"
        issues.append("Celery broker unreachable")
    elif not worker_info["workers"]:
        health_status = "warning"
        issues.append("No Celery worker alive — dispatched tasks will not run")
    elif sum(worker_info["queued"].values() or [0]) > 0:
        health_status = "warning"
        issues.append(f"Tasks queued but unconsumed: {worker_info['queued']}")

    return {
        "status": health_status,
        "issues": issues,
        "active_domains": active_domains,
        "running_tasks": running_tasks,
        "recent_failures": recent_failed,
        "worker": worker_info,
    }


async def _worker_status(timeout: float = 3.0) -> dict[str, Any]:
    """Celery worker 与 broker 的实时状态。

    - broker_reachable: broker (Redis) TCP 能否连上
    - workers: 存活的 worker 名单 (celery control ping)
    - queued: 各业务队列里堆积的任务数
    - always_eager: 当前是不是"任务在 API 进程里同步执行"的开发模式

    排查"接口返回任务已派发, 但库里始终没有对应记录"这类问题时, 这几个字段
    能直接定位是 broker 不通、worker 没起来, 还是队列名不匹配。
    """
    from app.core.config import settings
    from app.core.task_broker import _broker_reachable

    info: dict[str, Any] = {
        "broker_reachable": _broker_reachable(),
        "workers": [],
        "queued": {},
        "always_eager": settings.celery_always_eager,
    }
    if not info["broker_reachable"]:
        return info

    try:
        from app.tasks.celery_app import celery_app

        # control.ping() 返回 [{node: {'ok': 'pong'}}, ...] 列表
        replies = celery_app.control.ping(timeout=timeout)
        alive: list[str] = []
        for reply in replies or []:
            if isinstance(reply, dict):
                alive.extend(
                    str(node)
                    for node, res in reply.items()
                    if isinstance(res, dict) and res.get("ok") == "pong"
                )
        info["workers"] = sorted(alive)
    except Exception as exc:  # noqa: BLE001 - 诊断字段, 失败也要返回
        info["worker_ping_error"] = str(exc)[:120]

    try:
        from redis.asyncio import from_url

        redis = from_url(settings.celery_broker_url, decode_responses=True, protocol=2)
        # 探测全部业务队列: 漏掉任何一个, 那个队列的积压就永远看不见
        # (2026-11-24: 漏了 default, 6 个定时任务的消息堆了两天没人管,
        #  而 /admin/health 一直报 healthy)。
        for queue in BUSINESS_QUEUES:
            info["queued"][queue] = await redis.llen(queue)
        await redis.aclose()
    except Exception as exc:  # noqa: BLE001
        info["queue_probe_error"] = str(exc)[:120]

    return info


@router.post("/tasks/discover")
async def trigger_discovery_task(
    domain_id: int,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Manually trigger source discovery task for a domain.

    Args:
        domain_id: Domain ID
        db: Database session

    Returns:
        Task trigger confirmation
    """
    # Verify domain exists
    domain_result = await db.execute(
        select(Domain).where(Domain.id == domain_id)
    )
    domain = domain_result.scalar_one_or_none()

    if not domain:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Domain with id {domain_id} not found"
        )

    # Trigger discovery task
    task = broker_delay(discover_sources_for_domain, domain_id)

    return {
        "success": True,
        "message": f"Source discovery triggered for domain {domain.name}",
        "domain_id": domain_id,
        "domain_name": domain.name,
        "task_id": task.id,
        "estimated_time_seconds": 300,
    }


@router.post("/tasks/fetch")
async def trigger_fetch_task(
    domain_id: int,
    source_id: int | None = None,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Manually trigger content fetch task.

    Args:
        domain_id: Domain ID
        source_id: Optional specific source ID
        db: Database session

    Returns:
        Task trigger confirmation
    """
    # Verify domain exists
    domain_result = await db.execute(
        select(Domain).where(Domain.id == domain_id)
    )
    domain = domain_result.scalar_one_or_none()

    if not domain:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Domain with id {domain_id} not found"
        )

    # Trigger fetch task
    if source_id:
        # Single source fetch. The task lives in fetch_tasks.fetch_source_task
        # -- the old `from app.tasks.fetch_tasks import fetch_from_source`
        # raised ImportError at request time and turned this endpoint into a
        # 500. broker_delay also fails fast (503) instead of hanging on an
        # unreachable broker.
        task = broker_delay(fetch_source_task, source_id)
        estimated_time = 60
    else:
        # Domain-wide batch fetch
        task = broker_delay(batch_fetch_task, domain_id)
        estimated_time = 600

    return {
        "success": True,
        "message": f"Content fetch triggered for domain {domain.name}",
        "domain_id": domain_id,
        "source_id": source_id,
        "task_id": task.id,
        "estimated_time_seconds": estimated_time,
    }


@router.post("/tasks/score")
async def trigger_scoring_task(
    domain_id: int,
    date: str | None = None,
    force: bool = False,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Manually trigger quality scoring task.

    Args:
        domain_id: Domain ID
        date: Optional date string (YYYY-MM-DD)
        force: Force re-scoring
        db: Database session

    Returns:
        Task trigger confirmation
    """
    # Verify domain exists
    domain_result = await db.execute(
        select(Domain).where(Domain.id == domain_id)
    )
    domain = domain_result.scalar_one_or_none()

    if not domain:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Domain with id {domain_id} not found"
        )

    from datetime import datetime

    score_date = date or datetime.now(UTC).strftime("%Y-%m-%d")

    # Trigger scoring task
    task = broker_delay(score_domain_articles, domain_id, score_date, force)

    # Estimate completion time
    unscored_result = await db.execute(
        select(func.count(Article.id))
        .where(
            Article.domain_id == domain_id,
            Article.processing_status == "fetched",
            Article.final_rank_score.is_(None)
        )
    )
    unscored_count = unscored_result.scalar() or 0
    estimated_time = max(60, unscored_count * 3)

    return {
        "success": True,
        "message": f"Quality scoring triggered for domain {domain.name}",
        "domain_id": domain_id,
        "date": score_date,
        "force": force,
        "task_id": task.id,
        "articles_to_score": unscored_count,
        "estimated_time_seconds": estimated_time,
    }


@router.post("/tasks/top20")
async def trigger_top20_task(
    domain_id: int,
    date: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Manually trigger Top20 generation task.

    Args:
        domain_id: Domain ID
        date: Optional date string
        db: Database session

    Returns:
        Task trigger confirmation
    """
    # Verify domain exists
    domain_result = await db.execute(
        select(Domain).where(Domain.id == domain_id)
    )
    domain = domain_result.scalar_one_or_none()

    if not domain:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Domain with id {domain_id} not found"
        )

    from datetime import datetime

    score_date = date or datetime.now(UTC).strftime("%Y-%m-%d")

    # Trigger Top20 task
    task = broker_delay(generate_daily_top20, domain_id, score_date)

    return {
        "success": True,
        "message": f"Top20 generation triggered for domain {domain.name}",
        "domain_id": domain_id,
        "date": score_date,
        "task_id": task.id,
        "estimated_time_seconds": 30,
    }


@router.get("/tasks/summary")
async def get_tasks_summary(
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Get summary of recent task activity.

    Returns:
        Task summary statistics
    """
    from datetime import datetime, timedelta

    # Recent tasks (last 24 hours)
    cutoff = datetime.now(UTC) - timedelta(hours=24)

    total_recent_result = await db.execute(
        select(func.count(FetchTask.id))
        .where(FetchTask.created_at >= cutoff)
    )
    total_recent = total_recent_result.scalar() or 0

    # By status
    completed_result = await db.execute(
        select(func.count(FetchTask.id))
        .where(
            FetchTask.created_at >= cutoff,
            FetchTask.status == "completed"
        )
    )
    completed = completed_result.scalar() or 0

    failed_result = await db.execute(
        select(func.count(FetchTask.id))
        .where(
            FetchTask.created_at >= cutoff,
            FetchTask.status == "failed"
        )
    )
    failed = failed_result.scalar() or 0

    running_result = await db.execute(
        select(func.count(FetchTask.id))
        .where(
            FetchTask.created_at >= cutoff,
            FetchTask.status == "running"
        )
    )
    running = running_result.scalar() or 0

    # Success rate
    finished_total = completed + failed
    success_rate = (completed / finished_total * 100) if finished_total > 0 else 0.0

    # Average duration
    avg_duration_result = await db.execute(
        select(func.avg(
            FetchTask.completed_at - FetchTask.started_at
        ))
        .where(
            FetchTask.created_at >= cutoff,
            FetchTask.status == "completed",
            FetchTask.started_at.is_not(None),
            FetchTask.completed_at.is_not(None)
        )
    )
    avg_duration_seconds = avg_duration_result.scalar()
    avg_duration = float(avg_duration_seconds.total_seconds()) if avg_duration_seconds else 0.0

    return {
        "period": "last_24_hours",
        "total_tasks": total_recent,
        "by_status": {
            "completed": completed,
            "failed": failed,
            "running": running,
            "pending": total_recent - completed - failed - running,
        },
        "success_rate": round(success_rate, 1),
        "average_duration_seconds": round(avg_duration, 1),
    }


@router.get("/llm-health")
async def get_llm_health() -> dict[str, Any]:
    """
    真实 LLM 调用健康 (Redis 计数, 48h 滚动; 见 llm_scoring.health)。

    与 /health 的探针互相补位: 探针只验证连通性, 这里是**每一次真实调用**
    的成败统计 —— 2026-11-25 余额耗尽事故里两者同时"健康", 而真实调用已
    402 了一整天。account_error 非空即说明主/备用最近撞过账户级故障。

    Returns:
        当日/前一日成败计数、最近账户级错误、最近成功时间。
    """
    import logging

    from app.db.redis import get_redis

    logger = logging.getLogger(__name__)
    try:
        redis = await get_redis()
    except Exception as exc:  # noqa: BLE001 - 监控端点不能因 Redis 故障 500
        return {"available": False, "error": f"{type(exc).__name__}: {exc}"[:120]}

    today = datetime.now(UTC).strftime("%Y-%m-%d")
    yesterday = (datetime.now(UTC) - timedelta(days=1)).strftime("%Y-%m-%d")

    async def _count(key: str) -> int:
        value = await redis.get(key)
        return int(value or 0)

    try:
        ok_today = await _count(f"llm:calls_ok:{today}")
        fail_today = await _count(f"llm:calls_fail:{today}")
        ok_yesterday = await _count(f"llm:calls_ok:{yesterday}")
        fail_yesterday = await _count(f"llm:calls_fail:{yesterday}")
        account_error = await redis.get("llm:account_error")
        last_success = await redis.get("llm:last_success")
    except Exception as exc:  # noqa: BLE001
        logger.warning("llm-health: read redis failed: %s", exc)
        return {"available": False, "error": f"{type(exc).__name__}: {exc}"[:120]}

    return {
        "available": True,
        "today": {"ok": ok_today, "fail": fail_today},
        "yesterday": {"ok": ok_yesterday, "fail": fail_yesterday},
        "account_error": account_error,
        "last_success": last_success,
    }


@router.get("/config")
async def get_system_config(
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Get system configuration overview.

    Returns:
        System configuration summary
    """
    from app.core.config import settings

    return {
        "environment": settings.app_env,
        "debug": settings.debug,
        "embedding": {
            "provider": settings.embedding_provider,
            "model": settings.openai_embedding_model,
        },
        "scoring": {
            "provider": settings.scoring_provider,
            "daily_limit": settings.scoring_daily_limit,
        },
        "database": {
            "echo": settings.database_echo,
        },
        "redis": {
            "url": settings.redis_url.split("@")[1] if "@" in settings.redis_url else "configured",
        },
    }


@router.post("/maintenance/reset-stuck-tasks")
async def reset_stuck_tasks(
    hours: int = Query(2, ge=0, le=24, description="Hours threshold for stuck tasks"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Reset tasks that have been stuck for too long.

    两种僵尸状态都要清:

    - ``running``: 跑起来之后没写回终态 (worker 崩了/被 kill)
    - ``pending``: 任务行建好了但从没开始跑 (派发丢失/队列重投递失败)

    **pending 更隐蔽也更致命**: batch_fetch 会用"有 pending/running 任务的信源"
    判定为 busy 而跳过, 所以一条僵尸 pending 会让对应信源**永久**不再被抓取
    (实测 2026-11-19: 157 条 pending 卡住了一批信源)。所以这里一并清理。

    Args:
        hours: Hours threshold (0 = 立即清理所有非终态任务)
        db: Database session

    Returns:
        Reset operation result
    """
    from datetime import timedelta

    # 两列的时间语义不同 (列约定见 app/utils/timeutils.py):
    #   started_at  = timestamp without time zone (naive UTC) -> 比 naive cutoff
    #   created_at  = timestamptz                        -> 比 aware cutoff
    # 用错一边会直接抛 "can't subtract offset-naive and offset-aware datetimes",
    # 或者被 PostgreSQL 按会话时区解释, 截止点偏 8 小时导致"刚建的 pending"选不出来。
    cutoff_naive = utcnow_naive() - timedelta(hours=hours)
    cutoff_aware = datetime.now(UTC) - timedelta(hours=hours)

    running = (
        await db.execute(
            select(FetchTask).where(
                FetchTask.status == "running",
                FetchTask.started_at < cutoff_naive,
            )
        )
    ).scalars().all()

    pending = (
        await db.execute(
            select(FetchTask).where(
                FetchTask.status == "pending",
                FetchTask.created_at < cutoff_aware,
            )
        )
    ).scalars().all()

    reset_count = 0
    for task in running:
        task.status = "failed"
        task.error_message = f"Marked as stuck (running > {hours} hours)"
        reset_count += 1
    for task in pending:
        task.status = "failed"
        task.error_message = f"Marked as stuck (pending > {hours} hours, never started)"
        reset_count += 1

    await db.commit()

    return {
        "success": True,
        "hours_threshold": hours,
        "cutoff_time": cutoff_aware.isoformat(),
        "tasks_reset": reset_count,
        "running_reset": len(running),
        "pending_reset": len(pending),
    }


@router.post("/maintenance/reaggregate-scale")
async def reaggregate_score_scale(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """一次性把存量分数迁移到统一刻度 (2026-11-25)。

    背景: 旧口径下 final 有两套算法 —— 精排过的 0.3*p1+0.7*p2,
    没精排的直接 final=p1, 两套刻度混在一张榜上 (中位数差 0.16,
    而"没被精排"组的阶段一均分反而更高)。新口径: **只有精排过的
    文章才有 final**, 且阶段二不再保留时效/重要性权重 (那部分信号
    由 p1 携带, 保留即双计)。

    三步, 全部幂等 (聚合 tick 会持续执行同样的清理):

    1. ``p2_raw_score`` 按"三维均分"重算 —— 旧公式含保留时效 0.20 +
       保留重要性 0.05, 与新刻度不可比;
    2. 只有阶段一分数的文章清掉旧 ``final = p1`` (新刻度: 无精排即无
       final), 同时撤掉它们的 Top20 旗标;
    3. 有精排的 ``final = 0.3*p1 + 0.7*p2`` 重算。**不含人工反馈校准**
       —— 校准由下一轮聚合 tick 按库里的 human 分自动叠加 (30 分钟内)。
    """
    from sqlalchemy import func, update

    # 1) p2_raw 重算 (三维均分)
    res_p2 = await db.execute(
        update(Article)
        .where(
            Article.p2_raw_score.is_not(None),
            Article.is_deleted == False,  # noqa: E712
            Article.is_duplicate == False,  # noqa: E712
        )
        .values(
            p2_raw_score=(
                func.coalesce(Article.p2_depth_score, 0.5)
                + func.coalesce(Article.p2_uniqueness_score, 0.5)
                + func.coalesce(Article.p2_relevance_score, 0.5)
            )
            / 3.0
        )
    )

    # 2) 阶段一-only 的旧 final 清 NULL, 撤 Top20 旗标
    res_stale = await db.execute(
        update(Article)
        .where(
            Article.p2_raw_score.is_(None),
            Article.final_rank_score.is_not(None),
            Article.is_deleted == False,  # noqa: E712
            Article.is_duplicate == False,  # noqa: E712
        )
        .values(
            final_rank_score=None,
            final_rank_percentile=None,
            final_rank_confidence=None,
            is_top20=False,
            daily_rank=None,
        )
    )

    # 3) final 重算 (不含反馈校准, 校准由聚合 tick 补)
    res_final = await db.execute(
        update(Article)
        .where(
            Article.p2_raw_score.is_not(None),
            Article.is_deleted == False,  # noqa: E712
            Article.is_duplicate == False,  # noqa: E712
        )
        .values(
            final_rank_score=0.3 * func.coalesce(Article.p1_raw_score, 0.5)
            + 0.7 * Article.p2_raw_score
        )
    )

    await db.commit()

    def _count(result: Any) -> int:
        return getattr(result, "rowcount", 0) or 0

    return {
        "success": True,
        "p2_rescored": _count(res_p2),
        "stale_stage1_only_cleared": _count(res_stale),
        "final_rescored": _count(res_final),
        "note": "人工反馈校准将由下一轮聚合 tick 自动叠加 (≤30 分钟)",
    }


@router.post("/maintenance/backfill-quality-gate")
async def backfill_quality_gate(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """存量文章按 AI 收录质量门槛回标 (2026-11-30)。

    与 gate 运行时判定同一标准: stage-2 depth 低于
    ``settings.quality_gate_depth_min`` 的已评分文章打
    ``articles.is_low_quality`` (读者侧全部隐藏)。幂等 —— 只处理未标记的,
    重复调用返回 0。判定在库内执行 (阈值与在线 gate 同源), 不重新调 LLM。

    存在理由: 门槛上线的存量回标一次性操作, 与 reaggregate-scale 同模式;
    之外不依赖任何外部直连数据库通道。
    """
    from sqlalchemy import func, update

    from app.core.config import settings

    if not settings.quality_gate_enabled:
        return {"success": False, "message": "quality_gate_enabled=false, 门槛未启用"}

    res = await db.execute(
        update(Article)
        .where(
            Article.p2_depth_score.is_not(None),
            Article.p2_depth_score < settings.quality_gate_depth_min,
            Article.is_low_quality == False,  # noqa: E712
        )
        .values(is_low_quality=True)
    )
    await db.commit()

    flagged = getattr(res, "rowcount", 0) or 0
    total = (
        await db.execute(
            select(func.count()).select_from(Article).where(Article.is_low_quality == True)  # noqa: E712
        )
    ).scalar_one()

    return {
        "success": True,
        "depth_threshold": settings.quality_gate_depth_min,
        "newly_flagged": flagged,
        "total_flagged": int(total),
        "note": "同标准幂等; 新文章由 stage-2 的在线 gate 实时标记",
    }
