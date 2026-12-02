"""
Feedback API router.

Provides endpoints for submitting human feedback on articles
and retrieving feedback statistics.
"""

from datetime import datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user
from app.core.authz import require_article_access, require_domain_owner, require_write_access
from app.core.rate_limit import limiter
from app.db.base import get_db
from app.models.article import Article
from app.models.scoring_feedback import ScoringFeedback
from app.models.user import User
from app.schemas.feedback import (
    FeedbackCreate,
    FeedbackListResponse,
    FeedbackResponse,
    FeedbackStatsResponse,
)
from app.services.feedback_service import submit_feedback as service_submit_feedback

router = APIRouter(prefix="/feedback", tags=["feedback"])

@router.post("/", response_model=FeedbackResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("20/minute")
async def submit_feedback(
    request: Request,
    feedback: FeedbackCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> FeedbackResponse:
    """
    Submit human feedback on article quality.

    Args:
        feedback: Feedback data
        session: Database session

    Returns:
        Created feedback
    """
    # Ownership check: feedback is only allowed on the caller's own articles,
    # otherwise any logged-in user could hide another user's Top20 entries.
    require_write_access(current_user)
    article = await require_article_access(feedback.article_id, session, current_user)

    new_feedback, hidden = await service_submit_feedback(
        session=session,
        article=article,
        user=current_user,
        relevance_score=feedback.relevance_score,
        quality_score=feedback.quality_score,
        notes=feedback.notes,
    )

    return FeedbackResponse(
        id=new_feedback.id,
        article_id=new_feedback.article_id,
        relevance_score=feedback.relevance_score,
        quality_score=feedback.quality_score,
        notes=new_feedback.notes,
        created_at=new_feedback.created_at,
        updated_at=new_feedback.updated_at,
        hidden_from_top20=hidden,
    )


@router.get("/article/{article_id}", response_model=FeedbackListResponse)
async def get_article_feedback(
    article_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> FeedbackListResponse:
    """
    Get all feedback for a specific article.

    Args:
        article_id: Article ID
        session: Database session

    Returns:
        List of feedback entries
    """
    # Feedback notes may contain private reviewer comments; viewers cannot read them.
    require_write_access(current_user)
    await require_article_access(article_id, session, current_user)

    # Get feedback
    #
    # 排序必须带 **id 作为次级键**：`created_at` 是 `server_default=func.now()`，
    # 同一秒创建的反馈时间戳**完全相同**（SQLite 的 CURRENT_TIMESTAMP 精度到
    # 秒，PostgreSQL 的 now() 是事务级时间戳）—— 只按 created_at 排序时，
    # 并列记录的先后由实现决定，不稳定。
    #
    # 不稳定的后果不只是"顺序看着乱"：用户反馈列表是**分页**的
    # （offset/limit），次序不定就可能出现跨页重复或漏条。
    result = await session.execute(
        select(ScoringFeedback)
        .where(ScoringFeedback.article_id == article_id)
        .order_by(ScoringFeedback.created_at.desc(), ScoringFeedback.id.desc())
    )
    feedback_list = result.scalars().all()

    return FeedbackListResponse(
        items=[
            FeedbackResponse(
                id=f.id,
                article_id=f.article_id,
                relevance_score=max(1, min(5, int(round((f.corrected_relevance_score or 0) * 5)))),
                quality_score=max(1, min(5, int(round((f.corrected_final_score or 0) * 5)))),
                notes=f.notes,
                created_at=f.created_at,
                updated_at=f.updated_at,
            )
            for f in feedback_list
        ],
        total=len(feedback_list),
    )


@router.get("/user/{user_id}", response_model=FeedbackListResponse)
async def get_user_feedback(
    user_id: UUID,
    skip: int = Query(0, ge=0, description="Number of items to skip"),
    limit: int = Query(100, ge=1, le=100, description="Number of items to return"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> FeedbackListResponse:
    """
    Get all feedback from a specific user.

    Args:
        user_id: User ID
        skip: Number of items to skip
        limit: Number of items to return
        session: Database session

    Returns:
        List of feedback entries
    """
    # Only the requested user's own feedback is visible.
    if user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Feedback for user {user_id} not found",
        )

    # Get feedback
    query = select(ScoringFeedback).where(ScoringFeedback.user_id == user_id)

    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await session.execute(count_query)
    total = total_result.scalar() or 0

    # Get paginated results
    query = query.order_by(
        ScoringFeedback.created_at.desc(), ScoringFeedback.id.desc()
    ).offset(skip).limit(limit)
    result = await session.execute(query)
    feedback_list = result.scalars().all()

    return FeedbackListResponse(
        items=[
            FeedbackResponse(
                id=f.id,
                article_id=f.article_id,
                relevance_score=max(1, min(5, int(round((f.corrected_relevance_score or 0) * 5)))),
                quality_score=max(1, min(5, int(round((f.corrected_final_score or 0) * 5)))),
                notes=f.notes,
                created_at=f.created_at,
                updated_at=f.updated_at,
            )
            for f in feedback_list
        ],
        total=total,
    )


@router.get("/stats/{domain_id}/{date_str}", response_model=FeedbackStatsResponse)
async def get_feedback_stats(
    domain_id: int,
    date_str: str,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> FeedbackStatsResponse:
    """
    Get feedback statistics for a domain on a specific date.

    Args:
        domain_id: Domain ID
        date_str: Date string in YYYY-MM-DD format
        session: Database session

    Returns:
        Feedback statistics
    """
    try:
        query_date = datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid date format. Use YYYY-MM-DD",
        )

    next_date = query_date + timedelta(days=1)

    # Stats only for the caller's own domain.
    await require_domain_owner(domain_id, session, current_user, readonly=True)

    # Get feedback for articles in domain on this date
    query = select(ScoringFeedback).join(Article).where(
        and_(
            Article.domain_id == domain_id,
            Article.fetched_at >= query_date,
            Article.fetched_at < next_date,
        )
    )

    result = await session.execute(query)
    feedback_list = result.scalars().all()

    if not feedback_list:
        return FeedbackStatsResponse(
            domain_id=domain_id,
            date=query_date.date(),
            total_feedback=0,
            avg_relevance_score=0.0,
            avg_quality_score=0.0,
            distribution_relevance={},
            distribution_quality={},
        )

    # Calculate statistics
    total_feedback = len(feedback_list)
    avg_relevance = sum(
        (f.corrected_relevance_score or 0) * 5 for f in feedback_list
    ) / total_feedback
    avg_quality = sum(
        (f.corrected_final_score or 0) * 5 for f in feedback_list
    ) / total_feedback

    # Calculate distributions (scores are stored as 0-1 floats, convert to 1-5 scale)
    relevance_dist = {str(i): 0 for i in range(1, 6)}
    quality_dist = {str(i): 0 for i in range(1, 6)}

    for f in feedback_list:
        rel_score = int(round((f.corrected_relevance_score or 0) * 5))
        rel_score = max(1, min(5, rel_score))
        relevance_dist[str(rel_score)] += 1

        qual_score = int(round((f.corrected_final_score or 0) * 5))
        qual_score = max(1, min(5, qual_score))
        quality_dist[str(qual_score)] += 1

    return FeedbackStatsResponse(
        domain_id=domain_id,
        date=query_date.date(),
        total_feedback=total_feedback,
        avg_relevance_score=round(avg_relevance, 2),
        avg_quality_score=round(avg_quality, 2),
        distribution_relevance=relevance_dist,
        distribution_quality=quality_dist,
    )
