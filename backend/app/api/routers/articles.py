"""
Article data management API router (CRUD perspective).

Responsibilities: Standard RESTful endpoints for article data retrieval,
Top20 ranking, and date-based queries. Uses Pydantic response schemas
for strict type validation.

NOTE: This router focuses on DATA ACCESS. The /content router provides
CONSUMER-FRIENDLY endpoints (feed, trending, search, stats) for front-end
display. Both read the Article table but serve different purposes.
"""

from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any, cast

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import ColumnElement, and_, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.auth import get_current_user
from app.core.authz import not_deleted_articles, not_low_quality_articles, require_domain_owner
from app.db.base import get_db
from app.models.article import Article
from app.models.source import Source
from app.models.top20_snapshot import Top20Snapshot
from app.models.user import User
from app.schemas.article import (
    ArticleListResponse,
    ArticleResponse,
    Top20Item,
    Top20Response,
)

from ._display import (
    display_excerpt,
    display_published_at,
    display_title,
    policy_fields,
    time_fields,
)

if TYPE_CHECKING:
    from uuid import UUID

router = APIRouter(prefix="/articles", tags=["articles"])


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


def _article_to_response_dict(article: Article) -> "dict[str, Any]":
    """
    Convert ORM Article to dict including computed source_name field.

    Article.source is an ORM relationship that Pydantic's model_validate
    cannot directly access as a nested attribute. This helper extracts it.
    """
    # Build base dict from ORM attributes. Field names align with the ORM
    # column names (which equal the ArticleResponse schema aliases, e.g.
    # p1_raw_score). The old stage1_*/stage2_* names were renamed to p1_*/p2_*
    # and must be listed here or the scores silently drop to None.
    data = {
        field: getattr(article, field, None)
        for field in [
            "id", "source_id", "domain_id", "title", "url", "excerpt", "author",
            "word_count", "language", "reading_time_minutes",
            "is_paywalled", "is_deleted", "is_duplicate",
            "p1_relevance_score", "p1_relevance_confidence",
            "p1_timeliness_score", "p1_timeliness_confidence",
            "p1_importance_score", "p1_importance_confidence",
            "p1_raw_score", "p1_raw_confidence",
            "p2_reference_count", "p2_reference_quality",
            "p2_citation_score", "p2_cross_link_score",
            "p2_depth_score", "p2_uniqueness_score", "p2_relevance_score",
            "p2_raw_score", "p2_raw_confidence", "p2_reasoning", "score_date",
            "final_rank_score", "final_rank_confidence", "final_rank_percentile",
            "is_top20", "daily_rank", "hidden_by_feedback",
            "human_relevance_score", "human_quality_score",
            "human_feedback_notes", "human_reviewed_at",
            "published_at", "fetched_at", "created_at", "updated_at", "processing_status",
            "error_message", "duplicate_of",
        ]
    }
    # Extract source_name from loaded relationship
    if hasattr(article, "source") and article.source is not None:
        data["source_name"] = getattr(article.source, "name", None)
    # 发布日期缺失时回退到"收录时间"并打标记（见 _display.display_published_at）
    data.update(time_fields(article))
    # 有中文译文时，标题与摘要用译文（原文保留在 title/excerpt 里）
    data["title"] = display_title(article)
    data["excerpt"] = display_excerpt(article)
    data["title_original"] = getattr(article, "title", None)
    data["translated"] = bool(getattr(article, "title_zh", None))
    # 政策文件的结构化字段（机构/地区/文号/文种/生效日期）
    data.update(policy_fields(article))
    return data




def _user_article_scope(user_id: "str | UUID") -> ColumnElement[bool]:
    """Return a filter confining articles to those owned by the given user.

    user_id 运行时是 UUID（``User.id`` 为 PG_UUID(as_uuid=True)），兼容
    contract 测试直接传 str 的用法，故标为 ``str | UUID``。
    """
    return Article.source_id.in_(
        select(Source.id).where(Source.user_id == user_id)
    )
