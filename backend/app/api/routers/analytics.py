"""
Analytics API router.

Provides endpoints for retrieving domain analytics,
system overview, and statistical summaries.
"""

from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user
from app.db.base import get_db
from app.models.article import Article
from app.models.domain import Domain
from app.models.fetch_task import FetchTask
from app.models.scoring_feedback import ScoringFeedback
from app.models.source import Source
from app.models.user import User
from app.schemas.analytics import (
    AnalyticsResponse,
    ArticleAnalytics,
    DomainSummary,
    FeedbackAnalytics,
    OverviewResponse,
    OverviewStats,
    SourceAnalytics,
    TaskAnalytics,
)
from app.utils.timeutils import utcnow_naive

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/domains/{domain_id}", response_model=AnalyticsResponse)
async def get_domain_analytics(
    domain_id: int,
    start_date: date | None = Query(None, description="Analysis period start date"),
    end_date: date | None = Query(None, description="Analysis period end date"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AnalyticsResponse:
    """
    Get comprehensive analytics for a domain.

    Args:
        domain_id: Domain ID
        start_date: Optional start date (defaults to 30 days ago)
        end_date: Optional end date (defaults to today)
        session: Database session

    Returns:
        Domain analytics
    """
    # Verify domain exists and belongs to the current user
    domain_result = await session.execute(
        select(Domain).where(
            Domain.id == domain_id,
            Domain.user_id == current_user.id,
        )
    )
    domain = domain_result.scalar_one_or_none()
    if domain is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Domain with id {domain_id} not found",
        )

    # Set default date range (last 30 days)
    if end_date is None:
        end_date = date.today()
    if start_date is None:
        start_date = end_date - timedelta(days=30)

    start_datetime = datetime.combine(start_date, datetime.min.time())
    end_datetime = datetime.combine(end_date, datetime.max.time())

    # Get source analytics
    total_sources_result = await session.execute(
        select(func.count())
        .select_from(Source)
        .where(Source.domain_id == domain_id)
    )
    total_sources = total_sources_result.scalar() or 0

    active_sources_result = await session.execute(
        select(func.count())
        .select_from(Source)
        .where(
            and_(
                Source.domain_id == domain_id,
                Source.is_active,
                Source.status == "active",
            )
        )
    )
    active_sources = active_sources_result.scalar() or 0

    new_sources_result = await session.execute(
        select(func.count())
        .select_from(Source)
        .where(
            and_(
                Source.domain_id == domain_id,
                Source.created_at >= start_datetime,
                Source.created_at <= end_datetime,
            )
        )
    )
    new_sources_this_period = new_sources_result.scalar() or 0

    avg_quality_result = await session.execute(
        select(func.avg(Source.quality_score)).where(
            and_(
                Source.domain_id == domain_id,
                Source.quality_score.is_not(None),
            )
        )
    )
    avg_quality_score = avg_quality_result.scalar()

    # Get sources by type
    sources_by_type_result = await session.execute(
        select(Source.source_type, func.count())
        .where(Source.domain_id == domain_id)
        .group_by(Source.source_type)
    )
    sources_by_type = {row[0]: row[1] for row in sources_by_type_result}

    # Get article analytics
    total_articles_result = await session.execute(
        select(func.count())
        .select_from(Article)
        .where(Article.domain_id == domain_id)
    )
    total_articles = total_articles_result.scalar() or 0

    articles_period_result = await session.execute(
        select(func.count())
        .select_from(Article)
        .where(
            and_(
                Article.domain_id == domain_id,
                Article.fetched_at >= start_datetime,
                Article.fetched_at <= end_datetime,
            )
        )
    )
    articles_this_period = articles_period_result.scalar() or 0

    avg_relevance_result = await session.execute(
        select(func.avg(Article.p1_relevance_score)).where(
            and_(
                Article.domain_id == domain_id,
                Article.p1_relevance_score.is_not(None),
            )
        )
    )
    avg_relevance_score = avg_relevance_result.scalar()

    top20_result = await session.execute(
        select(func.count())
        .select_from(Article)
        .where(
            and_(
                Article.domain_id == domain_id,
                Article.final_rank_percentile >= 95,
            )
        )
    )
    top20_articles = top20_result.scalar() or 0

    # Get articles by language
    articles_by_language_result = await session.execute(
        select(Article.language, func.count())
        .where(
            and_(
                Article.domain_id == domain_id,
                Article.language.is_not(None),
            )
        )
        .group_by(Article.language)
    )
    articles_by_language = {row[0]: row[1] for row in articles_by_language_result}

    # Get task analytics (FetchTask has no domain_id; join via Source)
    total_tasks_result = await session.execute(
        select(func.count())
        .select_from(FetchTask)
        .join(Source, FetchTask.source_id == Source.id)
        .where(Source.domain_id == domain_id)
    )
    total_tasks = total_tasks_result.scalar() or 0

    completed_tasks_result = await session.execute(
        select(func.count())
        .select_from(FetchTask)
        .join(Source, FetchTask.source_id == Source.id)
        .where(
            and_(
                Source.domain_id == domain_id,
                FetchTask.status == "completed",
            )
        )
    )
    completed_tasks = completed_tasks_result.scalar() or 0

    failed_tasks_result = await session.execute(
        select(func.count())
        .select_from(FetchTask)
        .join(Source, FetchTask.source_id == Source.id)
        .where(
            and_(
                Source.domain_id == domain_id,
                FetchTask.status == "failed",
            )
        )
    )
    failed_tasks = failed_tasks_result.scalar() or 0

    # Average completion time: compute per-task duration in Python.
    # Note: Project requires PostgreSQL (for pgvector), so func.extract is
    # available, but Python calculation is clearer and less error-prone.
    durations_result = await session.execute(
        select(FetchTask.started_at, FetchTask.completed_at)
        .join(Source, FetchTask.source_id == Source.id)
        .where(
            and_(
                Source.domain_id == domain_id,
                FetchTask.status == "completed",
                FetchTask.started_at.is_not(None),
                FetchTask.completed_at.is_not(None),
            )
        )
    )
    durations = durations_result.all()
    if durations:
        total_seconds = sum(
            (row.completed_at - row.started_at).total_seconds()
            for row in durations
            if row.started_at and row.completed_at
        )
        avg_completion_time = total_seconds / len(durations) if durations else None
    else:
        avg_completion_time = None

    # Get tasks by type
    tasks_by_type_result = await session.execute(
        select(FetchTask.task_type, func.count())
        .join(Source, FetchTask.source_id == Source.id)
        .where(Source.domain_id == domain_id)
        .group_by(FetchTask.task_type)
    )
    tasks_by_type = {row[0]: row[1] for row in tasks_by_type_result}

    # Get feedback analytics
    total_feedback_result = await session.execute(
        select(func.count())
        .select_from(ScoringFeedback)
        .select_from(Article)
        .where(Article.domain_id == domain_id)
        .where(ScoringFeedback.article_id == Article.id)
    )
    total_feedback = total_feedback_result.scalar() or 0

    if total_feedback > 0:
        avg_feedback_relevance_result = await session.execute(
            select(func.avg(ScoringFeedback.corrected_relevance_score))
            .select_from(Article)
            .where(Article.domain_id == domain_id)
            .where(ScoringFeedback.article_id == Article.id)
        )
        avg_feedback_relevance = avg_feedback_relevance_result.scalar() or 0.0

        avg_feedback_quality_result = await session.execute(
            select(func.avg(ScoringFeedback.corrected_final_score))
            .select_from(Article)
            .where(Article.domain_id == domain_id)
            .where(ScoringFeedback.article_id == Article.id)
        )
        avg_feedback_quality = avg_feedback_quality_result.scalar() or 0.0
    else:
        avg_feedback_relevance = 0.0
        avg_feedback_quality = 0.0

    # Determine feedback trend
    week_ago = datetime.now(UTC) - timedelta(days=7)
    recent_feedback_result = await session.execute(
        select(func.count())
        .select_from(ScoringFeedback)
        .select_from(Article)
        .where(Article.domain_id == domain_id)
        .where(ScoringFeedback.article_id == Article.id)
        .where(ScoringFeedback.created_at >= week_ago)
    )
    recent_count = recent_feedback_result.scalar() or 0
    feedback_trend = "up" if recent_count >= total_feedback / 4 else "down"

    return AnalyticsResponse(
        domain_id=domain_id,
        domain_name=domain.name,
        period_start=start_date,
        period_end=end_date,
        sources=SourceAnalytics(
            total_sources=total_sources,
            active_sources=active_sources,
            new_sources_this_period=new_sources_this_period,
            avg_quality_score=round(avg_quality_score, 2) if avg_quality_score else None,
            sources_by_type=sources_by_type,
        ),
        articles=ArticleAnalytics(
            total_articles=total_articles,
            articles_this_period=articles_this_period,
            avg_relevance_score=round(avg_relevance_score, 2) if avg_relevance_score else None,
            top20_articles=top20_articles,
            articles_by_language=articles_by_language,
        ),
        tasks=TaskAnalytics(
            total_tasks=total_tasks,
            completed_tasks=completed_tasks,
            failed_tasks=failed_tasks,
            avg_completion_time_seconds=round(avg_completion_time, 2) if avg_completion_time else None,
            tasks_by_type=tasks_by_type,
        ),
        feedback=FeedbackAnalytics(
            total_feedback=total_feedback,
            avg_relevance_score=round(avg_feedback_relevance, 2),
            avg_quality_score=round(avg_feedback_quality, 2),
            feedback_trend=feedback_trend,
        ),
    )


@router.get("/overview", response_model=OverviewResponse)
async def get_overview(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> OverviewResponse:
    """
    Get system overview with statistics scoped to the current user.

    Args:
        session: Database session

    Returns:
        System overview
    """
    # Subquery: source IDs owned by the current user (for article/task scoping)
    user_source_ids = select(Source.id).where(Source.user_id == current_user.id)

    # Get total counts (user-scoped)
    total_domains_result = await session.execute(
        select(func.count())
        .select_from(Domain)
        .where(Domain.user_id == current_user.id)
    )
    total_domains = total_domains_result.scalar() or 0

    total_sources_result = await session.execute(
        select(func.count())
        .select_from(Source)
        .where(Source.user_id == current_user.id)
    )
    total_sources = total_sources_result.scalar() or 0

    total_articles_result = await session.execute(
        select(func.count())
        .select_from(Article)
        .where(Article.source_id.in_(user_source_ids))
    )
    total_articles = total_articles_result.scalar() or 0

    # Get active tasks (pending or running), user-scoped
    active_tasks_result = await session.execute(
        select(func.count())
        .select_from(FetchTask)
        .where(
            FetchTask.status.in_(["pending", "running"]),
            FetchTask.source_id.in_(user_source_ids),
        )
    )
    active_tasks = active_tasks_result.scalar() or 0

    # Get articles in last 24 hours, user-scoped
    yesterday = utcnow_naive() - timedelta(days=1)
    recent_articles_result = await session.execute(
        select(func.count())
        .select_from(Article)
        .where(
            Article.fetched_at >= yesterday,
            Article.source_id.in_(user_source_ids),
        )
    )
    articles_last_24h = recent_articles_result.scalar() or 0

    stats = OverviewStats(
        total_domains=total_domains,
        total_sources=total_sources,
        total_articles=total_articles,
        active_tasks=active_tasks,
        articles_last_24h=articles_last_24h,
    )

    # Get domain summaries (user-scoped).
    # 用预聚合子查询而不是双 outerjoin + count: Source 与 Article 两两拼接
    # 会产生笛卡尔积 (实测一个 1463 源 × 1058 篇的域返回 1,547,854),
    # 计数与排序完全失真。两个子查询各自 group by domain_id, 再 outerjoin 回
    # Domain, 互不放大。
    source_counts_sq = (
        select(
            Source.domain_id.label("domain_id"),
            func.count(Source.id).label("source_count"),
        )
        .where(Source.user_id == current_user.id)
        .group_by(Source.domain_id)
        .subquery()
    )
    article_counts_sq = (
        select(
            Article.domain_id.label("domain_id"),
            func.count(Article.id).label("article_count"),
            func.max(Article.fetched_at).label("last_activity"),
        )
        .where(Article.source_id.in_(user_source_ids))
        .group_by(Article.domain_id)
        .subquery()
    )
    domain_summaries_result = await session.execute(
        select(
            Domain.id,
            Domain.name,
            func.coalesce(source_counts_sq.c.source_count, 0).label("source_count"),
            func.coalesce(article_counts_sq.c.article_count, 0).label("article_count"),
            article_counts_sq.c.last_activity,
        )
        .outerjoin(source_counts_sq, source_counts_sq.c.domain_id == Domain.id)
        .outerjoin(article_counts_sq, article_counts_sq.c.domain_id == Domain.id)
        .where(Domain.user_id == current_user.id)
        .order_by(desc("article_count"))
        .limit(10)
    )

    domains = []
    for row in domain_summaries_result:
        domains.append(
            DomainSummary(
                domain_id=row.id,
                domain_name=row.name,
                source_count=row.source_count or 0,
                article_count=row.article_count or 0,
                last_activity=row.last_activity,
            )
        )

    return OverviewResponse(stats=stats, domains=domains)
