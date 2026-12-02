"""兴趣画像与新领域推荐路由。

- POST /interests/track         无感行为埋点 (点击/搜索/推荐反馈)
- GET  /interests/recommendations  LLM 推荐新领域 (画像聚合 + DeepSeek)
- POST /interests/accept        一键建域 (创建 + 自动信源发现)
"""

import logging
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user
from app.core.authz import require_write_access
from app.core.rate_limit import limiter
from app.core.task_broker import broker_delay
from app.db.session import get_db
from app.models.user import User
from app.services.interest_service import (
    create_domain_from_recommendation,
    generate_recommendations,
    record_signal,
)

router = APIRouter(prefix="/interests", tags=["interests"])

_VALID_SIGNAL_TYPES = {"article_click", "search", "rec_accepted", "rec_dismissed"}


class TrackPayload(BaseModel):
    """无感埋点载荷。搜索词/推荐名放 detail。"""

    signal_type: str = Field(..., description="article_click|search|rec_accepted|rec_dismissed")
    article_id: int | None = Field(None, ge=1)
    detail: dict[str, Any] | None = None


class RecommendationItem(BaseModel):
    name: str
    description: str = ""
    keywords: dict[str, float] = Field(default_factory=dict)
    rationale: str = ""


class AcceptPayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=40)
    description: str = Field("", max_length=500)
    keywords: dict[str, float] = Field(default_factory=dict)
    auto_discover: bool = Field(True, description="创建后自动触发信源发现")


@router.post("/track")
@limiter.limit("120/minute")
async def track(
    request: Request,
    payload: TrackPayload,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """落一行无感行为信号。前端 fire-and-forget, 失败静默。"""
    if payload.signal_type not in _VALID_SIGNAL_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"signal_type 必须是 {'/'.join(sorted(_VALID_SIGNAL_TYPES))}",
        )
    if payload.signal_type == "article_click" and payload.article_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="article_click 信号必须带 article_id",
        )
    if payload.signal_type == "article_click" and payload.article_id is not None:
        from app.core.authz import require_article_access

        await require_article_access(payload.article_id, db, current_user)
    require_write_access(current_user)
    user_id: UUID = current_user.id
    await record_signal(
        db,
        user_id,
        payload.signal_type,
        article_id=payload.article_id,
        detail=payload.detail,
    )
    await db.commit()
    return {"success": True}


@router.get("/recommendations")
@limiter.limit("5/minute")
async def recommendations(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """基于无感画像的 LLM 新领域推荐。信号不足/LLM 不可用时优雅降级。"""
    require_write_access(current_user)
    user_id: UUID = current_user.id
    result = await generate_recommendations(db, user_id)
    suggestions: list[dict[str, Any]] = result.get("suggestions", [])
    return {
        "success": True,
        "suggestions": [
            RecommendationItem(**s).model_dump() for s in suggestions
        ],
        "reason": result.get("reason"),
        "signal_count": result.get("signal_count", 0),
    }


@router.post("/accept")
@limiter.limit("10/minute")
async def accept(
    request: Request,
    payload: AcceptPayload,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """一键建域: 创建领域 + 自动触发信源发现。

    发现的信源经 validate/promote 后由既有 beat 周期任务接管抓取与评分,
    文章会在采集评分后陆续出现(通常 1~2 小时内)。
    """
    require_write_access(current_user)
    user_id: UUID = current_user.id
    domain, created = await create_domain_from_recommendation(
        db, user_id, payload.name, payload.description, payload.keywords
    )
    await db.commit()

    if not created:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"领域「{domain.name}」已存在",
        )

    logger = logging.getLogger(__name__)

    discovery_task_id = None
    discovery_note = None
    if payload.auto_discover:
        # 直接经 broker 派发真实发现任务 (拿到 AsyncResult.id 可追踪)。
        # 建域已成功, broker 不可达只降级为提示, 不回滚也不 503。
        # 延迟导入: 避免路由模块顶层拉起 celery 任务链。
        from app.tasks.discovery_tasks import discover_sources_task

        try:
            task = broker_delay(discover_sources_task, domain.id)
            discovery_task_id = getattr(task, "id", None)
        except Exception as exc:  # noqa: BLE001 - 建域成功但发现失败不应回滚
            discovery_note = "信源发现触发失败, 请稍后在任务页重试"
            logger.warning(f"信源发现触发失败(domain={domain.id}): {exc}")

    return {
        "success": True,
        "domain_id": domain.id,
        "domain_name": domain.name,
        "discovery_task_id": discovery_task_id,
        "discovery_note": discovery_note,
        "message": (
            "领域已创建, 正在自动发现信源; 文章将在采集评分后陆续出现"
            "（约 1~2 小时）"
        ),
    }
