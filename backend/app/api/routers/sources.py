"""
Source management API router.

Provides endpoints for CRUD operations on information sources,
triggering fetch/evaluation tasks, and retrieving source statistics.
"""

import logging
from datetime import UTC, timedelta
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user
from app.core.authz import require_domain_owner, require_source_owner, require_write_access
from app.core.task_broker import broker_delay
from app.db.base import get_db
from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source
from app.models.user import User
from app.schemas.source import (
    EvaluationTriggerResponse,
    FetchTriggerResponse,
    SourceCreate,
    SourceListResponse,
    SourceResponse,
    SourceStatsResponse,
    SourceUpdate,
)
from app.utils.timeutils import utcnow_naive

if TYPE_CHECKING:
    from uuid import UUID

router = APIRouter(prefix="/sources", tags=["sources"])

logger = logging.getLogger(__name__)


async def get_source_or_404(
    source_id: int,
    session: AsyncSession,
    user_id: "str | UUID | None" = None,
) -> Source:
    """
    Get source by ID or raise 404.

    Args:
        source_id: Source ID
        session: Database session

    Returns:
        Source instance

    Raises:
        HTTPException: If source not found
    """
    query = select(Source).where(Source.id == source_id)
    if user_id is not None:
        query = query.where(Source.user_id == user_id)
    result = await session.execute(query)
    source = result.scalar_one_or_none()
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Source with id {source_id} not found",
        )
    return source


