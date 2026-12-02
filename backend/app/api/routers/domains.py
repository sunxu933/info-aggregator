"""
Domain management API router.

Provides endpoints for CRUD operations on domains,
triggering discovery tasks, and retrieving domain statistics.
"""

import logging
from datetime import UTC, timedelta
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

from app.core.auth import get_current_user
from app.core.authz import require_domain_owner, require_write_access
from app.core.config import settings
from app.core.rate_limit import limiter
from app.core.task_broker import broker_delay
from app.db.base import get_db
from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source
from app.models.user import User
from app.schemas.domain import (
    DiscoveryTriggerResponse,
    DomainCreate,
    DomainFetchTriggerResponse,
    DomainListResponse,
    DomainResponse,
    DomainStatsResponse,
    DomainUpdate,
    KeywordSuggestionRequest,
    KeywordSuggestionResponse,
)
from app.services.keyword_suggester import suggest_keywords
from app.tasks.discovery_tasks import discover_sources_task as trigger_discovery_task
from app.utils.timeutils import utcnow_naive

if TYPE_CHECKING:
    from uuid import UUID

router = APIRouter(prefix="/domains", tags=["domains"])


async def get_domain_or_404(
    domain_id: int,
    session: AsyncSession,
    user_id: "str | UUID | None" = None,
) -> Domain:
    """
    Get domain by ID or raise 404.

    Args:
        domain_id: Domain ID
        session: Database session

    Returns:
        Domain instance

    Raises:
        HTTPException: If domain not found
    """
    query = select(Domain).where(Domain.id == domain_id)
    if user_id is not None:
        query = query.where(Domain.user_id == user_id)
    result = await session.execute(query)
    domain = result.scalar_one_or_none()
    if domain is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Domain with id {domain_id} not found",
        )
    return domain


