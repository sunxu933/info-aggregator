"""强制重建域 1 中心向量：清空 + 立刻重建 + 校验（临时）。"""
import asyncio
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text as sql_text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.tasks.embedding_tasks import _generate_domain_center_async  # noqa: E402


async def main() -> None:
    async with get_db_context() as db:
        row = (
            await db.execute(
                sql_text(
                    "SELECT id, name, description, keywords, "
                    "(embedding IS NOT NULL) FROM domains WHERE id = 1"
                )
            )
        ).first()
        print(f"域 {row[0]} {row[1]}")
        print(f"关键词: {row[3]}")
        print(f"重建前 向量存在={row[4]}")

    # 同一个脚本里清空 -> 立刻重建，避免别的任务抢先补建
    async with get_db_context() as db:
        await db.execute(
            sql_text("UPDATE domains SET embedding = NULL WHERE id = 1")
        )
        await db.commit()
    async with get_db_context() as db:
        row = (
            await db.execute(
                sql_text("SELECT (embedding IS NOT NULL) FROM domains WHERE id = 1")
            )
        ).first()
        print(f"清空后 向量存在={row[0]}")

    res = await _generate_domain_center_async(1)
    print(f"生成结果: {res}")

    async with get_db_context() as db:
        row = (
            await db.execute(
                sql_text("SELECT embedding FROM domains WHERE id = 1")
            )
        ).first()
        vec = row[0]
        print(f"重建后 向量存在={vec is not None}", end="")
        if vec:
            print(f"  维度={len(vec)}  前3维={[round(v, 4) for v in vec[:3]]}")
        else:
            print()


asyncio.run(main())
