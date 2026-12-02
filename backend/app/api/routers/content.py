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
    not_low_quality_articles,
    require_article_access,
    require_domain_owner,
    user_source_ids,
)
from app.db.base import get_db
from app.models.article import Article
from app.models.user import User
from app.utils.timeutils import utcnow_naive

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


def _escape_like(value: str) -> str:
    """转义 ILIKE/LIKE 通配符（``\\``、``%``、``_``）。

    用户输入直接拼 ``%{q}%`` 时，``%``/``_`` 会被当成通配符（``%`` 匹配
    任意串、``_`` 匹配单字符），搜索语义失真；配合 ``ilike(..., escape="\\")``
    使用。
    """
    return (
        value.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )


@router.get("/items")
async def list_items(
    domain_id: int | None = Query(None, description="Filter by domain ID"),
    source_id: int | None = Query(None, description="Filter by source ID"),
    language: str | None = Query(None, description="Filter by language"),
    min_score: float | None = Query(
        None,
        ge=0,
        le=1,
        description=(
            "Absolute final-score floor (legacy). When omitted, the relative "
            "gate applies: Top20 or domain percentile >= 80"
        ),
    ),
    is_top20: bool | None = Query(None, description="Filter by Top20 status"),
    sort: str = Query("time", description="Sort order: time (newest first, default) or score (quality desc)"),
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
        sort: "score" (quality desc, default) or "time" (newest first,
            published_at falling back to fetched_at)
        skip: Number of results to skip
        limit: Maximum number of results
        db: Database session

    Returns:
        Paginated list of content items
    """
    if sort == "time":
        query = select(Article).order_by(
            func.coalesce(Article.published_at, Article.fetched_at).desc()
        )
    else:
        query = select(Article).order_by(
            Article.final_rank_score.desc().nullslast(),
            Article.id.desc(),
        )
    query = query.where(Article.source_id.in_(user_source_ids(current_user)))
    query = query.where(Article.hidden_by_feedback.is_not(True))
    query = query.where(not_deleted_articles())
    query = query.where(not_low_quality_articles())

    # Apply filters
    if domain_id is not None:
        query = query.where(Article.domain_id == domain_id)
    if source_id is not None:
        query = query.where(Article.source_id == source_id)
    if language is not None:
        query = query.where(Article.language == language)
    # 2026-11-28: 默认门槛从"全局绝对分 >= 0.5"改为**域内相对** ——
    # 各域分数刻度不可比 (政策域中位 0.45 vs AI 域 0.77), 全局 0.5 曾把
    # 信息流变成 89% AI 域、政策域 Top20 前 5 只进 1 篇。相对口径 =
    # Top20 文章 或 域内百分位 >= 80 (每域的头部约 20%)。
    # 显式传 min_score 仍是绝对分过滤 (兼容旧调用方)。
    if min_score is not None:
        if min_score > 0:
            query = query.where(Article.final_rank_score >= min_score)
    else:
        query = query.where(
            or_(
                Article.is_top20.is_(True),
                Article.final_rank_percentile >= 80,
            )
        )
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
                # LLM 推荐理由 (精排的可解释文本, 卡片展示用)
                "p2_reasoning": article.p2_reasoning,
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
        "content_zh": article.content_zh,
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
        **translation_fields(article),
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
        # LLM 推荐理由 (精排的可解释文本, 详情/卡片展示用)
        "p2_reasoning": article.p2_reasoning,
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
    from datetime import timedelta

    cutoff_date = utcnow_naive() - timedelta(days=days)

    domain = await require_domain_owner(domain_id, db, current_user, readonly=True)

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
            not_low_quality_articles(),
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
    from datetime import timedelta

    cutoff_time = utcnow_naive() - timedelta(hours=hours)

    query = (
        select(Article)
        .options(
            selectinload(Article.source),
            selectinload(Article.domain)
        )
        .where(
            func.coalesce(Article.published_at, Article.fetched_at) >= cutoff_time,
            Article.is_duplicate.is_not(True),
            Article.hidden_by_feedback.is_not(True),
            not_deleted_articles(),
            not_low_quality_articles(),
            Article.source_id.in_(user_source_ids(current_user)),
            # 2026-11-29: 与内容流同口径的域内相对门槛 —— 此前"窗口内分数
            # 最高"的弱域垃圾 (研讨会报名页/行情页) 能直接占据趋势位;
            # 门槛后趋势是精选流的子集 (Top20 或域内百分位 >= 80)。
            or_(
                Article.is_top20.is_(True),
                Article.final_rank_percentile >= 80,
            ),
        )
        .order_by(
            Article.final_rank_score.desc().nullslast(),
            func.coalesce(Article.published_at, Article.fetched_at).desc(),
        )
        .limit(limit)
    )

    if domain_id is not None:
        await require_domain_owner(domain_id, db, current_user, readonly=True)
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
                "domain_id": article.domain_id,
                "domain_name": article.domain.name if article.domain else None,
                **time_fields(article),
                "final_rank_score": article.final_rank_score,
                "final_rank_percentile": article.final_rank_percentile,
                "is_top20": article.is_top20,
                "p2_reasoning": article.p2_reasoning,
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
    sort: str = Query(
        "score",
        description="Sort order: score (quality desc, default) or time (newest first)",
    ),
    curated: bool = Query(
        False,
        description="Only Top20 or domain percentile >= 80, the same gate as the reader feed",
    ),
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
        sort: "score" (quality desc, default) or "time" (newest first)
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
                Article.title.ilike(f"%{_escape_like(q)}%", escape="\\"),
                Article.excerpt.ilike(f"%{_escape_like(q)}%", escape="\\"),
                # 不扫正文：content 是大字段，ILIKE 会把搜索拖到超时。
                # 中文译文也要能搜到 —— 内容流显示的是译文
                Article.title_zh.ilike(f"%{_escape_like(q)}%", escape="\\"),
                Article.excerpt_zh.ilike(f"%{_escape_like(q)}%", escape="\\"),
            ),
            Article.is_duplicate.is_not(True),
            Article.hidden_by_feedback.is_not(True),
            not_deleted_articles(),
            not_low_quality_articles(),
            Article.source_id.in_(user_source_ids(current_user)),
        )
    )
    if curated:
        query = query.where(
            or_(
                Article.is_top20.is_(True),
                Article.final_rank_percentile >= 80,
            )
        )
    # sort=time: 最新优先, 无发布时间回退收录时间 (与 /content/items 同口径)
    if sort == "time":
        query = query.order_by(
            func.coalesce(Article.published_at, Article.fetched_at).desc()
        )
    else:
        query = query.order_by(
            Article.final_rank_score.desc().nullslast(),
            Article.id.desc(),
        )

    if domain_id is not None:
        await require_domain_owner(domain_id, db, current_user, readonly=True)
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
                "domain_id": article.domain_id,
                "domain_name": article.domain.name if article.domain else None,
                **time_fields(article),
                "final_rank_score": article.final_rank_score,
                "final_rank_percentile": article.final_rank_percentile,
                "is_top20": article.is_top20,
                "p2_reasoning": article.p2_reasoning,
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
    from datetime import timedelta

    cutoff_date = utcnow_naive() - timedelta(days=days)

    # Base query with optional domain filter
    base_conditions = [
        Article.published_at >= cutoff_date,
        Article.is_duplicate.is_not(True),
        Article.hidden_by_feedback.is_not(True),
        not_deleted_articles(),
        not_low_quality_articles(),
        Article.source_id.in_(user_source_ids(current_user)),
    ]
    if domain_id is not None:
        await require_domain_owner(domain_id, db, current_user, readonly=True)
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
    # dict(Row 序列) 的构造 mypy 推不动（Row 不是 tuple），改为按列索引取值，
    # 键序/覆盖语义与 dict(...) 完全一致（language 可为 NULL，键类型为
    # str | None，与原行为相同）。
    language_dist: dict[str | None, int] = {
        row[0]: row[1] for row in lang_result.all()
    }

    # Daily publication trend (last 7 days).
    # published_at 是 naive UTC 列：func.date(published_at) 直接按 UTC 日历日
    # 分组，一条查询代替原来逐日窗口的 7 条串行 count，语义不变。
    trend_rows = (
        await db.execute(
            select(
                func.date(Article.published_at).label("day"),
                func.count().label("cnt"),
            )
            .select_from(Article)
            .where(and_(*base_conditions))
            .group_by(func.date(Article.published_at))
        )
    ).all()
    day_counts = {str(day): cnt for day, cnt in trend_rows}

    now = utcnow_naive()
    daily_stats = []
    # 与原实现一致的升序：从 7 天前到 1 天前（今天不算，缺日补 0）。
    for i in range(7, 0, -1):
        day_label = (now - timedelta(days=i)).strftime("%Y-%m-%d")
        daily_stats.append({
            "date": day_label,
            "count": day_counts.get(day_label, 0),
        })

    return {
        "domain_id": domain_id,
        "period_days": days,
        "cutoff_date": cutoff_date.isoformat(),
        "total_articles": total,
        "average_score": round(float(avg_score), 3),
        "top20_count": top20_count,
        "language_distribution": language_dist,
        "daily_publication_trend": daily_stats,
    }