@router.get("/", response_model=DomainListResponse)
async def list_domains(
    skip: int = Query(0, ge=0, description="Number of items to skip"),
    limit: int = Query(100, ge=1, le=100, description="Number of items to return"),
    # alias="status": 前端发的是 ?status=active —— 旧参数名 status_filter
    # 从未匹配到查询串, 过滤形同虚设 (与当年 date/score_date 漂移同款问题)
    status_filter: str | None = Query(
        None, alias="status", description="Filter by status"
    ),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DomainListResponse:
    """
    Get list of domains.

    Args:
        skip: Number of items to skip
        limit: Number of items to return
        status_filter: Optional status filter
        session: Database session

    Returns:
        Paginated list of domains
    """
    # demo 可见领域配置，但文章内容仍由 authz 按所有者严格隔离。
    # 所有写端点保持 owner-only。
    from app.core.authz import is_readonly_viewer

    if is_readonly_viewer(current_user):
        query = select(Domain)
    else:
        query = select(Domain).where(Domain.user_id == current_user.id)

    if status_filter:
        query = query.where(Domain.status == status_filter)

    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await session.execute(count_query)
    total = total_result.scalar() or 0

    # Get paginated results
    query = query.order_by(Domain.name).offset(skip).limit(limit)
    result = await session.execute(query)
    domains = result.scalars().all()

    page = skip // limit + 1
    pages = (total + limit - 1) // limit

    return DomainListResponse(
        items=[DomainResponse.model_validate(domain) for domain in domains],
        total=total,
        page=page,
        page_size=limit,
        pages=pages,
    )


@router.post("/", response_model=DomainResponse, status_code=status.HTTP_201_CREATED)
async def create_domain(
    domain: DomainCreate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DomainResponse:
    """
    Create a new domain.

    Args:
        domain: Domain creation data
        session: Database session

    Returns:
        Created domain
    """
    require_write_access(current_user)
    # Check for duplicate name
    existing = await session.execute(
        select(Domain).where(
            Domain.name == domain.name,
            Domain.user_id == current_user.id,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Domain with name '{domain.name}' already exists",
        )

    new_domain = Domain(**domain.model_dump(), user_id=current_user.id)
    session.add(new_domain)
    try:
        await session.commit()
    except IntegrityError as exc:
        # 并发创建踩 domains.name 唯一约束: 预检查询与插入之间可能有别人
        # 抢先注册同名域。回滚后返回与预检一致的 409 文案，而不是 500。
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Domain with name '{domain.name}' already exists",
        ) from exc
    await session.refresh(new_domain)

    return DomainResponse.model_validate(new_domain)


@router.post("/suggest-keywords", response_model=KeywordSuggestionResponse)
@limiter.limit("5/minute")
async def suggest_domain_keywords(
    request: Request,
    payload: KeywordSuggestionRequest,
    current_user: User = Depends(get_current_user),
) -> KeywordSuggestionResponse:
    """
    Use LLM to suggest keywords for a domain based on its name and description.

    This endpoint does NOT require an existing domain record — it is intended to
    assist users while they are filling out the create-domain form.

    Args:
        payload: {name, description?, count?}

    Returns:
        {keywords: {term: weight, ...}, count, provider, model}

    Raises:
        400: Invalid request (empty name)
        502: LLM upstream error (API key missing, network failure, bad response)
    """
    require_write_access(current_user)
    try:
        keywords = await suggest_keywords(
            name=payload.name,
            description=payload.description,
            count=payload.count,
        )
    except ValueError as exc:
        # 输入校验失败（如 name 为空）
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except RuntimeError:
        # LLM 上游错误（API Key 缺失、网络异常、响应无法解析等）。
        # 完整异常（含堆栈）只进日志 —— 上游错误细节可能带出 API 端点、
        # SDK 内部路径等信息，不能放进对客户端的响应。
        logger.exception("AI 关键词生成失败")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="关键词生成失败，请稍后重试",
        )

    return KeywordSuggestionResponse(
        keywords=keywords,
        count=len(keywords),
        provider=settings.scoring_provider,
        model=settings.scoring_model or "default",
    )


@router.get("/{domain_id}", response_model=DomainResponse)
async def get_domain(
    domain_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DomainResponse:
    """
    Get domain details by ID.

    Args:
        domain_id: Domain ID
        session: Database session

    Returns:
        Domain details
    """
    domain = await require_domain_owner(domain_id, session, current_user, readonly=True)
    return DomainResponse.model_validate(domain)


@router.put("/{domain_id}", response_model=DomainResponse)
async def update_domain(
    domain_id: int,
    domain: DomainUpdate,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DomainResponse:
    """
    Update domain information.

    Args:
        domain_id: Domain ID
        domain: Update data
        session: Database session

    Returns:
        Updated domain
    """
    require_write_access(current_user)
    db_domain = await get_domain_or_404(domain_id, session, user_id=current_user.id)

    # Check for duplicate name if name is being updated
    if domain.name and domain.name != db_domain.name:
        existing = await session.execute(
            select(Domain).where(
            Domain.name == domain.name,
            Domain.user_id == current_user.id,
        )
        )
        if existing.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Domain with name '{domain.name}' already exists",
            )

    update_data = domain.model_dump(exclude_unset=True)
    semantic_changed = any(
        field in update_data and getattr(db_domain, field) != update_data[field]
        for field in ("name", "description", "keywords")
    )
    for field, value in update_data.items():
        setattr(db_domain, field, value)
    if semantic_changed:
        db_domain.embedding = None

    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Domain with name '{domain.name}' already exists",
        ) from exc
    await session.refresh(db_domain)

    if semantic_changed:
        try:
            from app.tasks.embedding_tasks import generate_domain_center_embedding

            broker_delay(generate_domain_center_embedding, db_domain.id)
        except Exception as exc:
            logger.warning(
                "Domain %s embedding was invalidated but rebuild could not be queued: %s",
                db_domain.id,
                exc,
            )

    return DomainResponse.model_validate(db_domain)


@router.delete("/{domain_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_domain(
    domain_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    """
    Delete a domain.

    Args:
        domain_id: Domain ID
        session: Database session
    """
    require_write_access(current_user)
    db_domain = await get_domain_or_404(domain_id, session, user_id=current_user.id)

    # Check if domain has sources
    # COUNT(*) 恒返回一行非空整数，``or 0`` 仅用于类型收窄（与 articles/sources
    # 路由的既有 count 写法一致），对正常返回值无影响。
    sources_count = await session.execute(
        select(func.count()).select_from(Source).where(Source.domain_id == domain_id)
    )
    if (sources_count.scalar() or 0) > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete domain with associated sources. "
            "Please remove or reassign sources first.",
        )

    await session.delete(db_domain)
    await session.commit()


@router.post("/{domain_id}/discover", response_model=DiscoveryTriggerResponse)
async def trigger_discovery(
    domain_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DiscoveryTriggerResponse:
    """
    Trigger source discovery for a domain.

    Args:
        domain_id: Domain ID
        session: Database session

    Returns:
        Discovery task trigger response
    """
    require_write_access(current_user)
    domain = await get_domain_or_404(domain_id, session, user_id=current_user.id)

    if not domain.is_active():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot trigger discovery for inactive domain",
        )

    # Trigger async discovery task
    task_result = broker_delay(trigger_discovery_task, domain_id)

    return DiscoveryTriggerResponse(
        task_id=str(task_result.id),
        domain_id=domain_id,
        status="triggered",
        message=f"Source discovery triggered for domain '{domain.name}'",
    )


@router.post("/{domain_id}/fetch", response_model=DomainFetchTriggerResponse)
async def trigger_domain_fetch(
    domain_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DomainFetchTriggerResponse:
    """
    Manually trigger the full end-to-end pipeline for a domain:

    1. **batch_fetch_task** — fetch all active sources in this domain
    2. **daily_scoring_workflow** — full 6-step chain:
       embedding x2 -> stage1 -> stage2 -> aggregate -> top20

    The two Celery tasks run in parallel; scoring may start before fetch
    completes (it will process whatever articles are already in DB).
    Source list page UI is expected to invalidate queries
    (['domain', id], ['top20', id], ['sources', id], ['articles', id])
    to refresh all tabs after this call.

    Args:
        domain_id: Domain ID
        session: Database session

    Returns:
        DomainFetchTriggerResponse with both task IDs.
    """
    require_write_access(current_user)
    domain = await get_domain_or_404(domain_id, session, user_id=current_user.id)

    if not domain.is_active():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot fetch from inactive domain",
        )

    # Import here to avoid circular dependency
    from datetime import datetime

    from app.tasks.fetch_tasks import batch_fetch_task
    from app.tasks.scoring_tasks import daily_scoring_workflow

    # Step 1: Trigger batch fetch for all active sources in this domain
    fetch_task = broker_delay(batch_fetch_task, domain_id=domain_id)

    # Step 2: Trigger full scoring workflow for this domain (today)
    score_date = datetime.now(UTC).strftime("%Y-%m-%d")
    score_task = broker_delay(
        daily_scoring_workflow,
        domain_id=domain_id,
        date=score_date,
    )

    return DomainFetchTriggerResponse(
        fetch_task_id=str(fetch_task.id),
        score_task_id=str(score_task.id),
        domain_id=domain_id,
        status="triggered",
        message=(
            f"Domain '{domain.name}': batch_fetch + daily_scoring_workflow triggered. "
            f"Fetch task {fetch_task.id}, scoring task {score_task.id}."
        ),
    )


@router.get("/{domain_id}/stats", response_model=DomainStatsResponse)
async def get_domain_stats(
    domain_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DomainStatsResponse:
    """
    Get statistics for a domain.

    Args:
        domain_id: Domain ID
        session: Database session

    Returns:
        Domain statistics
    """
    domain = await require_domain_owner(domain_id, session, current_user, readonly=True)

    # Get source statistics.
    # total_sources 只统计在用源 (is_active=True)，排除 quarantined/deleted 等
    # 非在用状态——否则信源发现阶段产出的 161 个 quarantined 候选会严重虚高，
    # 与领域页"信源数量"的语义 (实际可采集的有效信源) 不符。
    total_sources_result = await session.execute(
        select(func.count())
        .select_from(Source)
        .where(
            and_(
                Source.domain_id == domain_id,
                Source.is_active,
            )
        )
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

    # Get article statistics
    total_articles_result = await session.execute(
        select(func.count())
        .select_from(Article)
        .where(Article.domain_id == domain_id)
    )
    total_articles = total_articles_result.scalar() or 0

    # Get articles in last 24 hours
    yesterday = utcnow_naive() - timedelta(days=1)
    recent_articles_result = await session.execute(
        select(func.count())
        .select_from(Article)
        .where(
            and_(
                Article.domain_id == domain_id,
                Article.fetched_at >= yesterday,
            )
        )
    )
    articles_last_24h = recent_articles_result.scalar() or 0

    # Get average quality score
    avg_quality_result = await session.execute(
        select(func.avg(Source.quality_score)).where(
            and_(
                Source.domain_id == domain_id,
                Source.quality_score.is_not(None),
            )
        )
    )
    avg_quality_score = avg_quality_result.scalar()

    # Get last discovery and fetch times
    last_source_result = await session.execute(
        select(Source.created_at, Source.last_fetch_at)
        .where(Source.domain_id == domain_id)
        .order_by(Source.created_at.desc())
        .limit(1)
    )
    last_source = last_source_result.first()

    return DomainStatsResponse(
        domain_id=domain_id,
        domain_name=domain.name,
        total_sources=total_sources,
        active_sources=active_sources,
        total_articles=total_articles,
        articles_last_24h=articles_last_24h,
        avg_quality_score=round(avg_quality_score, 2) if avg_quality_score else None,
        last_discovery_at=last_source[0] if last_source else None,
        last_fetch_at=last_source[1] if last_source else None,
    )
