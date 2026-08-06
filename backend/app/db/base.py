"""
Database base class and session management.

Provides async database session using SQLAlchemy 2.0 patterns.
"""

import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.core.config import settings

# Create async engine.
# Celery workers run each task in its own ``asyncio.run`` loop; a shared
# connection pool would hand connections to the wrong loop and explode at
# teardown. Use NullPool there (connection per task, closed in-loop).
_celery_worker = os.getenv("CELERY_WORKER") == "1"
_engine_kwargs = {
    "echo": settings.database_echo,
    "pool_pre_ping": not _celery_worker,
}
if _celery_worker:
    _engine_kwargs["poolclass"] = NullPool
else:
    _engine_kwargs["pool_size"] = 10
    _engine_kwargs["max_overflow"] = 20
engine = create_async_engine(settings.database_url, **_engine_kwargs)

# Create async session maker
async_session_maker = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    Get database session for dependency injection.

    Yields:
        Async database session

    Example:
        ```python
        @app.get("/items")
        async def get_items(db: AsyncSession = Depends(get_db)):
            result = await db.execute(select(Item))
            return result.scalars().all()
        ```
    """
    async with async_session_maker() as session:
        try:
            yield session
        finally:
            await session.close()


@asynccontextmanager
async def get_db_context() -> AsyncGenerator[AsyncSession, None]:
    """
    Get database session as context manager.

    Yields:
        Async database session

    Example:
        ```python
        async with get_db_context() as db:
            result = await db.execute(select(Item))
            items = result.scalars().all()
        ```
    """
    async with async_session_maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def init_db() -> None:
    """Initialize database (create tables if not exists)."""
    # Import all models to ensure they are registered with SQLAlchemy
    from app.models import base  # noqa: F401

    async with engine.begin() as conn:
        # Use Alembic for migrations in production
        # This is mainly for development/testing
        await conn.run_sync(lambda _: None)


async def close_db() -> None:
    """Close database connections."""
    await engine.dispose()