async def _read_top20_snapshot(
    session: AsyncSession,
    user: User,
    domain_id: int | None,
    score_date: date,
    domain_name: str | None,
) -> Top20Response | None:
    query = (
        select(Top20Snapshot)
        .join(Article, Article.id == Top20Snapshot.article_id)
        .options(selectinload(Top20Snapshot.article).selectinload(Article.source))
        .where(
            Top20Snapshot.score_date == score_date,
            _user_article_scope(user.id),
            not_low_quality_articles(),
            not_low_quality_articles(),
        not_deleted_articles(),
            Article.hidden_by_feedback.is_not(True),
        )
        .order_by(Top20Snapshot.daily_rank)
    )
    if domain_id is not None:
        query = query.where(Top20Snapshot.domain_id == domain_id)
    snapshots = list((await session.execute(query)).scalars().all())
    if not snapshots:
        return None

    items = []
    for snapshot in snapshots:
        article = snapshot.article
        published_at, estimated = display_published_at(article)
        items.append(
            Top20Item(
                rank=snapshot.daily_rank,
                article_id=article.id,
                title=display_title(article),
                title_original=article.title,
                translated=bool(article.title_zh),
                url=article.url,
                source_name=article.source.name if article.source else "Unknown",
                published_at=published_at,
                published_at_estimated=estimated,
                final_score=round(snapshot.final_score, 4),
                percentile=round(article.final_rank_percentile or 0, 2),
                excerpt=display_excerpt(article),
                reasoning=article.p2_reasoning,
                **policy_fields(article),
            )
        )
    return Top20Response(
        domain_id=domain_id,
        domain_name=domain_name or "All Domains",
        score_date=score_date,
        items=items,
        total_articles=len(items),
        generated_at=max(snapshot.generated_at for snapshot in snapshots),
    )


async def get_article_or_404(
    article_id: int,
    session: AsyncSession,
    user_id: "str | UUID | None" = None,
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
    query = (
        select(Article)
        .options(selectinload(Article.source), selectinload(Article.domain))
        .where(Article.id == article_id)
    )
    if user_id is not None:
        query = query.where(_user_article_scope(user_id))
    result = await session.execute(query)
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
    current_user: User = Depends(get_current_user),
) -> ArticleListResponse:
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
    query = query.where(_user_article_scope(current_user.id))
    # Articles hidden by negative feedback must not resurface in listings.
    query = query.where(Article.hidden_by_feedback.is_not(True))
    # Soft-deleted articles must not resurface either (see authz.not_deleted_articles).
    query = query.where(not_low_quality_articles())
    query = query.where(not_deleted_articles())

    if domain_id is not None:
        query = query.where(Article.domain_id == domain_id)
    if source_id is not None:
        query = query.where(Article.source_id == source_id)
    if is_top20 is not None:
        # Read the flag the Top20 task actually writes. The old code
        # translated the filter into a percentile range and ignored the
        # requested value, so is_top20=true and is_top20=false returned the
        # same rows.
        query = query.where(Article.is_top20 == is_top20)
    if score_date:
        # Filter by the scoring day (the day the article was ranked), not by
        # the fetch time.
        query = query.where(Article.score_date == score_date)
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
        items=[ArticleResponse.model_validate(_article_to_response_dict(a)) for a in articles],
        total=total,
        page=page,
        page_size=limit,
        pages=pages,
    )


