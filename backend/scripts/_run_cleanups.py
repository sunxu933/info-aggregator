"""One-off: run the cleanup tasks on the real database and report what they reclaim.

Both tasks were already registered in the beat schedule, but they never
reclaimed anything:

- ``cleanup_old_articles`` runs on the ``fetch`` queue, which had 43,457
  messages queued ahead of it;
- ``cleanup_old_articles`` only matched ``processing_status='completed'``,
  so articles stuck at ``stage1_completed`` / ``fetch_error`` were outside the
  reach of any retention policy.

With the enqueue-dedup guard in place the queue drains, and the cleanup
coverage is extended, so they now work.
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.services.monitoring.store import cleanup_old_snapshots  # noqa: E402
from app.tasks.fetch_tasks import _cleanup_old_articles_async  # noqa: E402


async def snapshot_state(db) -> str:
    r = (
        await db.execute(
            text(
                """
                SELECT (SELECT count(*) FROM articles),
                       (SELECT count(*) FROM monitoring_snapshots),
                       (SELECT pg_size_pretty(pg_database_size(current_database())))
                """
            )
        )
    ).one()
    return f"articles={r[0]}  snapshots={r[1]}  db={r[2]}"


async def main() -> None:
    async with get_db_context() as db:
        print("清理前:", await snapshot_state(db))

    print()
    print("=== cleanup_old_articles(days=90) ===")
    result = await _cleanup_old_articles_async(90)
    print(f"  {result}")

    print()
    print("=== cleanup_snapshots(keep_days=7) ===")
    async with get_db_context() as db:
        deleted = await cleanup_old_snapshots(db, keep_days=7)
        print(f"  deleted = {deleted}")

    print()
    async with get_db_context() as db:
        print("清理后:", await snapshot_state(db))
        q = text(
            """
            SELECT processing_status, count(*) FROM articles
            GROUP BY 1 ORDER BY 2 DESC
            """
        )
        print("  articles by processing_status:")
        for row in (await db.execute(q)).all():
            print(f"    {str(row[0]):<22} {row[1]:>6}")


asyncio.run(main())
