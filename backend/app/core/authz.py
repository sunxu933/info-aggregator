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


def user_domain_ids(user_id: Any) -> Any:
    """Subquery of domain IDs owned by the given user."""
    return select(Domain.id).where(Domain.user_id == user_id)


def user_source_ids(user_id: Any) -> Any:
    """Subquery of source IDs owned by the given user."""
    return select(Source.id).where(Source.user_id == user_id)


async def require_domain_owner(
    domain_id: int,
    session: AsyncSession,
    user: User,
) -> Domain:
    """
    Return the domain if it exists and belongs to ``user``, else raise 404.
    """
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
) -> Source:
    """
    Return the source if it exists and belongs to ``user``, else raise 404.
    """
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
            Article.source_id.in_(user_source_ids(user.id)),
        )
    )
    if article is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Article with id {article_id} not found",
        )
    return article
