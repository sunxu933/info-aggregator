"""
Article data management API router (CRUD perspective).

Responsibilities: Standard RESTful endpoints for article data retrieval,
Top20 ranking, and date-based queries. Uses Pydantic response schemas
for strict type validation.

NOTE: This router focuses on DATA ACCESS. The /content router provides
CONSUMER-FRIENDLY endpoints (feed, trending, search, stats) for front-end
display. Both read the Article table but serve different purposes.
"""

from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.base import get_db
from app.models.article import Article
from app.models.domain import Domain
from app.schemas.article import (
    ArticleListResponse,
    ArticleResponse,
    Top20Item,
    Top20Response,
)

router = APIRouter(prefix="/articles", tags=["articles"])


async def get_article_or_404(
    article_id: int,
    session: AsyncSession,
) -> Article:
    """
    Get article by ID or raise 404.

    Args:
        article_id: Article ID
        session: Database session

    Returns:
        Article instance

    Raises:
        HTTPException: If article not found
    """
    result = await session.execute(
        select(Article)
        .options(selectinload(Article.source), selectinload(Article.domain))
        .where(Article.id == article_id)
    )
    article = result.scalar_one_or_none()
    if article is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Article with id {article_id} not found",
        )
    return article


@router.get("/", response_model=ArticleListResponse)
async def list_articles(
    domain_id: int | None = Query(None, description="Filter by domain ID"),
    source_id: int | None = Query(None, description="Filter by source ID"),
    is_top20: bool | None = Query(None, description="Filter Top20 articles only"),
    score_date: date | None = Query(None, description="Filter by score date"),
    processing_status: str | None = Query(None, description="Filter by processing status"),
    language: str | None = Query(None, description="Filter by language"),
    skip: int = Query(0, ge=0, description="Number of items to skip"),
    limit: int = Query(100, ge=1, le=100, description="Number of items to return"),
    session: AsyncSession = Depends(get_db),
):
    """
    Get list of articles with optional filtering.

    Args:
        domain_id: Optional domain filter
        source_id: Optional source filter
        is_top20: Optional Top20 filter
        score_date: Optional score date filter
        processing_status: Optional status filter
        language: Optional language filter
        skip: Number of items to skip
        limit: Number of items to return
        session: Database session

    Returns:
        Paginated list of articles
    """
    query = select(Article).options(
        selectinload(Article.source), selectinload(Article.domain)
    )

    if domain_id is not None:
        query = query.where(Article.domain_id == domain_id)
    if source_id is not None:
        query = query.where(Article.source_id == source_id)
    if is_top20 is not None:
        query = query.where(
            and_(
                Article.final_rank_percentile >= 95,
                Article.final_rank_percentile <= 100,
            )
        )
    if score_date:
        # Filter by fetched_at date
        query_date = datetime.combine(score_date, datetime.min.time())
        next_date = query_date + timedelta(days=1)
        query = query.where(
            and_(Article.fetched_at >= query_date, Article.fetched_at < next_date)
        )
    if processing_status:
        query = query.where(Article.processing_status == processing_status)
    if language:
        query = query.where(Article.language == language)

    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await session.execute(count_query)
    total = total_result.scalar() or 0

    # Get paginated results
    query = query.order_by(desc(Article.fetched_at)).offset(skip).limit(limit)
    result = await session.execute(query)
    articles = result.scalars().all()

    page = skip // limit + 1
    pages = (total + limit - 1) // limit

    return ArticleListResponse(
        items=[ArticleResponse.model_validate(article) for article in articles],
        total=total,
        page=page,
        page_size=limit,
        pages=pages,
    )


