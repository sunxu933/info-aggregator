"""
API router for advanced source management endpoints.

Provides advanced source management operations:
- Batch operations on multiple sources
- Source health monitoring
- Quality evaluation triggering
- Source configuration updates
- Inactive source management
"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import require_api_key
from app.core.task_broker import broker_delay
from app.db.base import get_db
from app.models.article import Article
from app.models.source import Source
from app.utils.timeutils import utcnow_naive

router = APIRouter(prefix="/sources/manage", tags=["source-management"], dependencies=[require_api_key])


class BatchOperation(BaseModel):
    """Request model for batch operations."""

    source_ids: list[int] = Field(..., description="List of source IDs to operate on")
    action: str = Field(..., description="Action to perform: activate|deactivate|delete|evaluate")


class SourceConfigUpdate(BaseModel):
    """Request model for source configuration updates."""

    rss_url: str | None = Field(None, description="RSS feed URL")
    source_type: str | None = Field(None, description="Source type (rss, blog, news, social, academic)")
    is_active: bool | None = Field(None, description="Active status")
    status: str | None = Field(None, description="Source status (active, inactive, pending, suspended)")


@router.post("/batch")
async def batch_operation(
    operation: BatchOperation,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Perform batch operations on multiple sources.

    Args:
        operation: Batch operation request
        db: Database session

    Returns:
        Operation results summary
    """
    valid_actions = {"activate", "deactivate", "delete", "evaluate"}
    if operation.action not in valid_actions:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid action. Must be one of: {valid_actions}"
        )

    # Get sources
    result = await db.execute(
        select(Source).where(Source.id.in_(operation.source_ids))
    )
    sources = result.scalars().all()

    if not sources:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No valid sources found"
        )

    successful = 0
    failed = 0
    errors = []

    for source in sources:
        try:
            if operation.action == "activate":
                source.is_active = True
                source.status = "active"
                successful += 1

            elif operation.action == "deactivate":
                source.is_active = False
                source.status = "inactive"
                successful += 1

            elif operation.action == "delete":
                # Check for associated articles
                article_count_result = await db.execute(
                    select(func.count(Article.id))
                    .where(Article.source_id == source.id)
                )
                article_count = article_count_result.scalar() or 0

                if article_count > 0:
                    errors.append({
                        "source_id": source.id,
                        "reason": f"Cannot delete: {article_count} associated articles"
                    })
                    failed += 1
                else:
                    await db.delete(source)
                    successful += 1

            elif operation.action == "evaluate":
                # Trigger quality evaluation - skip if no articles
                article_count_result = await db.execute(
                    select(func.count(Article.id))
                    .where(Article.source_id == source.id)
                )
                article_count = article_count_result.scalar() or 0

                if article_count == 0:
                    errors.append({
                        "source_id": source.id,
                        "reason": "No articles to evaluate"
                    })
                    failed += 1
                else:
                    # Import and trigger scoring task
                    from app.tasks.scoring_tasks import score_stage1_task
                    try:
                        # Trigger stage 1 scoring for this source's articles
                        broker_delay(score_stage1_task, source.domain_id)
                        successful += 1
                    except Exception as eval_error:
                        errors.append({
                            "source_id": source.id,
                            "reason": f"Evaluation task failed: {str(eval_error)}"
                        })
                        failed += 1

        except Exception as e:
            failed += 1
            errors.append({
                "source_id": source.id,
                "reason": str(e)
            })

    await db.commit()

    return {
        "success": True,
        "action": operation.action,
        "total_requested": len(operation.source_ids),
        "successful": successful,
        "failed": failed,
        "errors": errors,
    }


