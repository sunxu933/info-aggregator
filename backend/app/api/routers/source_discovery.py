"""
API router for source discovery endpoints.

Provides endpoints for managing source discovery workflow:
- Triggering discovery for a domain
- Listing discovered sources
- Viewing discovery details
- Promoting discoveries to active sources
- Rejecting discoveries
"""

from typing import Any, cast

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import require_api_key
from app.core.task_broker import broker_delay
from app.db.base import get_db
from app.models.domain import Domain
from app.models.source_discovery import (
    DISCOVERY_METHODS,
    PROMOTE_MIN_CONFIDENCE,
    PROMOTE_MIN_QUALITY,
    PROMOTE_MIN_RELEVANCE,
    SourceDiscovery,
)
from app.tasks.discovery_tasks import discover_sources_task as discover_sources_for_domain

router = APIRouter(dependencies=[require_api_key])


@router.post("/discoveries/trigger/{domain_id}")
async def trigger_discovery(
    domain_id: int,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Trigger source discovery process for a domain.

    Args:
        domain_id: ID of the domain to discover sources for
        db: Database session

    Returns:
        Task information with estimated completion time

    Raises:
        HTTPException: If domain not found (404)
    """
    from app.models.domain import Domain

    # Check if domain exists
    domain_result = await db.execute(
        select(Domain).where(Domain.id == domain_id)
    )
    domain = domain_result.scalar_one_or_none()

    if not domain:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Domain with id {domain_id} not found"
        )

    if not domain.is_active():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Domain {domain_id} is not active"
        )

    # Trigger async discovery task
    task = broker_delay(discover_sources_for_domain, domain_id)

    return {
        "success": True,
        "message": f"Source discovery triggered for domain {domain.name}",
        "domain_id": domain_id,
        "domain_name": domain.name,
        "task_id": task.id,
        "estimated_time_seconds": 300,  # 5 minutes estimate
    }


@router.get("/discoveries")
async def list_discoveries(
    domain_id: int | None = Query(None, description="Filter by domain ID"),
    discovery_method: str | None = Query(None, description="Filter by discovery method"),
    is_validated: bool | None = Query(None, description="Filter by validation status"),
    is_promoted: bool | None = Query(None, description="Filter by promotion status"),
    min_confidence: float | None = Query(0.0, description="Minimum confidence score"),
    skip: int = Query(0, ge=0, description="Number of results to skip"),
    limit: int = Query(50, ge=1, le=100, description="Maximum number of results"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    List discovered sources with filtering and pagination.

    Args:
        domain_id: Optional domain filter
        discovery_method: Optional discovery method filter
        is_validated: Optional validation status filter
        is_promoted: Optional promotion status filter
        min_confidence: Minimum confidence threshold
        skip: Pagination offset
        limit: Maximum results to return
        db: Database session

    Returns:
        Paginated list of discoveries
    """
    query = select(SourceDiscovery).order_by(
        SourceDiscovery.confidence.desc(),
        SourceDiscovery.created_at.desc()
    )

    # Apply filters
    if domain_id is not None:
        query = query.where(SourceDiscovery.domain_id == domain_id)
    if discovery_method is not None:
        if discovery_method not in DISCOVERY_METHODS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid discovery method. Must be one of: {DISCOVERY_METHODS}"
            )
        query = query.where(SourceDiscovery.discovery_method == discovery_method)
    if is_validated is not None:
        query = query.where(SourceDiscovery.is_validated == is_validated)
    if is_promoted is not None:
        query = query.where(SourceDiscovery.is_promoted == is_promoted)
    # min_confidence 是带默认值 0.0 的可选 query 参数，FastAPI 校验后运行时
    # 恒为 float（不会是 None），cast 仅为类型收窄。
    if cast("float", min_confidence) > 0:
        query = query.where(SourceDiscovery.confidence >= min_confidence)

    # Get total count
    from sqlalchemy import func

    count_query = select(func.count()).select_from(query.subquery())
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    # Apply pagination
    query = query.offset(skip).limit(limit)
    result = await db.execute(query)
    discoveries = result.scalars().all()

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "items": [
            {
                "id": d.id,
                "domain_id": d.domain_id,
                "name": d.name,
                "url": d.url,
                "rss_url": d.rss_url,
                "source_type": d.source_type,
                "discovery_method": d.discovery_method,
                "discovery_source": d.discovery_source,
                "confidence": d.confidence,
                "quality_estimate": d.quality_estimate,
                "authority_estimate": d.authority_estimate,
                "domain_relevance": d.domain_relevance,
                "description": d.description,
                "language": d.language,
                "is_validated": d.is_validated,
                "is_promoted": d.is_promoted,
                "created_at": d.created_at.isoformat() if d.created_at else None,
                "updated_at": d.updated_at.isoformat() if d.updated_at else None,
            }
            for d in discoveries
        ],
    }


