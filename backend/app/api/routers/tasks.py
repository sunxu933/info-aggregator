"""
Task management API router.

Provides endpoints for monitoring background tasks,
triggering manual tasks, and retrieving task statistics.
"""


from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import Select, and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user
from app.core.authz import require_write_access
from app.core.rate_limit import limiter
from app.core.task_broker import broker_delay
from app.db.base import get_db
from app.models.domain import Domain
from app.models.fetch_task import FetchTask
from app.models.user import User
from app.schemas.task import (
    TaskListResponse,
    TaskResponse,
    TaskStatsResponse,
    TaskTriggerResponse,
)
from app.tasks.discovery_tasks import discover_sources_task as trigger_discovery_task
from app.tasks.fetch_tasks import batch_fetch_task as trigger_fetch_task
from app.tasks.scoring_tasks import score_stage1_task as trigger_scoring_task

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.get("/", response_model=TaskListResponse)
async def list_tasks(
    status_filter: str | None = Query(None, description="Filter by status"),
    task_type: str | None = Query(None, description="Filter by task type"),
    domain_id: int | None = Query(None, description="Filter by domain ID"),
    skip: int = Query(0, ge=0, description="Number of items to skip"),
    limit: int = Query(100, ge=1, le=100, description="Number of items to return"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TaskListResponse:
    """
    Get list of tasks with optional filtering.

    Args:
        status_filter: Optional status filter
        task_type: Optional task type filter
        domain_id: Optional domain filter
        skip: Number of items to skip
        limit: Number of items to return
        session: Database session

    Returns:
        Paginated list of tasks
    """
    user_domain_ids = select(Domain.id).where(Domain.user_id == current_user.id)
    query = select(FetchTask).where(FetchTask.domain_id.in_(user_domain_ids))

    if status_filter:
        query = query.where(FetchTask.status == status_filter)
    if task_type:
        query = query.where(FetchTask.task_type == task_type)
    if domain_id is not None:
        query = query.where(FetchTask.domain_id == domain_id)

    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await session.execute(count_query)
    total = total_result.scalar() or 0

    # Get paginated results
    query = query.order_by(FetchTask.created_at.desc()).offset(skip).limit(limit)
    result = await session.execute(query)
    tasks = result.scalars().all()

    page = skip // limit + 1
    pages = (total + limit - 1) // limit

    return TaskListResponse(
        items=[TaskResponse.model_validate(task) for task in tasks],
        total=total,
        page=page,
        page_size=limit,
        pages=pages,
    )


@router.get("/stats", response_model=TaskStatsResponse)
async def get_task_stats(
    task_type: str | None = Query(None, description="Filter by task type"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TaskStatsResponse:
    """
    Get task statistics.

    Args:
        task_type: Optional task type filter
        session: Database session

    Returns:
        Task statistics
    """
    user_domain_ids = select(Domain.id).where(Domain.user_id == current_user.id)

    # 所有计数都在同一查询内应用 领域范围 + 类型 + 状态 过滤，
    # 避免把 WHERE 加在 subquery 外层导致绕过用户/领域范围。
    def _count(status: str | None = None) -> Select[tuple[int]]:
        q = select(func.count()).select_from(FetchTask).where(
            FetchTask.domain_id.in_(user_domain_ids)
        )
        if task_type:
            q = q.where(FetchTask.task_type == task_type)
        if status:
            q = q.where(FetchTask.status == status)
        return q

    total_tasks = (await session.execute(_count())).scalar() or 0
    pending_tasks = (await session.execute(_count("pending"))).scalar() or 0
    running_tasks = (await session.execute(_count("running"))).scalar() or 0
    completed_tasks = (await session.execute(_count("completed"))).scalar() or 0
    failed_tasks = (await session.execute(_count("failed"))).scalar() or 0

    # 已完成任务的平均时长（同样受领域范围与类型过滤约束）
    avg_q = (
        select(
            func.avg(
                func.extract(
                    "epoch", FetchTask.completed_at - FetchTask.started_at
                )
            )
        )
        .where(
            and_(
                FetchTask.domain_id.in_(user_domain_ids),
                FetchTask.status == "completed",
                FetchTask.started_at.is_not(None),
                FetchTask.completed_at.is_not(None),
            )
        )
    )
    if task_type:
        avg_q = avg_q.where(FetchTask.task_type == task_type)

    avg_duration_result = await session.execute(avg_q)
    avg_duration_seconds = avg_duration_result.scalar()

    return TaskStatsResponse(
        total_tasks=total_tasks,
        pending_tasks=pending_tasks,
        running_tasks=running_tasks,
        completed_tasks=completed_tasks,
        failed_tasks=failed_tasks,
        avg_duration_seconds=round(avg_duration_seconds, 2) if avg_duration_seconds else None,
    )


@router.get("/{task_id}", response_model=TaskResponse)
async def get_task(
    task_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TaskResponse:
    """
    Get task details by ID.

    Args:
        task_id: Task ID
        session: Database session

    Returns:
        Task details
    """
    user_domain_ids = select(Domain.id).where(Domain.user_id == current_user.id)
    result = await session.execute(
        select(FetchTask).where(
            FetchTask.id == task_id,
            FetchTask.domain_id.in_(user_domain_ids),
        )
    )
    task = result.scalar_one_or_none()

    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task with id {task_id} not found",
        )

    return TaskResponse.model_validate(task)


@router.post("/trigger/discovery", response_model=TaskTriggerResponse)
@limiter.limit("5/minute")
async def trigger_discovery_task_endpoint(
    request: Request,
    domain_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TaskTriggerResponse:
    """
    Manually trigger source discovery task for a domain.

    Args:
        domain_id: Domain ID
        session: Database session

    Returns:
        Task trigger response
    """
    from app.models.domain import Domain

    require_write_access(current_user)
    # Verify domain exists and belongs to the current user
    domain_result = await session.execute(
        select(Domain).where(
            Domain.id == domain_id,
            Domain.user_id == current_user.id,
        )
    )
    domain = domain_result.scalar_one_or_none()
    if domain is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Domain with id {domain_id} not found",
        )

    # Trigger async discovery task
    task_result = broker_delay(trigger_discovery_task, domain_id)

    return TaskTriggerResponse(
        task_id=str(task_result.id),
        task_type="discovery",
        status="queued",
        message=f"Discovery task triggered for domain '{domain.name}'",
        estimated_time_seconds=300,  # Estimate 5 minutes
    )


@router.post("/trigger/fetch", response_model=TaskTriggerResponse)
@limiter.limit("5/minute")
async def trigger_fetch_task_endpoint(
    request: Request,
    domain_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TaskTriggerResponse:
    """
    Manually trigger content fetch task for a domain.

    Args:
        domain_id: Domain ID
        session: Database session

    Returns:
        Task trigger response
    """
    from app.models.domain import Domain

    require_write_access(current_user)
    # Verify domain exists and belongs to the current user
    domain_result = await session.execute(
        select(Domain).where(
            Domain.id == domain_id,
            Domain.user_id == current_user.id,
        )
    )
    domain = domain_result.scalar_one_or_none()
    if domain is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Domain with id {domain_id} not found",
        )

    # Trigger async fetch task
    task_result = broker_delay(trigger_fetch_task, domain_id=domain_id)

    return TaskTriggerResponse(
        task_id=str(task_result.id),
        task_type="fetch",
        status="queued",
        message=f"Fetch task triggered for domain '{domain.name}'",
        estimated_time_seconds=600,  # Estimate 10 minutes
    )


@router.post("/trigger/scoring", response_model=TaskTriggerResponse)
@limiter.limit("5/minute")
async def trigger_scoring_task_endpoint(
    request: Request,
    domain_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TaskTriggerResponse:
    """
    Manually trigger quality scoring task for a domain.

    Args:
        domain_id: Domain ID
        session: Database session

    Returns:
        Task trigger response
    """
    from app.models.article import Article
    from app.models.domain import Domain

    require_write_access(current_user)
    # Verify domain exists and belongs to the current user
    domain_result = await session.execute(
        select(Domain).where(
            Domain.id == domain_id,
            Domain.user_id == current_user.id,
        )
    )
    domain = domain_result.scalar_one_or_none()
    if domain is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Domain with id {domain_id} not found",
        )

    # Get article count for time estimation
    articles_result = await session.execute(
        select(func.count())
        .select_from(Article)
        .where(Article.domain_id == domain_id)
    )
    article_count = articles_result.scalar() or 0

    # Trigger async scoring task
    task_result = broker_delay(trigger_scoring_task, domain_id)

    # Estimate time based on article count
    estimated_time = max(60, article_count * 3)  # 3 seconds per article minimum

    return TaskTriggerResponse(
        task_id=str(task_result.id),
        task_type="scoring",
        status="queued",
        message=f"Scoring task triggered for domain '{domain.name}'",
        estimated_time_seconds=estimated_time,
    )
