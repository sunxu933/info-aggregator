"""One-off: why do the cleanup tasks not reclaim anything?"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402


async def main() -> None:
    async with get_db_context() as db:
        print("=" * 72)
        print("  articles.processing_status 分布 (cleanup_old_articles 只删 'completed')")
        print("=" * 72)
        q = text(
            """
            SELECT processing_status, count(*) AS n,
                   count(*) FILTER (WHERE fetched_at < now() - interval '90 days') AS older_90d,
                   count(*) FILTER (WHERE is_duplicate IS NOT TRUE) AS not_dup
            FROM articles GROUP BY 1 ORDER BY 2 DESC
            """
        )
        print(f"  {'status':<22} {'总数':>7} {'超90天':>8} {'非重复':>8}")
        for r in (await db.execute(q)).all():
            print(f"  {str(r[0]):<22} {r[1]:>7} {r[2]:>8} {r[3]:>8}")

        q = text(
            """
            SELECT count(*) FROM articles
            WHERE fetched_at < now() - interval '90 days'
              AND is_duplicate IS NOT TRUE
              AND processing_status = 'completed'
            """
        )
        print(f"\n  符合 cleanup_old_articles 删除条件的行数: {(await db.execute(q)).scalar()}")

        print()
        print("=" * 72)
        print("  monitoring_snapshots 年龄分布 (cleanup_snapshots keep_days=7)")
        print("=" * 72)
        q = text(
            """
            SELECT count(*) AS total,
                   count(*) FILTER (WHERE checked_at < now() - interval '7 days') AS older_7d,
                   min(checked_at) AS oldest, max(checked_at) AS newest
            FROM monitoring_snapshots
            """
        )
        print("  ", (await db.execute(q)).one())


asyncio.run(main())