@router.get("/discoveries/{discovery_id}")
async def get_discovery(
    discovery_id: int,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Get detailed information about a specific discovery.

    Args:
        discovery_id: ID of the discovery
        db: Database session

    Returns:
        Detailed discovery information

    Raises:
        HTTPException: If discovery not found (404)
    """
    result = await db.execute(
        select(SourceDiscovery).where(SourceDiscovery.id == discovery_id)
    )
    discovery = result.scalar_one_or_none()

    if not discovery:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Discovery with id {discovery_id} not found"
        )

    return {
        "id": discovery.id,
        "domain_id": discovery.domain_id,
        "name": discovery.name,
        "url": discovery.url,
        "rss_url": discovery.rss_url,
        "source_type": discovery.source_type,
        "discovery_method": discovery.discovery_method,
        "discovery_source": discovery.discovery_source,
        "discovery_metadata": discovery.discovery_metadata,
        "confidence": discovery.confidence,
        "quality_estimate": discovery.quality_estimate,
        "authority_estimate": discovery.authority_estimate,
        "domain_relevance": discovery.domain_relevance,
        "description": discovery.description,
        "keywords": discovery.keywords,
        "language": discovery.language,
        "last_checked": discovery.last_checked.isoformat() if discovery.last_checked else None,
        "is_validated": discovery.is_validated,
        "is_promoted": discovery.is_promoted,
        "promoted_source_id": discovery.promoted_source_id,
        "rejection_reason": discovery.rejection_reason,
        "notes": discovery.notes,
        "created_at": discovery.created_at.isoformat() if discovery.created_at else None,
        "updated_at": discovery.updated_at.isoformat() if discovery.updated_at else None,
        "can_promote": discovery.can_promote(),
        "ready_for_promotion": discovery.is_ready_for_promotion(),
    }


@router.post("/discoveries/{discovery_id}/promote")
async def promote_discovery(
    discovery_id: int,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Promote a discovered source to an active source.

    Args:
        discovery_id: ID of the discovery to promote
        db: Database session

    Returns:
        Created source information

    Raises:
        HTTPException: If discovery not found (404) or cannot be promoted (400)
    """
    result = await db.execute(
        select(SourceDiscovery).where(SourceDiscovery.id == discovery_id)
    )
    discovery = result.scalar_one_or_none()

    if not discovery:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Discovery with id {discovery_id} not found"
        )

    if discovery.is_promoted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Discovery {discovery_id} is already promoted"
        )

    if not discovery.can_promote():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Discovery {discovery_id} cannot be promoted (missing RSS URL)"
        )

    if not discovery.is_validated:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Discovery {discovery_id} must be validated before promotion"
        )

    # Create new source from discovery
    from app.models.source import Source

    # 归属域的 owner: 晋升出的信源必须带 user_id, 否则它抓回的文章对所有人
    # 不可见 (authz 的 user_source_ids 全按 owner 过滤), 还会持续烧抓取算力
    # —— 历史孤儿源是靠人工回填修复的, 这里从源头堵住。
    domain_row = (
        await db.execute(select(Domain).where(Domain.id == discovery.domain_id))
    ).scalar_one_or_none()

    new_source = Source(
        domain_id=discovery.domain_id,
        user_id=domain_row.user_id if domain_row else None,
        name=discovery.name,
        url=discovery.url,
        rss_url=discovery.rss_url,
        # fetch_strategy 必须跟随候选: can_promote() 允许 web_scrape/search/api
        # 且无 rss_url 的候选, 不带这一项会落成默认 "rss" + rss_url=None 的坏源。
        fetch_strategy=discovery.fetch_strategy,
        source_type=discovery.source_type,
        discovery_method=discovery.discovery_method,
        authority_score=(
            discovery.authority_estimate
            if discovery.authority_estimate is not None
            else 50.0
        ),
        authority_confidence=discovery.confidence,
        quality_score=discovery.quality_estimate,
        status="active",
        is_active=True,
    )

    db.add(new_source)
    await db.flush()  # Get the ID without committing

    # Mark discovery as promoted
    discovery.mark_promoted(new_source.id)

    await db.commit()

    return {
        "success": True,
        "message": f"Discovery {discovery_id} promoted to active source",
        "source_id": new_source.id,
        "discovery_id": discovery_id,
    }


