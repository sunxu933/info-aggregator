"""
Database base class and session management.

Provides async database session using SQLAlchemy 2.0 patterns.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool, StaticPool

from app.core.config import settings

# Create async engine.
# Celery workers run each task in its own ``asyncio.run`` loop; a shared
# connection pool would hand connections to the wrong loop and explode at
# teardown. Use NullPool there (connection per task, closed in-loop).
_engine_kwargs: dict[str, Any] = {
    "echo": settings.database_echo,
    "pool_pre_ping": not settings.celery_worker,
}
if settings.database_url.startswith("sqlite"):
    # CI / 单测环境: SQLite 不接受 pool_size/max_overflow, 内存库用
    # StaticPool 保证同一个连接 (2026-11-27: 首次上 CI 即暴露 —— 本地
    # .env 恒为 PG, 这条分支从未被走到过)
    _engine_kwargs["poolclass"] = StaticPool
elif settings.celery_worker:
    _engine_kwargs["poolclass"] = NullPool
else:
    _engine_kwargs["pool_size"] = 10
    _engine_kwargs["max_overflow"] = 20

if settings.database_url.startswith("postgresql"):
    # P0-2 安全网: 会话在事务内空闲超过阈值即被 PG 切断, 防止任何代码
    # 路径把事务挂在网络 IO 上无限期持有锁 (曾实测 73 分钟 idle in
    # transaction, 阻塞 DDL 迁移与僵尸回收)。默认 30 分钟 —— 正常任务
    # (含 stage2 的 LLM 批量调用) 远低于此, 多小时级的挂起才会被斩。
    _engine_kwargs["connect_args"] = {
        "server_settings": {
            "idle_in_transaction_session_timeout": str(
                settings.db_idle_in_transaction_timeout_ms
            ),
        }
    }
    if settings.database_ssl:
        # asyncpg 方言不翻译 URL 的 sslmode; SSL 经由此开关下发 (Neon 等托管 PG)
        _engine_kwargs["connect_args"]["ssl"] = True
    # 2026-11-25: 连接/语句超时。此前 DB 不可达时 (防火墙静默丢包) 请求会
    # 挂到驱动默认值 —— 生产实测查库接口 60 秒后 500, 不查库的接口正常,
    # 客户端只见"偶发慢"。10s 建连 + 30s 单语句足够覆盖最慢的聚合查询。
    _engine_kwargs["connect_args"]["timeout"] = 10
    _engine_kwargs["connect_args"]["command_timeout"] = 30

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