@router.get("/health-check")
async def health_check(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Get health status of all sources.

    Checks:
    - Last successful fetch time
    - Consecutive fetch failures
    - Article collection rate
    - Active status

    Args:
        skip: Pagination offset
        limit: Maximum results
        db: Database session

    Returns:
        Health status report
    """
    from datetime import timedelta

    # Get all active sources
    query = select(Source).order_by(Source.last_fetch_at.asc())
    result = await db.execute(query.offset(skip).limit(limit))
    sources = result.scalars().all()

    health_reports = []
    now = utcnow_naive()

    # 一条 group by 聚合取回全部源的近 30 天文章数，代替循环内每源一条 count。
    recent_cutoff = now - timedelta(days=30)
    recent_counts = {
        row.source_id: row.cnt
        for row in (
            await db.execute(
                select(
                    Article.source_id.label("source_id"),
                    func.count(Article.id).label("cnt"),
                )
                .where(Article.published_at >= recent_cutoff)
                .group_by(Article.source_id)
            )
        ).all()
    }

    for source in sources:
        # Determine health status
        health_status = "healthy"
        issues = []

        if not source.is_active:
            health_status = "inactive"
        elif source.consecutive_failures >= 5:
            health_status = "critical"
            issues.append(f"{source.consecutive_failures} consecutive failures")
        elif source.consecutive_failures >= 2:
            health_status = "warning"
            issues.append(f"{source.consecutive_failures} consecutive failures")
        elif source.last_fetch_at:
            days_since_fetch = (now - source.last_fetch_at).total_seconds() / 86400
            if days_since_fetch > 7:
                health_status = "stale"
                issues.append(f"No fetch in {int(days_since_fetch)} days")
        elif not source.last_fetch_at:
            health_status = "never_fetched"
            issues.append("Never been fetched")

        # 近 30 天文章数：取自上方的一次性聚合结果
        recent_articles = recent_counts.get(source.id, 0)

        health_reports.append({
            "source_id": source.id,
            "name": source.name,
            "url": source.url,
            "health_status": health_status,
            "is_active": source.is_active,
            "last_fetch_at": source.last_fetch_at.isoformat() if source.last_fetch_at else None,
            "consecutive_failures": source.consecutive_failures or 0,
            "recent_articles_30d": recent_articles,
            "issues": issues,
        })

    # Summary statistics
    total = len(health_reports)
    healthy = sum(1 for r in health_reports if r["health_status"] == "healthy")
    warning = sum(1 for r in health_reports if r["health_status"] == "warning")
    critical = sum(1 for r in health_reports if r["health_status"] == "critical")
    stale = sum(1 for r in health_reports if r["health_status"] == "stale")

    return {
        "total_sources": total,
        "healthy": healthy,
        "warning": warning,
        "critical": critical,
        "stale": stale,
        "inactive": sum(1 for r in health_reports if r["health_status"] == "inactive"),
        "sources": health_reports,
    }


@router.post("/{source_id}/config")
async def update_source_config(
    source_id: int,
    config: SourceConfigUpdate,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Update source configuration.

    Args:
        source_id: Source ID
        config: Configuration update
        db: Database session

    Returns:
        Updated source information

    Raises:
        HTTPException: If source not found
    """
    result = await db.execute(
        select(Source).where(Source.id == source_id)
    )
    source = result.scalar_one_or_none()

    if not source:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Source with id {source_id} not found"
        )

    # Apply updates
    if config.rss_url is not None:
        source.rss_url = config.rss_url
    if config.source_type is not None:
        source.source_type = config.source_type
    if config.is_active is not None:
        source.is_active = config.is_active
    if config.status is not None:
        source.status = config.status

    await db.commit()

    return {
        "success": True,
        "source_id": source_id,
        "updates": {
            "rss_url": config.rss_url,
            "source_type": config.source_type,
            "is_active": config.is_active,
            "status": config.status,
        },
    }


