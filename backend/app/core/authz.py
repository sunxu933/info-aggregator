"""
Authorization helpers for resource-ownership checks.

Centralizes the "does this resource belong to this user" queries used across
API routers, so multi-tenant scoping cannot silently drift between endpoints.
All helpers raise ``404`` (not ``403``) to avoid leaking resource existence.
"""

from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source
from app.models.user import User

# demo 只能查看领域与信源配置，所有文章数据仍严格按所有者隔离。
READONLY_VIEWER_ROLES = frozenset({"demo"})


def is_readonly_viewer(user: Any) -> bool:
    """该账号是否为只读观摩角色 (demo)。"""
    return getattr(user, "role", None) in READONLY_VIEWER_ROLES


def require_write_access(user: Any) -> None:
    """Reject every write or paid operation from read-only viewer accounts."""
    if is_readonly_viewer(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Read-only viewer accounts cannot modify data or trigger paid operations.",
        )


def user_domain_ids(user: Any) -> Any:
    """Subquery of domain IDs visible to the given user.

    demo 观摩账号可见全部领域 (只读); 其余账号仍按所有权隔离。
    """
    if is_readonly_viewer(user):
        return select(Domain.id).scalar_subquery()
    return select(Domain.id).where(Domain.user_id == user.id).scalar_subquery()


def user_source_ids(user: Any) -> Any:
    """Subquery of source IDs whose articles belong to the given user.

    Configuration read access for demo accounts is deliberately separate:
    sharing source metadata must never grant access to the article corpus.
    """
    return select(Source.id).where(Source.user_id == user.id).scalar_subquery()


def not_deleted_articles() -> Any:
    """过滤掉软删除的文章。

    ``articles.is_deleted`` 是既有的"不展示"标记（清理噪音、人工剔除都用它），
    但**列表端点从来没读过它** —— 于是被软删的文章照样出现在内容流、Top20、
    日报、搜索里。

    实测（2026-11-02）：清理政策域噪音软删了 171 篇，其中"2026年"这种栏目页
    仍然显示在内容流里，还带着 0.52 的分数和 Top20 标签 —— 因为接口不过滤。

    单篇详情端点**不**用这个条件：已删文章仍可按 id 打开（便于追溯）。
    """
    return Article.is_deleted.is_not(True)


def not_low_quality_articles() -> Any:
    """过滤掉被 AI 收录质量门槛拒绝的文章 (2026-11-30)。

    用户要求"不只按相关性筛选, 质量也要 AI 评估, 只收录高质量文章":
    stage-2 LLM 评出的 depth 低于 settings.quality_gate_depth_min 的文章
    打 ``articles.is_low_quality`` 标记 —— 企业官网栏目导航页实测 p1 相关性
    0.85, 只按相关性永远拦不住, 必须按质量拒收。

    与 ``not_deleted_articles`` 同口径: 所有读者侧列表 (内容流/搜索/趋势/
    Top20/小程序) 都要带上; 单篇详情不过滤 (按 id 仍可打开, 便于审计)。
    """
    return Article.is_low_quality.is_not(True)


async def require_domain_owner(
    domain_id: int,
    session: AsyncSession,
    user: User,
    readonly: bool = False,
) -> Domain:
    """
    Return the domain if it exists and belongs to ``user``, else raise 404.

    ``readonly=True`` 的调用点 (GET 端点) 允许 demo 观摩账号通过 ——
    它们只读, 且此角色只读可见全部领域。写端点保持默认 (owner-only)。
    """
    if readonly and is_readonly_viewer(user):
        domain = await session.scalar(select(Domain).where(Domain.id == domain_id))
    else:
        domain = await session.scalar(
            select(Domain).where(
                Domain.id == domain_id,
                Domain.user_id == user.id,
            )
        )
    if domain is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Domain with id {domain_id} not found",
        )
    return domain


async def require_source_owner(
    source_id: int,
    session: AsyncSession,
    user: User,
    readonly: bool = False,
) -> Source:
    """
    Return the source if it exists and belongs to ``user``, else raise 404.

    ``readonly=True``: demo 观摩账号放行 (GET 端点用)。
    """
    if readonly and is_readonly_viewer(user):
        source = await session.scalar(select(Source).where(Source.id == source_id))
    else:
        source = await session.scalar(
            select(Source).where(
                Source.id == source_id,
                Source.user_id == user.id,
            )
        )
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Source with id {source_id} not found",
        )
    return source


async def require_article_access(
    article_id: int,
    session: AsyncSession,
    user: User,
) -> Article:
    """
    Return the article if it is reachable by ``user`` (i.e. its source is
    owned by the user), else raise 404.
    """
    article = await session.scalar(
        select(Article).where(
            Article.id == article_id,
            Article.source_id.in_(user_source_ids(user)),
        )
    )
    if article is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Article with id {article_id} not found",
        )
    return article
