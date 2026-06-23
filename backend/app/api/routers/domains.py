"""
Domain management API router.

Provides endpoints for CRUD operations on domains,
triggering discovery tasks, and retrieving domain statistics.
"""

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import get_db
from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source
from app.schemas.domain import (
    DiscoveryTriggerResponse,
    DomainCreate,
    DomainListResponse,
    DomainResponse,
    DomainStatsResponse,
    DomainUpdate,
)
from app.tasks.discovery_tasks import discover_sources_task as trigger_discovery_task

router = APIRouter(prefix="/domains", tags=["domains"])


async def get_domain_or_404(
    domain_id: int,
    session: AsyncSession,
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
    result = await session.execute(select(Domain).where(Domain.id == domain_id))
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
    status_filter: str | None = Query(
        None, description="Filter by status"
    ),
    session: AsyncSession = Depends(get_db),
):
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
    query = select(Domain)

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
):
    """
    Create a new domain.

    Args:
        domain: Domain creation data
        session: Database session

    Returns:
        Created domain
    """
    # Check for duplicate name
    existing = await session.execute(
        select(Domain).where(Domain.name == domain.name)
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Domain with name '{domain.name}' already exists",
        )

    new_domain = Domain(**domain.model_dump())
    session.add(new_domain)
    await session.commit()
    await session.refresh(new_domain)

    return DomainResponse.model_validate(new_domain)


@router.get("/{domain_id}", response_model=DomainResponse)
async def get_domain(
    domain_id: int,
    session: AsyncSession = Depends(get_db),
):
    """
    Get domain details by ID.

    Args:
        domain_id: Domain ID
        session: Database session

    Returns:
        Domain details
    """
    domain = await get_domain_or_404(domain_id, session)
    return DomainResponse.model_validate(domain)


@router.put("/{domain_id}", response_model=DomainResponse)
async def update_domain(
    domain_id: int,
    domain: DomainUpdate,
    session: AsyncSession = Depends(get_db),
):
    """
    Update domain information.

    Args:
        domain_id: Domain ID
        domain: Update data
        session: Database session

    Returns:
        Updated domain
    """
    db_domain = await get_domain_or_404(domain_id, session)

    # Check for duplicate name if name is being updated
    if domain.name and domain.name != db_domain.name:
        existing = await session.execute(
            select(Domain).where(Domain.name == domain.name)
        )
        if existing.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Domain with name '{domain.name}' already exists",
            )

    # Update fields
    update_data = domain.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(db_domain, field, value)

    await session.commit()
    await session.refresh(db_domain)

    return DomainResponse.model_validate(db_domain)


@router.delete("/{domain_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_domain(
    domain_id: int,
    session: AsyncSession = Depends(get_db),
):
    """
    Delete a domain.

    Args:
        domain_id: Domain ID
        session: Database session
    """
    db_domain = await get_domain_or_404(domain_id, session)

    # Check if domain has sources
    sources_count = await session.execute(
        select(func.count()).select_from(Source).where(Source.domain_id == domain_id)
    )
    if sources_count.scalar() > 0:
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
):
    """
    Trigger source discovery for a domain.

    Args:
        domain_id: Domain ID
        session: Database session

    Returns:
        Discovery task trigger response
    """
    domain = await get_domain_or_404(domain_id, session)

    if not domain.is_active():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot trigger discovery for inactive domain",
        )

    # Trigger async discovery task
    task_result = await trigger_discovery_task.delay(domain_id)

    return DiscoveryTriggerResponse(
        task_id=str(task_result.id),
        domain_id=domain_id,
        status="triggered",
        message=f"Source discovery triggered for domain '{domain.name}'",
    )


@router.get("/{domain_id}/stats", response_model=DomainStatsResponse)
async def get_domain_stats(
    domain_id: int,
    session: AsyncSession = Depends(get_db),
):
    """
    Get statistics for a domain.

    Args:
        domain_id: Domain ID
        session: Database session

    Returns:
        Domain statistics
    """
    domain = await get_domain_or_404(domain_id, session)

    # Get source statistics
    total_sources_result = await session.execute(
        select(func.count()).select_from(Source).where(Source.domain_id == domain_id)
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
    yesterday = datetime.utcnow() - timedelta(days=1)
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