@router.get("/inactive")
async def list_inactive_sources(
    days_threshold: int = Query(30, ge=1, description="Days of inactivity threshold"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    List sources that have been inactive for specified days.

    Args:
        days_threshold: Days threshold for inactivity
        db: Database session

    Returns:
        List of inactive sources
    """
    from datetime import timedelta

    threshold_date = utcnow_naive() - timedelta(days=days_threshold)

    result = await db.execute(
        select(Source)
        .where(
            Source.is_active,
            or_(
                Source.last_fetch_at < threshold_date,
                Source.last_fetch_at.is_(None)
            )
        )
        .order_by(Source.last_fetch_at.asc().nullsfirst())
    )
    sources = result.scalars().all()

    return {
        "days_threshold": days_threshold,
        "threshold_date": threshold_date.isoformat(),
        "inactive_count": len(sources),
        "sources": [
            {
                "id": s.id,
                "name": s.name,
                "url": s.url,
                "last_fetch_at": s.last_fetch_at.isoformat() if s.last_fetch_at else None,
                "days_inactive": (
                    (utcnow_naive() - s.last_fetch_at).days
                    if s.last_fetch_at
                    else None
                ),
                "consecutive_failures": s.consecutive_failures or 0,
            }
            for s in sources
        ],
    }


@router.post("/cleanup")
async def cleanup_inactive_sources(
    days_threshold: int = Query(90, ge=1, description="Days of inactivity for cleanup"),
    dry_run: bool = Query(True, description="If true, only report what would be cleaned"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Cleanup sources that have been inactive for a long time.

    Args:
        days_threshold: Days threshold for cleanup
        dry_run: If true, only report without actual deletion
        db: Database session

    Returns:
        Cleanup report
    """
    from datetime import timedelta

    threshold_date = utcnow_naive() - timedelta(days=days_threshold)

    result = await db.execute(
        select(Source)
        .where(
            Source.is_active,
            Source.last_fetch_at < threshold_date
        )
    )
    sources = result.scalars().all()

    # 一条 group by 聚合取回各源在阈值窗口内的文章数，代替循环内逐源 count。
    recent_counts = {
        row.source_id: row.cnt
        for row in (
            await db.execute(
                select(
                    Article.source_id.label("source_id"),
                    func.count(Article.id).label("cnt"),
                )
                .where(Article.published_at >= threshold_date)
                .group_by(Article.source_id)
            )
        ).all()
    }

    sources_to_cleanup = []
    cleanup_candidates: list[Source] = []
    for source in sources:
        # Check if source has any articles in recent period
        recent_count = recent_counts.get(source.id, 0)

        # Only cleanup if no recent articles and many consecutive failures
        if recent_count == 0 and (source.consecutive_failures or 0) >= 10:
            cleanup_candidates.append(source)
            sources_to_cleanup.append({
                "id": source.id,
                "name": source.name,
                "url": source.url,
                "last_fetch_at": source.last_fetch_at.isoformat() if source.last_fetch_at else None,
                "consecutive_failures": source.consecutive_failures or 0,
            })

    if not dry_run:
        # 直接用第一次 select 取回的 ORM 对象停用（同一 session 内受管）。
        # 原实现先执行一条结果被丢弃的 IN 查询、再逐 id 重查同一批源，纯浪费。
        for source in cleanup_candidates:
            source.is_active = False
            source.status = "inactive_cleanup"

        await db.commit()

    return {
        "days_threshold": days_threshold,
        "dry_run": dry_run,
        "sources_found": len(sources_to_cleanup),
        "sources": sources_to_cleanup,
        "action": "deactivated" if not dry_run else "would_deactivate",
    }


@router.get("/stats/by-type")
async def get_stats_by_type(
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Get source statistics grouped by type.

    Args:
        db: Database session

    Returns:
        Statistics by source type
    """
    result = await db.execute(
        select(
            Source.source_type,
            func.count(Source.id).label("count"),
            func.sum(Source.quality_score).label("avg_quality"),
        )
        .group_by(Source.source_type)
    )
    stats = result.all()

    return {
        "by_type": [
            {
                "source_type": row.source_type,
                "count": row.count,
                "avg_quality": round(float(row.avg_quality or 0), 3) if row.avg_quality else 0.0,
            }
            for row in stats
        ],
    }
