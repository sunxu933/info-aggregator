"""
API router for quality scoring endpoints.

Provides endpoints for:
- Triggering quality scoring for articles/sources
- Listing and querying quality scores
- Getting scoring statistics
- Triggering batch scoring operations
"""

from datetime import UTC
from typing import Any, cast

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.auth import get_current_user
from app.core.authz import (
    not_deleted_articles,
    require_article_access,
    require_domain_owner,
)
from app.core.rate_limit import limiter
from app.core.task_broker import broker_delay
from app.db.base import get_db
from app.models.article import Article
from app.models.domain import Domain
from app.models.scoring_feedback import ScoringFeedback
from app.models.user import User
from app.tasks.scoring_tasks import (
    batch_daily_workflow,
    daily_scoring_workflow,
    generate_daily_top20,
    score_stage1_task,
)

router = APIRouter(
    prefix="/quality",
    tags=["quality"],
    dependencies=[Depends(get_current_user)],
)


class ScoringTrigger(BaseModel):
    """Request model for triggering scoring."""

    domain_id: int = Field(..., description="Domain ID to score")
    date: str | None = Field(None, description="Date in YYYY-MM-DD format (default: today)")
    force: bool = Field(False, description="Force re-scoring even if already scored")


def _score_date_matches(filter_date: Any) -> Any:
    from datetime import datetime, timedelta

    start = datetime.combine(filter_date, datetime.min.time())
    return or_(
        Article.score_date == filter_date,
        and_(
            Article.score_date.is_(None),
            Article.fetched_at >= start,
            Article.fetched_at < start + timedelta(days=1),
        ),
    )


