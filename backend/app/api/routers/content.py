"""
Content consumer-facing API router (reading portal perspective).

Responsibilities: Provide front-end-friendly endpoints for content consumption
- personalized feed, trending, search, stats overview.
Returns flexible dict-based responses tailored for display.

NOTE: This router focuses on CONSUMER DISPLAY. The /articles router provides
DATA MANAGEMENT endpoints (CRUD, Top20, daily queries) with strict Pydantic
schemas. Both read the Article table but serve different purposes.
"""

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.auth import get_current_user
from app.core.authz import (
    not_deleted_articles,
    require_article_access,
    require_domain_owner,
    user_source_ids,
)
from app.db.base import get_db
from app.models.article import Article
from app.models.user import User

from ._display import (
    display_excerpt,
    display_title,
    policy_fields,
    time_fields,
    translation_fields,
)

router = APIRouter(
    prefix="/content",
    tags=["content"],
    # Content is private: every read requires a logged-in user and is scoped
    # to that user's own sources.
    dependencies=[Depends(get_current_user)],
)


@router.get("/items")
async def list_items(
    domain_id: int | None = Query(None, description="Filter by domain ID"),
    source_id: int | None = Query(None, description="Filter by source ID"),
    language: str | None = Query(None, description="Filter by language"),
    min_score: float | None = Query(0.5, ge=0, le=1, description="Minimum final rank score"),
    is_top20: bool | None = Query(None, description="Filter by Top20 status"),
    skip: int = Query(0, ge=0, description="Number of results to skip"),
    limit: int = Query(20, ge=1, le=100, description="Maximum number of results"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    List content items with filtering and pagination.

    Args:
        domain_id: Optional domain filter
        source_id: Optional source filter
        language: Optional language filter
        min_score: Minimum score threshold
        is_top20: Filter by Top20 status
        skip: Pagination offset
        limit: Maximum results to return
        db: Database session

    Returns:
        Paginated list of content items
    """
    query = select(Article).order_by(Article.final_rank_score.desc())
    query = query.where(Article.source_id.in_(user_source_ids(current_user.id)))
    query = query.where(Article.hidden_by_feedback.is_not(True))
    query = query.where(not_deleted_articles())

    # Apply filters
    if domain_id is not None:
        query = query.where(Article.domain_id == domain_id)
    if source_id is not None:
        query = query.where(Article.source_id == source_id)
    if language is not None:
        query = query.where(Article.language == language)
    if min_score > 0:
        query = query.where(Article.final_rank_score >= min_score)
    if is_top20 is not None:
        query = query.where(Article.is_top20 == is_top20)

    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    # Apply pagination and load related data
    query = query.options(
        selectinload(Article.source),
        selectinload(Article.domain)
    ).offset(skip).limit(limit)

    result = await db.execute(query)
    articles = result.scalars().all()

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "items": [
            {
                **time_fields(article),
                "id": article.id,
                **translation_fields(article),
                **policy_fields(article),
                "title": display_title(article),
                "url": article.url,
                "excerpt": display_excerpt(article),
                "source_name": article.source.name if article.source else None,
                "domain_id": article.domain_id,
                "domain_name": article.domain.name if article.domain else None,
                "language": article.language,
                "final_rank_score": article.final_rank_score,
                "final_rank_percentile": article.final_rank_percentile,
                "is_top20": article.is_top20,
                "daily_rank": article.daily_rank,
                "p1_relevance_score": article.p1_relevance_score,
                "p1_timeliness_score": article.p1_timeliness_score,
                "p1_importance_score": article.p1_importance_score,
                "p2_citation_score": article.p2_citation_score,
                "p2_cross_link_score": article.p2_cross_link_score,
                "p2_raw_score": article.p2_raw_score,
            }
            for article in articles
        ],
    }


@router.get("/items/{article_id}")
async def get_item(
    article_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Get detailed information about a specific content item.

    Args:
        article_id: Article ID
        db: Database session

    Returns:
        Detailed article information

    Raises:
        HTTPException: If article not found (404)
    """
    article = await require_article_access(article_id, db, current_user)

    result = await db.execute(
        select(Article)
        .options(
            selectinload(Article.source),
            selectinload(Article.domain)
        )
        .where(Article.id == article.id)
    )
    article = result.scalar_one()

    return {
        "id": article.id,
        "title": display_title(article),
        "url": article.url,
        "content": article.content,
        "excerpt": display_excerpt(article),
        "author": article.author,
        "source_id": article.source_id,
        "source": {
            "id": article.source.id,
            "name": article.source.name,
            "url": article.source.url,
        } if article.source else None,
        "domain_id": article.domain_id,
        "domain": {
            "id": article.domain.id,
            "name": article.domain.name,
        } if article.domain else None,
        "language": article.language,
        **time_fields(article),
        **policy_fields(article),
        "fetched_at": article.fetched_at.isoformat() if article.fetched_at else None,
        "word_count": article.word_count,
        "is_duplicate": article.is_duplicate,
        "duplicate_of": article.duplicate_of,
        # Stage 1 scores
        "p1_relevance_score": article.p1_relevance_score,
        "p1_timeliness_score": article.p1_timeliness_score,
        "p1_importance_score": article.p1_importance_score,
        "p1_raw_score": article.p1_raw_score,
        # Stage 2 scores
        "p2_citation_score": article.p2_citation_score,
        "p2_cross_link_score": article.p2_cross_link_score,
        "p2_raw_score": article.p2_raw_score,
        # Final ranking
        "final_rank_score": article.final_rank_score,
        "final_rank_confidence": article.final_rank_confidence,
        "final_rank_percentile": article.final_rank_percentile,
        "is_top20": article.is_top20,
        "daily_rank": article.daily_rank,
        # Human feedback
        "human_relevance_score": article.human_relevance_score,
        "human_quality_score": article.human_quality_score,
        "human_feedback_notes": article.human_feedback_notes,
        "human_reviewed_at": article.human_reviewed_at.isoformat() if article.human_reviewed_at else None,
        # Metadata
        "metadata": article.extra_metadata,
    }


@router.get("/feed/{domain_id}")
async def get_feed(
    domain_id: int,
    days: int = Query(7, ge=1, le=30, description="Number of days to include"),
    min_score: float = Query(0.6, ge=0, le=1, description="Minimum score threshold"),
    limit: int = Query(50, ge=1, le=200, description="Maximum items to return"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Get personalized high-quality content feed for a domain.

    Returns top-scoring articles from recent days, filtered by quality threshold.

    Args:
        domain_id: Domain ID
        days: Number of recent days to include
        min_score: Minimum final rank score
        limit: Maximum results
        db: Database session

    Returns:
        Curated content feed
    """
    from datetime import datetime, timedelta

    cutoff_date = datetime.utcnow() - timedelta(days=days)

    domain = await require_domain_owner(domain_id, db, current_user)

    # Get top quality articles
    query = (
        select(Article)
        .options(
            selectinload(Article.source),
        )
        .where(
            Article.domain_id == domain_id,
            Article.published_at >= cutoff_date,
            Article.final_rank_score >= min_score,
            Article.is_duplicate.is_not(True),
            Article.hidden_by_feedback.is_not(True),
            not_deleted_articles(),
        )
        .order_by(Article.final_rank_score.desc())
        .limit(limit)
    )

    result = await db.execute(query)
    articles = result.scalars().all()

    return {
        "domain_id": domain_id,
        "domain_name": domain.name,
        "days": days,
        "min_score": min_score,
        "cutoff_date": cutoff_date.isoformat(),
        "total_items": len(articles),
        "items": [
            {
                "id": article.id,
                **translation_fields(article),
                **policy_fields(article),
                "title": display_title(article),
                "url": article.url,
                "excerpt": display_excerpt(article),
                "source_name": article.source.name if article.source else None,
                **time_fields(article),
                "final_rank_score": article.final_rank_score,
                "final_rank_percentile": article.final_rank_percentile,
                "daily_rank": article.daily_rank,
                "language": article.language,
                "word_count": article.word_count,
            }
            for article in articles
        ],
    }


@router.get("/trending")
async def get_trending(
    domain_id: int | None = Query(None, description="Filter by domain"),
    hours: int = Query(24, ge=1, le=168, description="Trending time window in hours"),
    limit: int = Query(20, ge=1, le=100, description="Maximum results"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Get trending content based on recent high-scoring articles.

    Args:
        domain_id: Optional domain filter
        hours: Time window in hours
        limit: Maximum results
        db: Database session

    Returns:
        Trending content list
    """
    from datetime import datetime, timedelta

    cutoff_time = datetime.utcnow() - timedelta(hours=hours)

    query = (
        select(Article)
        .options(
            selectinload(Article.source),
            selectinload(Article.domain)
        )
        .where(
            Article.published_at >= cutoff_time,
            Article.is_duplicate.is_not(True),
            Article.hidden_by_feedback.is_not(True),
            not_deleted_articles(),
            Article.source_id.in_(user_source_ids(current_user.id)),
        )
        .order_by(
            Article.final_rank_score.desc(),
            Article.published_at.desc()
        )
        .limit(limit)
    )

    if domain_id is not None:
        await require_domain_owner(domain_id, db, current_user)
        query = query.where(Article.domain_id == domain_id)

    result = await db.execute(query)
    articles = result.scalars().all()

    return {
        "hours": hours,
        "cutoff_time": cutoff_time.isoformat(),
        "total_items": len(articles),
        "items": [
            {
                "id": article.id,
                **translation_fields(article),
                **policy_fields(article),
                "title": display_title(article),
                "url": article.url,
                "excerpt": display_excerpt(article),
                "source_name": article.source.name if article.source else None,
                "domain_name": article.domain.name if article.domain else None,
                **time_fields(article),
                "final_rank_score": article.final_rank_score,
                "language": article.language,
            }
            for article in articles
        ],
    }


@router.get("/search")
async def search_content(
    q: str = Query(..., min_length=2, description="Search query"),
    domain_id: int | None = Query(None, description="Filter by domain"),
    language: str | None = Query(None, description="Filter by language"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Search content by title and excerpt.

    Args:
        q: Search query string
        domain_id: Optional domain filter
        language: Optional language filter
        skip: Pagination offset
        limit: Maximum results
        db: Database session

    Returns:
        Search results
    """
    query = (
        select(Article)
        .options(
            selectinload(Article.source),
            selectinload(Article.domain)
        )
        .where(
            or_(
                Article.title.ilike(f"%{q}%"),
                Article.excerpt.ilike(f"%{q}%"),
                Article.content.ilike(f"%{q}%"),
                # 中文译文也要能搜到 —— 内容流显示的是译文
                Article.title_zh.ilike(f"%{q}%"),
                Article.excerpt_zh.ilike(f"%{q}%"),
            ),
            Article.is_duplicate.is_not(True),
            Article.hidden_by_feedback.is_not(True),
            not_deleted_articles(),
            Article.source_id.in_(user_source_ids(current_user.id)),
        )
        .order_by(Article.final_rank_score.desc())
    )

    if domain_id is not None:
        await require_domain_owner(domain_id, db, current_user)
        query = query.where(Article.domain_id == domain_id)
    if language is not None:
        query = query.where(Article.language == language)

    # Get total count
    count_subquery = query.subquery()
    count_result = await db.execute(
        select(func.count()).select_from(count_subquery)
    )
    total = count_result.scalar() or 0

    # Apply pagination
    query = query.offset(skip).limit(limit)
    result = await db.execute(query)
    articles = result.scalars().all()

    return {
        "query": q,
        "total": total,
        "skip": skip,
        "limit": limit,
        "items": [
            {
                "id": article.id,
                **translation_fields(article),
                **policy_fields(article),
                "title": display_title(article),
                "url": article.url,
                "excerpt": display_excerpt(article),
                "source_name": article.source.name if article.source else None,
                "domain_name": article.domain.name if article.domain else None,
                **time_fields(article),
                "final_rank_score": article.final_rank_score,
                "language": article.language,
            }
            for article in articles
        ],
    }


@router.get("/stats/overview")
async def get_content_stats(
    domain_id: int | None = Query(None, description="Filter by domain"),
    days: int = Query(30, ge=1, le=365, description="Statistics period in days"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Get content statistics overview.

    Args:
        domain_id: Optional domain filter
        days: Statistics period
        db: Database session

    Returns:
        Content statistics
    """
    from datetime import datetime, timedelta

    cutoff_date = datetime.utcnow() - timedelta(days=days)

    # Base query with optional domain filter
    base_conditions = [
        Article.published_at >= cutoff_date,
        Article.is_duplicate.is_not(True),
        Article.source_id.in_(user_source_ids(current_user.id)),
    ]
    if domain_id is not None:
        await require_domain_owner(domain_id, db, current_user)
        base_conditions.append(Article.domain_id == domain_id)

    # Total articles
    total_result = await db.execute(
        select(func.count())
        .select_from(Article)
        .where(and_(*base_conditions))
    )
    total = total_result.scalar() or 0

    # Average quality score
    avg_score_result = await db.execute(
        select(func.avg(Article.final_rank_score))
        .select_from(Article)
        .where(and_(*base_conditions))
    )
    avg_score = avg_score_result.scalar() or 0.0

    # Top20 count
    top20_result = await db.execute(
        select(func.count())
        .select_from(Article)
        .where(and_(*base_conditions, Article.is_top20))
    )
    top20_count = top20_result.scalar() or 0

    # Language distribution
    lang_result = await db.execute(
        select(Article.language, func.count())
        .select_from(Article)
        .where(and_(*base_conditions))
        .group_by(Article.language)
    )
    language_dist = dict(lang_result.all())

    # Daily publication trend (last 7 days)
    from datetime import datetime, timedelta

    daily_stats = []
    for i in range(7):
        day_start = datetime.utcnow() - timedelta(days=i+1)
        day_end = datetime.utcnow() - timedelta(days=i)

        day_result = await db.execute(
            select(func.count())
            .select_from(Article)
            .where(
                and_(
                    *base_conditions,
                    Article.published_at >= day_start,
                    Article.published_at < day_end
                )
            )
        )
        daily_stats.append({
            "date": day_start.strftime("%Y-%m-%d"),
            "count": day_result.scalar() or 0
        })

    return {
        "domain_id": domain_id,
        "period_days": days,
        "cutoff_date": cutoff_date.isoformat(),
        "total_articles": total,
        "average_score": round(float(avg_score), 3),
        "top20_count": top20_count,
        "language_distribution": language_dist,
        "daily_publication_trend": list(reversed(daily_stats)),
    }
