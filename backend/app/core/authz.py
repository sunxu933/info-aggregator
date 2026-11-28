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

# 只读观摩角色。2026-11-27: 登录绑定改造后, 新微信账号看到的是空数据 ——
# 审核员打开提审的小程序同样如此, 必拒("功能不完整")。demo 角色的账号
# 获得全部聚合内容的**只读**视图: 内容本身是公开网页的聚合, 不含个人
# 数据; 写端点与领域管理仍严格 owner-only (见 require_domain_owner 的
# readonly 参数与各写端点的默认行为)。
READONLY_VIEWER_ROLES = frozenset({"demo"})


def is_readonly_viewer(user: Any) -> bool:
    """该账号是否为只读观摩角色 (demo)。"""
    return getattr(user, "role", None) in READONLY_VIEWER_ROLES


def user_domain_ids(user: Any) -> Any:
    """Subquery of domain IDs visible to the given user.

    demo 观摩账号可见全部领域 (只读); 其余账号仍按所有权隔离。
    """
    if is_readonly_viewer(user):
        return select(Domain.id)
    return select(Domain.id).where(Domain.user_id == user.id)


def user_source_ids(user: Any) -> Any:
    """Subquery of source IDs visible to the given user.

    demo 观摩账号可见全部信源 (只读); 其余账号仍按所有权隔离。
    注意: 参数从 user_id 改为 User 对象 —— 角色判定需要读 role。
    """
    if is_readonly_viewer(user):
        return select(Source.id)
    return select(Source.id).where(Source.user_id == user.id)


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