@router.post("/score/trigger")
@limiter.limit("5/minute")
async def trigger_scoring(
    request: Request,
    trigger: ScoringTrigger,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Trigger complete quality scoring workflow for a domain and date.

    This endpoint triggers the full scoring pipeline:
    1. Stage 1 scoring (heuristic scoring)
    2. Stage 2 scoring (LLM-based scoring)
    3. Score aggregation
    4. Top20 generation

    Args:
        trigger: Scoring trigger request
        db: Database session

    Returns:
        Task information
    """
    # Only the domain owner may trigger paid LLM scoring on it.
    domain = await require_domain_owner(trigger.domain_id, db, current_user)

    # Trigger complete scoring workflow
    from datetime import datetime

    score_date = trigger.date or datetime.now(UTC).strftime("%Y-%m-%d")

    # 调用完整工作流：Stage1 → Stage2 → 聚合 → Top20
    task = broker_delay(
        daily_scoring_workflow,
        domain_id=trigger.domain_id,
        date=score_date,
        force=trigger.force,
    )

    # Estimate completion time based on article count
    count_result = await db.execute(
        select(func.count(Article.id))
        .where(
            Article.domain_id == trigger.domain_id,
            Article.processing_status.in_(["pending", "stage1_completed", "stage2_failed"])
        )
    )
    unscored_count = count_result.scalar() or 0
    estimated_time = max(120, unscored_count * 5)  # 5 seconds per article (includes LLM calls)

    return {
        "success": True,
        "message": f"Complete scoring workflow triggered for domain {domain.name}",
        "domain_id": trigger.domain_id,
        "domain_name": domain.name,
        "date": score_date,
        "force_rescoring": trigger.force,
        "task_id": task.id,
        "articles_to_score": unscored_count,
        "estimated_time_seconds": estimated_time,
        "workflow_steps": ["stage1", "stage2", "aggregate", "top20"],
        "stage2_status": "pending",  # 执行后查询 /quality/scores/{domain_id} 确认结果
    }


@router.post("/score/batch-trigger")
@limiter.limit("5/minute")
async def trigger_batch_scoring(
    request: Request,
    date: str | None = Query(None, description="Date in YYYY-MM-DD format"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Trigger complete scoring workflow for all active domains.

    This endpoint triggers the full scoring pipeline for ALL active domains:
    1. Stage 1 scoring (heuristic scoring)
    2. Stage 2 scoring (LLM-based scoring)
    3. Score aggregation
    4. Top20 generation

    Args:
        date: Optional date string (default: today)
        db: Database session

    Returns:
        Batch trigger information
    """
    from datetime import datetime

    score_date = date or datetime.now(UTC).strftime("%Y-%m-%d")

    # Only the caller's own active domains are scored (no cross-tenant cost).
    domains_result = await db.execute(
        select(Domain).where(
            Domain.status == "active",
            Domain.user_id == current_user.id,
        )
    )
    domains = domains_result.scalars().all()

    if not domains:
        return {
            "success": True,
            "message": "No active domains found",
            "date": score_date,
            "workflows_initiated": 0,
        }

    # Trigger batch workflow — 必须把调用者自己的域传下去: 任务默认扫描
    # 全部 active 域, 不传就是跨租户触发(为所有用户的域烧 LLM 配额)。
    task = broker_delay(
        batch_daily_workflow,
        date=score_date,
        domain_ids=[d.id for d in domains],
    )

    return {
        "success": True,
        "message": f"Batch scoring workflow triggered for {len(domains)} domains",
        "date": score_date,
        "task_id": task.id,
        "domains_count": len(domains),
        "domain_names": [d.name for d in domains],
        "workflow_steps": ["stage1", "stage2", "aggregate", "top20"],
    }


@router.post("/score/stage1/{domain_id}")
@limiter.limit("5/minute")
async def trigger_stage1_scoring(
    request: Request,
    domain_id: int,
    date: str | None = Query(None, description="Date in YYYY-MM-DD format"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Trigger Stage 1 (cheap heuristic) scoring for a domain.

    This endpoint used to dispatch Top20 generation while living under the
    ``/stage1/`` path, which made the web console believe it was re-running
    stage 1. Top20 generation lives at ``/score/top20/{domain_id}``.

    Args:
        domain_id: Domain ID
        date: Optional date string
        db: Database session

    Returns:
        Task information
    """
    domain = await require_domain_owner(domain_id, db, current_user)

    from datetime import datetime

    score_date = date or datetime.now(UTC).strftime("%Y-%m-%d")

    task = broker_delay(score_stage1_task, domain_id, score_date)

    return {
        "success": True,
        "message": f"Stage 1 scoring triggered for domain {domain.name}",
        "domain_id": domain_id,
        "domain_name": domain.name,
        "date": score_date,
        "task_id": task.id,
        "estimated_time_seconds": 30,
    }


@router.post("/score/top20/{domain_id}")
@limiter.limit("5/minute")
async def trigger_top20_generation_alias(
    request: Request,
    domain_id: int,
    date: str | None = Query(None, description="Date in YYYY-MM-DD format"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Alias for Top20 generation under the intuitive path."""
    domain = await require_domain_owner(domain_id, db, current_user)

    from datetime import datetime

    score_date = date or datetime.now(UTC).strftime("%Y-%m-%d")

    task = broker_delay(generate_daily_top20, domain_id, score_date)

    return {
        "success": True,
        "message": f"Top20 generation triggered for domain {domain.name}",
        "domain_id": domain_id,
        "domain_name": domain.name,
        "date": score_date,
        "task_id": task.id,
        "estimated_time_seconds": 30,
    }


@router.get("/scores/{domain_id}")
async def list_domain_scores(
    domain_id: int,
    date: str | None = Query(None, description="Filter by scoring date"),
    min_score: float | None = Query(0.0, description="Minimum score"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    List quality scores for articles in a domain.

    Args:
        domain_id: Domain ID
        date: Optional date filter
        min_score: Minimum score threshold
        skip: Pagination offset
        limit: Maximum results
        db: Database session

    Returns:
        Paginated list of scores
    """
    await require_domain_owner(domain_id, db, current_user)

    query = select(Article).where(
        Article.domain_id == domain_id,
        Article.final_rank_score.is_not(None),
        Article.hidden_by_feedback.is_not(True),
        not_deleted_articles(),
    ).order_by(Article.final_rank_score.desc())

    if date:
        from datetime import datetime as dt
        try:
            filter_date = dt.strptime(date, "%Y-%m-%d")
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid date format, expected YYYY-MM-DD",
            ) from exc
        query = query.where(_score_date_matches(filter_date.date()))
    # min_score 是带默认值 0.0 的可选 query 参数，FastAPI 校验后运行时恒为
    # float（不会是 None），cast 仅为类型收窄。
    if cast("float", min_score) > 0:
        query = query.where(Article.final_rank_score >= min_score)

    # Get total count
    count_result = await db.execute(
        select(func.count()).select_from(query.subquery())
    )
    total = count_result.scalar() or 0

    # Apply pagination
    query = query.options(
        selectinload(Article.source)
    ).offset(skip).limit(limit)

    result = await db.execute(query)
    articles = result.scalars().all()

    return {
        "domain_id": domain_id,
        "date": date,
        "total": total,
        "skip": skip,
        "limit": limit,
        "items": [
            {
                "article_id": article.id,
                "title": article.title,
                "url": article.url,
                "source_name": article.source.name if article.source else None,
                "published_at": article.published_at.isoformat() if article.published_at else None,
                "p1_scores": {
                    "relevance": article.p1_relevance_score,
                    "timeliness": article.p1_timeliness_score,
                    "importance": article.p1_importance_score,
                    "raw": article.p1_raw_score,
                },
                "p2_scores": {
                    "citation": article.p2_citation_score,
                    "cross_link": article.p2_cross_link_score,
                    "reference_count": article.p2_reference_count,
                    "reference_quality": article.p2_reference_quality,
                    "raw": article.p2_raw_score,
                },
                "final_score": article.final_rank_score,
                "confidence": article.final_rank_confidence,
                "percentile": article.final_rank_percentile,
                "is_top20": article.is_top20,
                "daily_rank": article.daily_rank,
            }
            for article in articles
        ],
    }


@router.get("/scores/article/{article_id}")
async def get_article_scores(
    article_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Get detailed quality scores for a specific article.

    Args:
        article_id: Article ID
        db: Database session

    Returns:
        Detailed scoring information

    Raises:
        HTTPException: If article not found
    """
    article = await require_article_access(article_id, db, current_user)

    result = await db.execute(
        select(Article)
        .options(selectinload(Article.source))
        .where(Article.id == article.id)
    )
    article = result.scalar_one()

    return {
        "article_id": article.id,
        "title": article.title,
        "url": article.url,
        "source_name": article.source.name if article.source else None,
        "published_at": article.published_at.isoformat() if article.published_at else None,
        "processing_status": article.processing_status,
        "stage1_scores": {
            "relevance": {
                "score": article.p1_relevance_score,
                "description": "Domain relevance score from embedding similarity"
            },
            "timeliness": {
                "score": article.p1_timeliness_score,
                "description": "Time decay score based on publication age"
            },
            "importance": {
                "score": article.p1_importance_score,
                "description": "Heuristic quality score (length, structure, title)"
            },
            "raw_score": article.p1_raw_score,
            "weight_relevance": 0.4,
            "weight_timeliness": 0.3,
            "weight_importance": 0.3,
        },
        "stage2_scores": {
            "depth": article.p2_depth_score,
            "uniqueness": article.p2_uniqueness_score,
            "relevance": article.p2_relevance_score,
            "citation": {
                "score": article.p2_citation_score,
                "description": "Deprecated alias for depth",
            },
            "cross_link": {
                "score": article.p2_cross_link_score,
                "description": "Deprecated alias for uniqueness",
            },
            "reference_count": article.p2_reference_count,
            "reference_quality": article.p2_reference_quality,
            "raw_score": article.p2_raw_score,
            "weight_depth": 0.25,
            "weight_uniqueness": 0.25,
            "weight_relevance": 0.25,
            "weight_timeliness_retention": 0.20,
            "weight_importance_retention": 0.05,
        },
        "final_score": {
            "score": article.final_rank_score,
            "confidence": article.final_rank_confidence,
            "percentile": article.final_rank_percentile,
            "calculation": (
                "Stage1 * 0.3 + Stage2 * 0.7"
                if article.p2_raw_score
                else "Stage1 (no Stage2 performed)"
            ),
        },
        "ranking": {
            "is_top20": article.is_top20,
            "daily_rank": article.daily_rank,
        },
        "human_feedback": {
            "relevance_score": article.human_relevance_score,
            "quality_score": article.human_quality_score,
            "notes": article.human_feedback_notes,
            "reviewed_at": article.human_reviewed_at.isoformat() if article.human_reviewed_at else None,
        },
    }


@router.get("/stats/{domain_id}")
async def get_quality_stats(
    domain_id: int,
    date: str | None = Query(None, description="Filter by date"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Get quality scoring statistics for a domain.

    Args:
        domain_id: Domain ID
        date: Optional date filter
        db: Database session

    Returns:
        Quality statistics
    """
    await require_domain_owner(domain_id, db, current_user)

    base_conditions = [
        Article.domain_id == domain_id,
        Article.final_rank_score.is_not(None)
    ]
    if date:
        from datetime import datetime as dt
        try:
            filter_date = dt.strptime(date, "%Y-%m-%d")
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid date format, expected YYYY-MM-DD",
            ) from exc
        base_conditions.append(_score_date_matches(filter_date.date()))

    # Total scored articles
    total_result = await db.execute(
        select(func.count())
        .select_from(Article)
        .where(and_(*base_conditions))
    )
    total = total_result.scalar() or 0

    # Score distribution
    high_quality_result = await db.execute(
        select(func.count())
        .select_from(Article)
        .where(and_(*base_conditions, Article.final_rank_score >= 0.8))
    )
    high_quality = high_quality_result.scalar() or 0

    medium_quality_result = await db.execute(
        select(func.count())
        .select_from(Article)
        .where(and_(*base_conditions, Article.final_rank_score >= 0.6, Article.final_rank_score < 0.8))
    )
    medium_quality = medium_quality_result.scalar() or 0

    low_quality_result = await db.execute(
        select(func.count())
        .select_from(Article)
        .where(and_(*base_conditions, Article.final_rank_score < 0.6))
    )
    low_quality = low_quality_result.scalar() or 0

    # Average scores
    avg_p1_result = await db.execute(
        select(func.avg(Article.p1_raw_score))
        .select_from(Article)
        .where(and_(*base_conditions))
    )
    avg_p1 = avg_p1_result.scalar() or 0.0

    avg_p2_result = await db.execute(
        select(func.avg(Article.p2_raw_score))
        .select_from(Article)
        .where(and_(*base_conditions, Article.p2_raw_score.is_not(None)))
    )
    avg_p2 = avg_p2_result.scalar() or 0.0

    avg_final_result = await db.execute(
        select(func.avg(Article.final_rank_score))
        .select_from(Article)
        .where(and_(*base_conditions))
    )
    avg_final = avg_final_result.scalar() or 0.0

    # Stage2 coverage
    stage2_count_result = await db.execute(
        select(func.count())
        .select_from(Article)
        .where(and_(*base_conditions, Article.p2_raw_score.is_not(None)))
    )
    stage2_count = stage2_count_result.scalar() or 0

    # Top20 count
    top20_result = await db.execute(
        select(func.count())
        .select_from(Article)
        .where(and_(*base_conditions, Article.is_top20))
    )
    top20_count = top20_result.scalar() or 0

    return {
        "domain_id": domain_id,
        "date": date,
        "total_scored": total,
        "score_distribution": {
            "high_quality_80plus": high_quality,
            "medium_quality_60_79": medium_quality,
            "low_quality_below60": low_quality,
        },
        "average_scores": {
            "stage1": round(float(avg_p1), 3),
            "stage2": round(float(avg_p2), 3) if avg_p2 else None,
            "final": round(float(avg_final), 3),
        },
        "stage2_coverage": {
            "count": stage2_count,
            "percentage": round((stage2_count / total * 100) if total > 0 else 0, 1),
        },
        "top20_count": top20_count,
    }


@router.get("/unscored/{domain_id}")
async def list_unscored_articles(
    domain_id: int,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    List articles that haven't been scored yet.

    Args:
        domain_id: Domain ID
        skip: Pagination offset
        limit: Maximum results
        db: Database session

    Returns:
        List of unscored articles
    """
    await require_domain_owner(domain_id, db, current_user)

    query = select(Article).where(
        Article.domain_id == domain_id,
        Article.processing_status.in_(["pending", "stage1_completed", "stage2_failed"]),
        Article.final_rank_score.is_(None),
        Article.hidden_by_feedback.is_not(True),
        not_deleted_articles(),
    ).order_by(Article.published_at.desc())

    # Get total count
    count_result = await db.execute(
        select(func.count()).select_from(query.subquery())
    )
    total = count_result.scalar() or 0

    # Apply pagination
    query = query.options(selectinload(Article.source)).offset(skip).limit(limit)
    result = await db.execute(query)
    articles = result.scalars().all()

    return {
        "domain_id": domain_id,
        "total_unscored": total,
        "skip": skip,
        "limit": limit,
        "items": [
            {
                "article_id": article.id,
                "title": article.title,
                "url": article.url,
                "source_name": article.source.name if article.source else None,
                "published_at": article.published_at.isoformat() if article.published_at else None,
                "fetched_at": article.fetched_at.isoformat() if article.fetched_at else None,
                "processing_status": article.processing_status,
            }
            for article in articles
        ],
    }


@router.get("/feedback/{domain_id}")
async def get_feedback_stats(
    domain_id: int,
    days: int = Query(30, ge=1, le=365, description="Period in days"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Get human feedback statistics for quality assessment.

    Args:
        domain_id: Domain ID
        days: Period in days
        db: Database session

    Returns:
        Feedback statistics
    """
    await require_domain_owner(domain_id, db, current_user)

    from datetime import datetime, timedelta

    cutoff_date = datetime.now(UTC) - timedelta(days=days)

    # Get feedback records via Article relationship
    result = await db.execute(
        select(ScoringFeedback)
        .join(Article, ScoringFeedback.article_id == Article.id)
        .where(
            Article.domain_id == domain_id,
            ScoringFeedback.created_at >= cutoff_date
        )
        .order_by(ScoringFeedback.created_at.desc())
    )
    feedback_records = result.scalars().all()

    if not feedback_records:
        return {
            "domain_id": domain_id,
            "period_days": days,
            "total_feedback": 0,
            "message": "No feedback records found for this period"
        }

    # Calculate statistics
    total = len(feedback_records)

    # Average scores
    avg_relevance = sum(
        next(
            (v for v in (f.corrected_relevance_score, f.auto_relevance_score) if v is not None),
            0.5,
        )
        for f in feedback_records
    ) / total if total > 0 else 0.0

    avg_quality = sum(
        next(
            (v for v in (f.corrected_final_score, f.auto_final_score) if v is not None),
            0.5,
        )
        for f in feedback_records
    ) / total if total > 0 else 0.0

    # Good rating percentage (>= 0.6)
    good_count = sum(
        1 for f in feedback_records
        if next(
            (v for v in (f.corrected_final_score, f.auto_final_score) if v is not None),
            0.5,
        ) >= 0.6
    )
    good_percentage = (good_count / total * 100) if total > 0 else 0

    # Model accuracy (comparison with auto scores)
    comparison_count = sum(
        1 for f in feedback_records
        if f.corrected_final_score is not None and f.auto_final_score is not None
    )

    accuracy = 0.0
    if comparison_count > 0:
        deviations = [
            abs(f.corrected_final_score - f.auto_final_score)
            for f in feedback_records
            if f.corrected_final_score is not None and f.auto_final_score is not None
        ]
        avg_deviation = sum(deviations) / len(deviations)
        accuracy = max(0, 1 - avg_deviation)  # Convert deviation to accuracy

    return {
        "domain_id": domain_id,
        "period_days": days,
        "cutoff_date": cutoff_date.isoformat(),
        "total_feedback": total,
        "average_scores": {
            "relevance": round(float(avg_relevance), 3),
            "quality": round(float(avg_quality), 3),
        },
        "good_rating_percentage": round(good_percentage, 1),
        "model_accuracy": round(accuracy, 3),
        "feedback_coverage": round((comparison_count / total * 100) if total > 0 else 0, 1),
    }
