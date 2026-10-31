"""One-off: list the project databases and their alembic version + index state."""
import asyncio
import os
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import engine  # noqa: E402


async def main() -> None:
    async with engine.connect() as c:
        print(f"  当前连接库: {engine.url.database}")
        r = await c.execute(
            text(
                "SELECT datname, pg_size_pretty(pg_database_size(datname)) "
                "FROM pg_database WHERE datname LIKE 'info_aggregator%' ORDER BY datname"
            )
        )
        for row in r:
            print(f"    {row[0]:<28} {row[1]}")
        r = await c.execute(text("SELECT version_num FROM alembic_version"))
        print(f"    alembic_version = {r.scalar()}")
        r = await c.execute(
            text(
                """
                SELECT i.relname, pg_size_pretty(pg_relation_size(i.oid)),
                       COALESCE(s.idx_scan, 0)
                FROM pg_class i
                JOIN pg_index x ON x.indexrelid = i.oid
                JOIN pg_class t ON t.oid = x.indrelid
                JOIN pg_am am ON am.oid = i.relam
                LEFT JOIN pg_stat_user_indexes s ON s.indexrelid = i.oid
                WHERE t.relname = 'articles' AND i.relname = 'ix_articles_embedding'
                """
            )
        )
        row = r.first()
        print(f"    ix_articles_embedding: {row[1] if row else '(不存在)'}  idx_scan={row[2] if row else '-'}")
        r = await c.execute(text("SELECT count(*) FROM articles"))
        print(f"    articles 行数 = {r.scalar()}")
        r = await c.execute(text("SELECT count(*) FROM articles WHERE embedding IS NOT NULL"))
        print(f"    embedding 非空行数 = {r.scalar()}")


asyncio.run(main())