@router.get("/top20", response_model=Top20Response)
async def get_global_top20(
    domain_id: int | None = Query(None, description="Optional domain ID filter"),
    score_date: date | None = Query(None, description="Score calculation date"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Top20Response:
    """
    Get Top20 ranked articles (global or by domain).
    - Without domain_id: returns top 20 across all domains
    - With domain_id: returns top 20 for that specific domain

    Args:
        domain_id: Optional domain ID filter
        score_date: Optional date for scores (defaults to all dates)
        session: Database session

    Returns:
        Top20 articles list
    """
    domain = None
    if domain_id is not None:
        # Ownership check: without it any authenticated user could read another
        # tenant's domain name (and, via the count query below, their article
        # volume). require_domain_owner 404s for domains the caller does not own.
        domain = await require_domain_owner(domain_id, session, current_user, readonly=True)

    if score_date:
        snapshot = await _read_top20_snapshot(
            session,
            current_user,
            domain_id,
            score_date,
            domain.name if domain else None,
        )
        if snapshot is not None:
            return snapshot

    # Set date filter (optional): the scoring day, not the fetch time.
    date_condition: ColumnElement[bool]
    if score_date:
        # 与生成端对齐: Top20 入选窗口是滚动 7 天(scoring_tasks.
        # TOP20_ROLLING_WINDOW_DAYS)。这里若严格 ==当天, 榜单会只剩"今天
        # 首评"的少数文章 —— 生成 20 篇、页面只见 6 篇的口径错位即此。
        # FastAPI 已把查询串解析为 date 对象; 容错字符串形式
        if isinstance(score_date, str):
            try:
                target_day = date.fromisoformat(score_date)
            except ValueError:
                target_day = None
        else:
            target_day = score_date
        if target_day is not None:
            from app.tasks.scoring_tasks import TOP20_ROLLING_WINDOW_DAYS

            date_condition = Article.score_date >= target_day - timedelta(
                days=TOP20_ROLLING_WINDOW_DAYS
            )
        else:
            date_condition = Article.score_date == score_date
    else:
        # 空日期条件：运行时仍是字面量 True（cast 恒等），SQLAlchemy 会把
        # True 编译为恒真条件，与原行为一致；cast 仅为让 and_() 的类型通过。
        date_condition = cast("ColumnElement[bool]", True)

    # Build base conditions
    base_conditions = [
        Article.final_rank_score.is_not(None),
        Article.hidden_by_feedback.is_not(True),
        not_low_quality_articles(),
        not_deleted_articles(),
        date_condition,
        Article.is_duplicate.is_not(True),
    ]
    if domain_id is not None:
        base_conditions.append(Article.domain_id == domain_id)

    # 全局榜按最终分排序；daily_rank 只在各自领域内有意义。
    query = (
        select(Article)
        .options(selectinload(Article.source))
        .where(
            and_(
                *base_conditions,
                Article.is_top20.is_(True),
            )
        )
        .order_by(desc(Article.final_rank_score), desc(Article.id))
        .limit(20)
    )
    query = query.where(_user_article_scope(current_user.id))

    result = await session.execute(query)
    articles = result.scalars().all()

    # Get total count — must use the same user scope as the item query,
    # otherwise the count discloses another tenant's article volume.
    # total_articles 口径与单域版 (GET /articles/top20/{domain_id}) 一致：
    # 统计参与排名的文章总量，**不含** is_top20 条件 —— 否则全局版的 total
    # 恒等于榜单条目数 (≤20)，与单域版口径矛盾。
    count_result = await session.execute(
        select(func.count())
        .select_from(Article)
        .where(and_(*base_conditions))
        .where(_user_article_scope(current_user.id))
    )
    total_articles = count_result.scalar() or 0

    items = [
        Top20Item(
            rank=idx + 1,
            article_id=article.id,
            title=display_title(article),
            title_original=getattr(article, 'title', None),
            translated=bool(getattr(article, 'title_zh', None)),
            url=article.url,
            source_name=article.source.name if article.source else "Unknown",
            published_at=article.published_at,
            final_score=round(article.final_rank_score or 0, 4),
            percentile=round(article.final_rank_percentile or 0, 2),
            excerpt=display_excerpt(article),
            reasoning=article.p2_reasoning,
            **policy_fields(article),
        )
        for idx, article in enumerate(articles)
    ]

    return Top20Response(
        domain_id=domain_id,
        domain_name=domain.name if domain else "All Domains",
        score_date=score_date or date.today(),
        items=items,
        total_articles=total_articles,
        generated_at=datetime.now(UTC),
    )


@router.get("/top20/{domain_id}", response_model=Top20Response)
async def get_top20(
    domain_id: int,
    score_date: date | None = Query(None, description="Score calculation date"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Top20Response:
    """
    Get Top20 ranked articles for a domain.

    Args:
        domain_id: Domain ID
        score_date: Optional date for scores (defaults to today)
        session: Database session

    Returns:
        Top20 articles list
    """
    # Verify the caller owns this domain before revealing anything about it.
    domain = await require_domain_owner(domain_id, session, current_user, readonly=True)

    if score_date:
        snapshot = await _read_top20_snapshot(
            session,
            current_user,
            domain_id,
            score_date,
            domain.name if domain else None,
        )
        if snapshot is not None:
            return snapshot

    # Set date filter (optional): the scoring day, not the fetch time.
    date_condition: ColumnElement[bool]
    if score_date:
        # 与生成端对齐: Top20 入选窗口是滚动 7 天(scoring_tasks.
        # TOP20_ROLLING_WINDOW_DAYS)。这里若严格 ==当天, 榜单会只剩"今天
        # 首评"的少数文章 —— 生成 20 篇、页面只见 6 篇的口径错位即此。
        # FastAPI 已把查询串解析为 date 对象; 容错字符串形式
        if isinstance(score_date, str):
            try:
                target_day = date.fromisoformat(score_date)
            except ValueError:
                target_day = None
        else:
            target_day = score_date
        if target_day is not None:
            from app.tasks.scoring_tasks import TOP20_ROLLING_WINDOW_DAYS

            date_condition = Article.score_date >= target_day - timedelta(
                days=TOP20_ROLLING_WINDOW_DAYS
            )
        else:
            date_condition = Article.score_date == score_date
    else:
        # No date filter - the current Top20 set of the domain.
        # 运行时仍是字面量 True（cast 恒等），SQLAlchemy 照旧编译为恒真条件。
        date_condition = cast("ColumnElement[bool]", True)

    # The Top20 set the scoring task actually produced. The old code
    # recomputed "top 20 by final_rank_score" here, which is a different
    # thing than the daily Top20 the user sees elsewhere in the product.
    query = (
        select(Article)
        .options(selectinload(Article.source))
        .where(
            and_(
                Article.domain_id == domain_id,
                Article.is_top20.is_(True),
                Article.final_rank_score.is_not(None),
                Article.hidden_by_feedback.is_not(True),
                not_low_quality_articles(),
            not_low_quality_articles(),
        not_deleted_articles(),
                date_condition,
                Article.is_duplicate.is_not(True),
            )
        )
        .order_by(func.coalesce(Article.daily_rank, 9999).asc(), desc(Article.final_rank_score))
        .limit(20)
    )
    query = query.where(_user_article_scope(current_user.id))

    result = await session.execute(query)
    articles = result.scalars().all()

    # Get total scored articles for this domain/date — same user scope as the
    # item query, otherwise the count discloses another tenant's volume.
    count_result = await session.execute(
        select(func.count())
        .select_from(Article)
        .where(
            and_(
                Article.domain_id == domain_id,
                Article.final_rank_score.is_not(None),
                Article.hidden_by_feedback.is_not(True),
                not_low_quality_articles(),
            not_low_quality_articles(),
        not_deleted_articles(),
                Article.is_duplicate.is_not(True),
                date_condition,
            )
        )
        .where(_user_article_scope(current_user.id))
    )
    total_articles = count_result.scalar() or 0

    # Create Top20 items
    items = [
        Top20Item(
            rank=idx + 1,
            article_id=article.id,
            title=display_title(article),
            title_original=getattr(article, 'title', None),
            translated=bool(getattr(article, 'title_zh', None)),
            url=article.url,
            source_name=article.source.name if article.source else "Unknown",
            published_at=display_published_at(article)[0],
            published_at_estimated=display_published_at(article)[1],
            final_score=round(article.final_rank_score or 0, 4),
            percentile=round(article.final_rank_percentile or 0, 2),
            excerpt=display_excerpt(article),
            reasoning=article.p2_reasoning,
            **policy_fields(article),
        )
        for idx, article in enumerate(articles)
    ]

    return Top20Response(
        domain_id=domain_id,
        domain_name=domain.name,
        score_date=score_date or date.today(),
        items=items,
        total_articles=total_articles,
        generated_at=datetime.now(UTC),
    )


@router.get("/daily/{date_str}", response_model=ArticleListResponse)
async def get_daily_articles(
    date_str: str,
    domain_id: int | None = Query(None, description="Filter by domain ID"),
    skip: int = Query(0, ge=0, description="Number of items to skip"),
    limit: int = Query(100, ge=1, le=100, description="Number of items to return"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ArticleListResponse:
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
        and_(
            Article.fetched_at >= query_date,
            Article.fetched_at < next_date,
            Article.hidden_by_feedback.is_not(True),
            not_low_quality_articles(),
            not_low_quality_articles(),
        not_deleted_articles(),
        )
    )
    query = query.where(_user_article_scope(current_user.id))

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
        items=[ArticleResponse.model_validate(_article_to_response_dict(a)) for a in articles],
        total=total,
        page=page,
        page_size=limit,
        pages=pages,
    )


@router.get("/search")
async def search_articles(
    q: str = Query(..., min_length=1, description="Search query"),
    domain_id: int | None = Query(None, description="Optional domain filter"),
    language: str | None = Query(None, description="Filter by language"),
    skip: int = Query(0, ge=0, description="Number of items to skip"),
    limit: int = Query(20, ge=1, le=100, description="Number of items to return"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> "dict[str, Any]":
    """
    Search articles by title, excerpt, or content.

    Uses case-insensitive ILIKE matching across title, excerpt, and content fields.
    Results are sorted by final_rank_score descending.

    Args:
        q: Search query string
        domain_id: Optional domain ID filter
        language: Optional language filter
        skip: Pagination offset
        limit: Maximum results

    Returns:
        Paginated search results
    """
    # Build search conditions
    search_pattern = f"%{_escape_like(q)}%"
    conditions = [
        Article.is_duplicate.is_not(True),
        Article.hidden_by_feedback.is_not(True),
        not_low_quality_articles(),
        not_deleted_articles(),
    ]

    # Search across title, excerpt, and content — plus the Chinese
    # translation. The feed shows the translated title, so a user looking for
    # "芯片设计" must find the article whose English title is
    # "How AI Will Change Chip Design".
    search_filter = (
        Article.title.ilike(search_pattern, escape="\\")
        | Article.excerpt.ilike(search_pattern, escape="\\")
        | Article.content.ilike(search_pattern, escape="\\")
        | Article.title_zh.ilike(search_pattern, escape="\\")
        | Article.excerpt_zh.ilike(search_pattern, escape="\\")
    )
    conditions.append(search_filter)

    if domain_id is not None:
        conditions.append(Article.domain_id == domain_id)
    if language:
        conditions.append(Article.language == language)

    # Build query
    query = (
        select(Article)
        .options(selectinload(Article.source), selectinload(Article.domain))
        .where(and_(*conditions))
        .order_by(Article.final_rank_score.desc().nullslast())
    )
    query = query.where(_user_article_scope(current_user.id))

    # Get total count
    count_result = await session.execute(
        select(func.count()).select_from(query.subquery())
    )
    total = count_result.scalar() or 0

    # Apply pagination
    query = query.offset(skip).limit(limit)
    result = await session.execute(query)
    articles = result.scalars().all()

    return {
        "query": q,
        "total": total,
        "skip": skip,
        "limit": limit,
        "items": [
            ArticleResponse.model_validate(_article_to_response_dict(a))
            for a in articles
        ],
    }


@router.get("/{article_id}", response_model=ArticleResponse)
async def get_article(
    article_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ArticleResponse:
    """
    Get article details by ID.

    Args:
        article_id: Article ID
        session: Database session

    Returns:
        Article details
    """
    article = await get_article_or_404(article_id, session, user_id=current_user.id)
    return ArticleResponse.model_validate(_article_to_response_dict(article))
