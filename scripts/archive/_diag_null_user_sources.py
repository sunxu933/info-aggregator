"""查所有域里 user_id 为空的信源（只读）。

用户作用域按 ``sources.user_id`` 过滤 —— 留空的源对**所有**用户都不可见
（等于白抓）。
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, select  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.domain import Domain  # noqa: E402
from app.models.source import Source  # noqa: E402


async def main() -> None:
    async with get_db_context() as db:
        rows = (
            await db.execute(
                select(
                    Domain.id,
                    Domain.name,
                    func.count(Source.id),
                )
                .join(Source, Source.domain_id == Domain.id)
                .where(Source.user_id.is_(None))
                .group_by(Domain.id, Domain.name)
            )
        ).all()
        print("user_id 为空的信源:")
        total = 0
        for did, name, c in rows:
            print(f"   域 {did:<3} {name:<24} {c} 个源")
            total += c
        print(f"   合计 {total} 个源")

        print("\n这些源产出的文章数:")
        for did, name, c in rows:
            n = (
                await db.execute(
                    select(func.count())
                    .select_from(Article)
                    .join(Source, Source.id == Article.source_id)
                    .where(
                        Source.domain_id == did,
                        Source.user_id.is_(None),
                        Article.is_deleted.is_(False),
                    )
                )
            ).scalar()
            print(f"   域 {did:<3} {name:<24} {n} 篇（用户看不到）")


asyncio.run(main())
