"""用抓取层同一套规则清理存量的栏目页文章（软删除）。

为什么: 抓取层的 ``_is_junk_link_text`` 已经在**增量**上拦住了栏目导航链接，
但**存量**文章是修复前抓的，还在库里 —— 政策查询接口里就会出现
"重庆市住房和城乡建设委员会-公示公告"这种栏目页。

用同一个函数判定，保证存量和增量口径一致。
"""
import asyncio
import os
import sys
from pathlib import Path

os.environ["CELERY_WORKER"] = "1"
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select, text as sql_text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.services.content_fetcher.workers.web_worker import WebWorker  # noqa: E402

DOMAIN_ID = 23


async def main() -> None:
    dry = "--dry-run" in sys.argv
    worker = WebWorker(article_parser=None)

    async with get_db_context() as db:
        rows = (
            await db.execute(
                sql_text(
                    "SELECT id, title FROM articles "
                    "WHERE domain_id = :d AND is_deleted = false"
                ),
                {"d": DOMAIN_ID},
            )
        ).all()
        hits = [(r[0], r[1]) for r in rows if worker._is_junk_link_text(r[1] or "")]

        print(f"政策域存活 {len(rows)} 篇，其中栏目页/噪音 {len(hits)} 篇")
        for aid, title in hits:
            print(f"  [{aid}] {title[:60]}")

        if hits and not dry:
            await db.execute(
                sql_text(
                    "UPDATE articles SET is_deleted = true, updated_at = now() "
                    "WHERE id = ANY(:ids)"
                ),
                {"ids": [h[0] for h in hits]},
            )
            await db.commit()
            print(f"\n已软删除 {len(hits)} 篇")
        elif dry:
            print("\n(dry-run)")


asyncio.run(main())
