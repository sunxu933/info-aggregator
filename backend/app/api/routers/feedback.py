"""
Feedback API router.

Provides endpoints for submitting human feedback on articles
and retrieving feedback statistics.
"""

from datetime import datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user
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

router = APIRouter(prefix="/feedback", tags=["feedback"])

# Negative feedback (relevance_score <= 2) immediately hides the article from Top20.
NEGATIVE_FEEDBACK_THRESHOLD = 2


@router.post("/", response_model=FeedbackResponse, status_code=status.HTTP_201_CREATED)
async def submit_feedback(
    feedback: FeedbackCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Submit human feedback on article quality.

    Args:
        feedback: Feedback data
        session: Database session

    Returns:
        Created feedback
    """
    # Verify article exists
    article_result = await session.execute(
        select(Article).where(Article.id == feedback.article_id)
    )
    article = article_result.scalar_one_or_none()
    if article is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Article with id {feedback.article_id} not found",
        )

    # Create feedback record
    new_feedback = ScoringFeedback(
        article_id=feedback.article_id,
        feedback_type="correction",
        phase="final",
        corrected_relevance_score=feedback.relevance_score / 5.0,
        corrected_final_score=feedback.quality_score / 5.0,
        notes=feedback.notes,
    )

    session.add(new_feedback)

    # Update article with feedback
    article.human_relevance_score = feedback.relevance_score
    article.human_quality_score = feedback.quality_score
    article.human_feedback_notes = feedback.notes
    article.human_reviewed_at = datetime.utcnow()

    # Negative feedback hides the article from Top20 immediately.
    hidden = feedback.relevance_score <= NEGATIVE_FEEDBACK_THRESHOLD
    if hidden:
        article.hidden_by_feedback = True
        article.is_top20 = False
        if article.daily_rank is not None:
            article.daily_rank = None

    await session.commit()
    await session.refresh(new_feedback)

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
):
    """
    Get all feedback for a specific article.

    Args:
        article_id: Article ID
        session: Database session

    Returns:
        List of feedback entries
    """
    # Verify article exists
    article_result = await session.execute(
        select(Article).where(Article.id == article_id)
    )
    if article_result.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Article with id {article_id} not found",
        )

    # Get feedback
    result = await session.execute(
        select(ScoringFeedback)
        .where(ScoringFeedback.article_id == article_id)
        .order_by(ScoringFeedback.created_at.desc())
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
):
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
    # Get feedback
    query = select(ScoringFeedback).where(ScoringFeedback.user_id == user_id)

    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await session.execute(count_query)
    total = total_result.scalar() or 0

    # Get paginated results
    query = query.order_by(ScoringFeedback.created_at.desc()).offset(skip).limit(limit)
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
):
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