@router.get("/top20/{domain_id}", response_model=Top20Response)
async def get_top20(
    domain_id: int,
    score_date: date | None = Query(None, description="Score calculation date"),
    session: AsyncSession = Depends(get_db),
):
    """
    Get Top20 ranked articles for a domain.

    Args:
        domain_id: Domain ID
        score_date: Optional date for scores (defaults to today)
        session: Database session

    Returns:
        Top20 articles list
    """
    # Verify domain exists
    domain_result = await session.execute(
        select(Domain).where(Domain.id == domain_id)
    )
    domain = domain_result.scalar_one_or_none()
    if domain is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Domain with id {domain_id} not found",
        )

    # Set date filter
    if score_date:
        query_date = datetime.combine(score_date, datetime.min.time())
        next_date = query_date + timedelta(days=1)
    else:
        # Default to today
        today = date.today()
        query_date = datetime.combine(today, datetime.min.time())
        next_date = query_date + timedelta(days=1)

    # Get top 20 articles with highest final scores
    query = (
        select(Article)
        .options(selectinload(Article.source))
        .where(
            and_(
                Article.domain_id == domain_id,
                Article.final_rank_score.is_not(None),
                Article.fetched_at >= query_date,
                Article.fetched_at < next_date,
                Article.is_duplicate.is_not(True),
            )
        )
        .order_by(desc(Article.final_rank_score))
        .limit(20)
    )

    result = await session.execute(query)
    articles = result.scalars().all()

    # Get total scored articles for this domain/date
    count_result = await session.execute(
        select(func.count())
        .select_from(Article)
        .where(
            and_(
                Article.domain_id == domain_id,
                Article.final_rank_score.is_not(None),
                Article.fetched_at >= query_date,
                Article.fetched_at < next_date,
            )
        )
    )
    total_articles = count_result.scalar() or 0

    # Create Top20 items
    items = [
        Top20Item(
            rank=idx + 1,
            article_id=article.id,
            title=article.title,
            url=article.url,
            source_name=article.source.name if article.source else "Unknown",
            published_at=article.published_at,
            final_score=round(article.final_rank_score or 0, 4),
            percentile=round(article.final_rank_percentile or 0, 2),
            excerpt=article.excerpt,
        )
        for idx, article in enumerate(articles)
    ]

    return Top20Response(
        domain_id=domain_id,
        domain_name=domain.name,
        score_date=score_date or date.today(),
        items=items,
        total_articles=total_articles,
        generated_at=datetime.utcnow(),
    )


@router.get("/daily/{date_str}", response_model=ArticleListResponse)
async def get_daily_articles(
    date_str: str,
    domain_id: int | None = Query(None, description="Filter by domain ID"),
    skip: int = Query(0, ge=0, description="Number of items to skip"),
    limit: int = Query(100, ge=1, le=100, description="Number of items to return"),
    session: AsyncSession = Depends(get_db),
):
    """
    Get articles for a specific date.

    Args:
        date_str: Date string in YYYY-MM-DD format
        domain_id: Optional domain filter
        skip: Number of items to skip
        limit: Number of items to return
        session: Database session

    Returns:
        Paginated list of articles
    """
    try:
        query_date = datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid date format. Use YYYY-MM-DD",
        )

    next_date = query_date + timedelta(days=1)

    query = select(Article).options(
        selectinload(Article.source), selectinload(Article.domain)
    ).where(
        and_(Article.fetched_at >= query_date, Article.fetched_at < next_date)
    )

    if domain_id is not None:
        query = query.where(Article.domain_id == domain_id)

    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await session.execute(count_query)
    total = total_result.scalar() or 0

    # Get paginated results
    query = query.order_by(desc(Article.final_rank_score)).offset(skip).limit(limit)
    result = await session.execute(query)
    articles = result.scalars().all()

    page = skip // limit + 1
    pages = (total + limit - 1) // limit

    return ArticleListResponse(
        items=[ArticleResponse.model_validate(article) for article in articles],
        total=total,
        page=page,
        page_size=limit,
        pages=pages,
    )


@router.get("/{article_id}", response_model=ArticleResponse)
async def get_article(
    article_id: int,
    session: AsyncSession = Depends(get_db),
):
    """
    Get article details by ID.

    Args:
        article_id: Article ID
        session: Database session

    Returns:
        Article details
    """
    article = await get_article_or_404(article_id, session)
    return ArticleResponse.model_validate(article)