@router.get("/", response_model=SourceListResponse)
async def list_sources(
    domain_id: int | None = Query(None, description="Filter by domain ID"),
    status: str | None = Query(None, description="Filter by status"),
    source_type: str | None = Query(None, description="Filter by source type"),
    is_active: bool | None = Query(None, description="Filter by active status"),
    q: str | None = Query(None, max_length=200, description="Search name or URL"),
    skip: int = Query(0, ge=0, description="Number of items to skip"),
    limit: int = Query(100, ge=1, le=100, description="Number of items to return"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SourceListResponse:
    """
    Get list of sources with optional filtering.

    Args:
        domain_id: Optional domain filter
        status: Optional status filter
        source_type: Optional source type filter
        is_active: Optional active status filter
        skip: Number of items to skip
        limit: Number of items to return
        session: Database session

    Returns:
        Paginated list of sources
    """
    # demo 可见信源配置，但文章内容仍由 authz 按所有者严格隔离。
    from app.core.authz import is_readonly_viewer

    if is_readonly_viewer(current_user):
        query = select(Source)
    else:
        query = select(Source).where(Source.user_id == current_user.id)

    if domain_id is not None:
        query = query.where(Source.domain_id == domain_id)
    if status:
        query = query.where(Source.status == status)
    if source_type:
        query = query.where(Source.source_type == source_type)
    if is_active is not None:
        query = query.where(Source.is_active == is_active)
    if q and q.strip():
        escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        query = query.where(
            or_(
                Source.name.ilike(pattern, escape="\\"),
                Source.url.ilike(pattern, escape="\\"),
            )
        )

    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await session.execute(count_query)
    total = total_result.scalar() or 0

    # Get paginated results
    query = query.order_by(Source.name).offset(skip).limit(limit)
    result = await session.execute(query)
    sources = result.scalars().all()

    page = skip // limit + 1
    pages = (total + limit - 1) // limit

    return SourceListResponse(
        items=[SourceResponse.model_validate(source) for source in sources],
        total=total,
        page=page,
        page_size=limit,
        pages=pages,
    )


@router.post("/", response_model=SourceResponse, status_code=status.HTTP_201_CREATED)
async def create_source(
    source: SourceCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SourceResponse:
    """
    Add a new information source.

    Args:
        source: Source creation data
        session: Database session

    Returns:
        Created source
    """
    require_write_access(current_user)
    # Verify domain exists AND belongs to the current user.
    # (SourceUpdate does not allow changing domain_id, so only the create
    # path needs this check.)
    await require_domain_owner(source.domain_id, session, current_user)

    # Check for duplicate URL
    existing = await session.execute(
        select(Source).where(
            Source.url == source.url,
            Source.user_id == current_user.id,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Source with URL '{source.url}' already exists",
        )

    new_source = Source(**source.model_dump(), user_id=current_user.id)
    session.add(new_source)
    try:
        await session.commit()
    except IntegrityError as exc:
        # 并发创建踩 URL 唯一约束: 预检查询与插入之间可能有别人抢先登记
        # 同一 URL。回滚后返回与预检一致的 409 文案，而不是 500。
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Source with URL '{source.url}' already exists",
        ) from exc
    await session.refresh(new_source)

    return SourceResponse.model_validate(new_source)


@router.get("/{source_id}", response_model=SourceResponse)
async def get_source(
    source_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SourceResponse:
    """
    Get source details by ID.

    Args:
        source_id: Source ID
        session: Database session

    Returns:
        Source details
    """
    source = await require_source_owner(source_id, session, current_user, readonly=True)
    return SourceResponse.model_validate(source)


@router.put("/{source_id}", response_model=SourceResponse)
async def update_source(
    source_id: int,
    source: SourceUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SourceResponse:
    """
    Update source information.

    Args:
        source_id: Source ID
        source: Update data
        session: Database session

    Returns:
        Updated source
    """
    require_write_access(current_user)
    db_source = await get_source_or_404(source_id, session, user_id=current_user.id)

    # Check for duplicate URL if URL is being updated
    if source.url and source.url != db_source.url:
        existing = await session.execute(
            select(Source).where(
            Source.url == source.url,
            Source.user_id == current_user.id,
        )
        )
        if existing.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Source with URL '{source.url}' already exists",
            )

    if source.domain_id is not None and source.domain_id != db_source.domain_id:
        await require_domain_owner(source.domain_id, session, current_user)

    update_data = source.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(db_source, field, value)

    try:
        await session.commit()
    except IntegrityError as exc:
        # 并发改 URL 踩唯一约束: 预检已排除"与自身相同"，这里是与其他源
        # 撞 URL 的竞态分支，回滚后返回与预检一致的 409 文案。
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Source with URL '{source.url}' already exists",
        ) from exc
    await session.refresh(db_source)

    return SourceResponse.model_validate(db_source)


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_source(
    source_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    """
    Delete a source.

    Args:
        source_id: Source ID
        session: Database session
    """
    require_write_access(current_user)
    db_source = await get_source_or_404(source_id, session, user_id=current_user.id)

    # Check if source has articles
    # COUNT(*) 恒返回一行非空整数，``or 0`` 仅用于类型收窄（与文件内既有
    # count 写法一致），对正常返回值无影响。
    articles_count = await session.execute(
        select(func.count()).select_from(Article).where(Article.source_id == source_id)
    )
    if (articles_count.scalar() or 0) > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete source with associated articles. "
            "Please remove articles first.",
        )

    await session.delete(db_source)
    await session.commit()


@router.post("/{source_id}/fetch", response_model=FetchTriggerResponse)
async def trigger_fetch(
    source_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> FetchTriggerResponse:
    """
    Manually trigger content fetch for a source, then auto-trigger scoring.

    After fetch completes, automatically triggers the full scoring workflow
    (Stage1→Stage2→Aggregate→Top20) for the source's domain.

    Args:
        source_id: Source ID
        session: Database session

    Returns:
        Fetch task trigger response
    """
    require_write_access(current_user)
    source = await get_source_or_404(source_id, session, user_id=current_user.id)

    if not source.is_healthy():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot fetch from unhealthy source",
        )

    # Import here to avoid circular dependency
    from datetime import datetime

    from app.tasks.fetch_tasks import fetch_source_task as trigger_fetch_task
    from app.tasks.scoring_tasks import daily_scoring_workflow

    # Step 1: Trigger fetch
    task_result = broker_delay(trigger_fetch_task, source_id)

    from sqlalchemy import select


    # Step 2: Get domain info for scoring trigger
    domain_result = await session.execute(
        select(Domain).where(Domain.id == source.domain_id)
    )
    domain = domain_result.scalar_one_or_none()
    domain_name = domain.name if domain else "unknown"
    score_date = datetime.now(UTC).strftime("%Y-%m-%d")

    # Step 3: Auto-trigger scoring workflow for this source's domain.
    # Best-effort: the fetch task is already queued, so a broker hiccup here
    # must not turn the whole request into a 500. The response must not claim
    # that scoring was triggered when it was not.
    scoring_triggered = True
    try:
        broker_delay(
            daily_scoring_workflow,
            domain_id=source.domain_id,
            date=score_date,
        )
    except Exception as scoring_exc:  # noqa: BLE001 - broker failure is expected
        scoring_triggered = False
        logger.warning(
            "Scoring auto-trigger failed for domain %s after fetch: %s",
            source.domain_id,
            scoring_exc,
        )

    return FetchTriggerResponse(
        task_id=str(task_result.id),
        source_id=source_id,
        status="triggered",
        message=(
            f"Content fetch triggered for source '{source.name}'; "
            + (
                f"scoring auto-triggered for domain '{domain_name}'"
                if scoring_triggered
                else f"scoring could NOT be queued for domain '{domain_name}'"
            )
        ),
    )


@router.post("/{source_id}/evaluate", response_model=EvaluationTriggerResponse)
async def trigger_evaluation(
    source_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> EvaluationTriggerResponse:
    """
    Trigger quality evaluation for a source.

    Args:
        source_id: Source ID
        session: Database session

    Returns:
        Evaluation task trigger response
    """
    require_write_access(current_user)
    source = await get_source_or_404(source_id, session, user_id=current_user.id)

    # Import here to avoid circular dependency
    from app.tasks.scoring_tasks import score_stage1_task as trigger_evaluation_task

    # Trigger async evaluation task for the source's domain
    task_result = broker_delay(trigger_evaluation_task, source.domain_id)

    # Estimate time based on article count
    articles_result = await session.execute(
        select(func.count()).select_from(Article).where(Article.source_id == source_id)
    )
    article_count = articles_result.scalar() or 0
    estimated_time = max(30, article_count * 2)  # Rough estimate: 2 seconds per article

    return EvaluationTriggerResponse(
        task_id=str(task_result.id),
        source_id=source_id,
        status="triggered",
        message=f"Quality evaluation triggered for source '{source.name}'",
        estimated_time_seconds=estimated_time,
    )


@router.get("/{source_id}/stats", response_model=SourceStatsResponse)
async def get_source_stats(
    source_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SourceStatsResponse:
    """
    Get statistics for a source.

    Args:
        source_id: Source ID
        session: Database session

    Returns:
        Source statistics
    """
    source = await get_source_or_404(source_id, session, user_id=current_user.id)

    # Get total articles
    total_articles_result = await session.execute(
        select(func.count()).select_from(Article).where(Article.source_id == source_id)
    )
    total_articles = total_articles_result.scalar() or 0

    # Get articles in last 7 days
    week_ago = utcnow_naive() - timedelta(days=7)
    recent_articles_result = await session.execute(
        select(func.count())
        .select_from(Article)
        .where(
            and_(
                Article.source_id == source_id,
                Article.fetched_at >= week_ago,
            )
        )
    )
    articles_last_7d = recent_articles_result.scalar() or 0

    # Get average relevance score
    avg_relevance_result = await session.execute(
        select(func.avg(Article.p1_relevance_score)).where(
            and_(
                Article.source_id == source_id,
                Article.p1_relevance_score.is_not(None),
            )
        )
    )
    avg_relevance_score = avg_relevance_result.scalar()

    # Get Top20 article count
    top20_result = await session.execute(
        select(func.count())
        .select_from(Article)
        .where(
            and_(
                Article.source_id == source_id,
                Article.final_rank_percentile >= 95,
            )
        )
    )
    top20_count = top20_result.scalar() or 0

    return SourceStatsResponse(
        source_id=source_id,
        source_name=source.name,
        total_articles=total_articles,
        articles_last_7d=articles_last_7d,
        avg_relevance_score=round(avg_relevance_score, 2) if avg_relevance_score else None,
        top20_count=top20_count,
    )
