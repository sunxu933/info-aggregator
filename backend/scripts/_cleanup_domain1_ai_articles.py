"""软删除被停用的纯 AI 信源已入库的文章（可恢复）。"""
import asyncio
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text as sql_text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402

OFF_TOPIC_SOURCES = (140, 3175, 3530, 3532, 3537, 3539)

Q = """
    SELECT a.id, a.title, s.name, s.is_active, s.status
    FROM articles a JOIN sources s ON s.id = a.source_id
    WHERE a.source_id = ANY(:sids) AND a.is_deleted = false
    ORDER BY a.id
"""


async def main() -> None:
    apply = "--apply" in sys.argv
    async with get_db_context() as db:
        rows = (await db.execute(sql_text(Q), {"sids": list(OFF_TOPIC_SOURCES)})).all()
        print(f"待处理文章 {len(rows)} 篇：")
        for r in rows:
            print(f"  [{r[0]}] src={'ON' if r[3] else 'off'}/{r[4]}  {r[2][:26]}  {r[1][:52]}")
        if not apply:
            print("\n(dry-run)")
            return
        if rows:
            await db.execute(
                sql_text(
                    "UPDATE articles SET is_deleted = true, updated_at = now() "
                    "WHERE id = ANY(:ids)"
                ),
                {"ids": [r[0] for r in rows]},
            )
            await db.commit()
        print(f"\n已软删除 {len(rows)} 篇（is_deleted=true，可恢复）")


asyncio.run(main())
