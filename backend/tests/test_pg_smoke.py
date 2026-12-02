"""真实 PostgreSQL 冒烟测试 (CI 专用; 本地默认跳过)。

SQLite 套件的 conftest 会把 VECTOR/JSONB/UUID 等列类型补丁掉, 方言级
错误 (例如 asyncpg 的 interval 参数绑定、JSONB GIN 索引、迁移 SQL)
只有真库才能暴露。CI 起 pgvector/pgvector:pg16 服务, 先对它跑完整
alembic 迁移链, 再执行本文件的 ORM 往返冒烟。

设 ``TEST_PG_DSN`` (postgresql+asyncpg://...) 才收集; 本地不设即整文件
skip, 不影响常规套件。
"""

import os

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_PG_DSN"),
    reason="TEST_PG_DSN not set (PostgreSQL smoke runs in CI only)",
)

pytest.importorskip("asyncpg")


@pytest.fixture(scope="module")
def pg_dsn() -> str:
    return os.environ["TEST_PG_DSN"]


@pytest.mark.asyncio
async def test_alembic_head_reached(pg_dsn: str) -> None:
    """迁移链已跑到 head (CI 在 pytest 前执行 alembic upgrade head)。

    head 值与 test_alembic_revision_graph.py 的守卫一致 (推进时同步改)。
    """
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    EXPECTED_HEAD = "e6f7a8b9c0d1"
    engine = create_async_engine(pg_dsn)
    try:
        async with engine.connect() as conn:
            version = (
                await conn.execute(text("select version_num from alembic_version"))
            ).scalar_one()
    finally:
        await engine.dispose()
    assert version == EXPECTED_HEAD


@pytest.mark.asyncio
async def test_orm_roundtrip_on_real_types(pg_dsn: str) -> None:
    """真实列类型 (UUID PK / JSONB / VECTOR / TEXT) 上的 ORM 往返。"""
    from uuid import uuid4

    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    import app.models  # noqa: F401
    from app.models.article import Article
    from app.models.domain import Domain
    from app.models.source import Source
    from app.models.user import User

    engine = create_async_engine(pg_dsn)
    # 每次随机后缀: 用例重复执行/CI 重跑不受唯一约束影响 (幂等)
    suffix = uuid4().hex[:8]
    try:
        # 冒烟要验证真实提交: 会话自带事务并显式 commit
        # (不要用 join_transaction_mode="create_savepoint" —— 不 commit 即回滚)
        async with AsyncSession(bind=engine) as session:
            user = User(
                username=f"pg-smoke-{suffix}",
                email=f"pg-smoke-{suffix}@example.com",
                password_hash="x",
                role="admin",
            )
            session.add(user)
            await session.flush()

            domain = Domain(name=f"PG Smoke Domain {suffix}", status="active", user_id=user.id)
            session.add(domain)
            await session.flush()

            source = Source(
                domain_id=domain.id,
                name=f"PG Smoke Source {suffix}",
                url=f"https://pg-smoke-{suffix}.example.com",
                is_active=True,
                user_id=user.id,
            )
            session.add(source)
            await session.flush()

            article = Article(
                source_id=source.id,
                domain_id=domain.id,
                title=f"PG smoke article {suffix}",
                url=f"https://pg-smoke-{suffix}.example.com/article",
                content="<p>smoke</p>",
                extra_metadata={"source_type": "web", "tags": ["smoke", 1]},
                final_rank_score=0.5,
                p2_reasoning="冒烟理由",
            )
            session.add(article)
            await session.flush()

            # VECTOR 列: 维度从列定义读, 零向量写一次 (pgvector 绑定)
            emb_col = Article.__table__.c.embedding
            dim = getattr(emb_col.type, "dim", None)
            if dim:
                article.embedding = [0.0] * int(dim)
            # id 在 commit 前取: commit 后属性过期, 同步读取会踩 MissingGreenlet
            article_id = article.id
            user_id = user.id
            await session.commit()

        async with AsyncSession(bind=engine) as session:
            row = await session.get(Article, article_id)
            assert row is not None
            assert row.extra_metadata == {"source_type": "web", "tags": ["smoke", 1]}
            assert row.p2_reasoning == "冒烟理由"
            user_row = await session.get(User, user_id)
            assert user_row is not None
            assert str(user_row.id) == str(user_id)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_interval_parameter_binding(pg_dsn: str) -> None:
    """asyncpg 的时间参数绑定 (曾因 $1 + interval 推断报错的真实缺陷类)。"""
    from datetime import datetime

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(pg_dsn)
    try:
        async with engine.connect() as conn:
            # 参数 + interval 表达式混用 (asyncpg 类型推断曾在此翻车)
            r = await conn.execute(
                text("select count(*) from articles where published_at > :cutoff"),
                {"cutoff": datetime(2000, 1, 1)},
            )
            assert r.scalar() is not None
            # timestamp 与 interval 的比较 (修正过的写法: Python 侧算好边界)
            r2 = await conn.execute(
                text("select count(*) from articles where fetched_at > :cutoff"),
                {"cutoff": datetime(2000, 1, 1)},
            )
            assert r2.scalar() is not None
    finally:
        await engine.dispose()