@router.post("/discoveries/{discovery_id}/reject")
async def reject_discovery(
    discovery_id: int,
    reason: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Reject a discovered source.

    Args:
        discovery_id: ID of the discovery to reject
        reason: Reason for rejection
        db: Database session

    Returns:
        Rejection confirmation

    Raises:
        HTTPException: If discovery not found (404)
    """
    result = await db.execute(
        select(SourceDiscovery).where(SourceDiscovery.id == discovery_id)
    )
    discovery = result.scalar_one_or_none()

    if not discovery:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Discovery with id {discovery_id} not found"
        )

    if discovery.is_promoted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot reject discovery {discovery_id} that is already promoted"
        )

    # Mark as rejected
    discovery.mark_rejected(reason)
    await db.commit()

    return {
        "success": True,
        "message": f"Discovery {discovery_id} rejected",
        "discovery_id": discovery_id,
        "rejection_reason": reason,
    }


@router.post("/discoveries/{discovery_id}/validate")
async def validate_discovery(
    discovery_id: int,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Mark a discovery as validated (ready for promotion).

    Args:
        discovery_id: ID of the discovery to validate
        db: Database session

    Returns:
        Validation confirmation

    Raises:
        HTTPException: If discovery not found (404)
    """
    result = await db.execute(
        select(SourceDiscovery).where(SourceDiscovery.id == discovery_id)
    )
    discovery = result.scalar_one_or_none()

    if not discovery:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Discovery with id {discovery_id} not found"
        )

    if discovery.is_validated:
        return {
            "success": True,
            "message": f"Discovery {discovery_id} is already validated",
            "discovery_id": discovery_id,
        }

    # Mark as validated
    discovery.is_validated = True
    await db.commit()

    return {
        "success": True,
        "message": f"Discovery {discovery_id} marked as validated",
        "discovery_id": discovery_id,
        "ready_for_promotion": discovery.is_ready_for_promotion(),
    }


@router.get("/discoveries/stats/{domain_id}")
async def get_discovery_stats(
    domain_id: int,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Get discovery statistics for a domain.

    Args:
        domain_id: ID of the domain
        db: Database session

    Returns:
        Discovery statistics
    """
    from sqlalchemy import func

    # Total discoveries
    total_result = await db.execute(
        select(func.count())
        .select_from(SourceDiscovery)
        .where(SourceDiscovery.domain_id == domain_id)
    )
    total = total_result.scalar() or 0

    # By status
    promoted_result = await db.execute(
        select(func.count())
        .select_from(SourceDiscovery)
        .where(
            SourceDiscovery.domain_id == domain_id,
            SourceDiscovery.is_promoted
        )
    )
    promoted = promoted_result.scalar() or 0

    validated_result = await db.execute(
        select(func.count())
        .select_from(SourceDiscovery)
        .where(
            SourceDiscovery.domain_id == domain_id,
            SourceDiscovery.is_validated,
            SourceDiscovery.is_promoted.is_not(True)
        )
    )
    validated = validated_result.scalar() or 0

    # By method
    method_stats = {}
    for method in DISCOVERY_METHODS:
        method_result = await db.execute(
            select(func.count())
            .select_from(SourceDiscovery)
            .where(
                SourceDiscovery.domain_id == domain_id,
                SourceDiscovery.discovery_method == method
            )
        )
        method_stats[method] = method_result.scalar() or 0

    # Average confidence
    avg_conf_result = await db.execute(
        select(func.avg(SourceDiscovery.confidence))
        .select_from(SourceDiscovery)
        .where(SourceDiscovery.domain_id == domain_id)
    )
    avg_confidence = avg_conf_result.scalar() or 0.0

    # Ready for promotion -- same three gates as batch_promote, so the
    # number shown here matches what the promoter would actually pick up.
    high_conf_result = await db.execute(
        select(func.count())
        .select_from(SourceDiscovery)
        .where(
            SourceDiscovery.domain_id == domain_id,
            SourceDiscovery.confidence >= PROMOTE_MIN_CONFIDENCE,
            SourceDiscovery.quality_estimate >= PROMOTE_MIN_QUALITY,
            SourceDiscovery.domain_relevance >= PROMOTE_MIN_RELEVANCE,
            SourceDiscovery.is_promoted.is_not(True),
        )
    )
    high_confidence = high_conf_result.scalar() or 0

    return {
        "domain_id": domain_id,
        "total_discoveries": total,
        "promoted": promoted,
        "validated": validated,
        "pending": total - promoted - validated,
        "by_method": method_stats,
        "average_confidence": round(float(avg_confidence), 3),
        "high_confidence_count": high_confidence,
    }
