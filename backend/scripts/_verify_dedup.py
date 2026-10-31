"""One-off: verify the enqueue-dedup guard end to end on the real stack.

Runs the scheduler once, then reports:
  - how many sources were queued vs skipped as already-queued
  - the Redis fetch queue depth
  - the pending anchor rows now visible in the database
  - a second scheduler run, which must queue (almost) nothing
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from redis.asyncio import from_url  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.db.base import get_db_context  # noqa: E402
from app.tasks.fetch_tasks import _schedule_fetch_async  # noqa: E402


async def report(tag: str) -> None:
    r = from_url(settings.celery_broker_url, decode_responses=True)
    depth = await r.llen("fetch")
    await r.aclose()
    async with get_db_context() as db:
        q = text(
            """
            SELECT status, count(*) FROM fetch_tasks
            WHERE created_at > now() - interval '10 minutes'
            GROUP BY 1 ORDER BY 2 DESC
            """
        )
        rows = (await db.execute(q)).all()
        statuses = ", ".join(f"{s}={c}" for s, c in rows) or "(none)"
    print(f"  [{tag}] fetch 队列深度 = {depth}   最近新建任务行: {statuses}")


async def main() -> None:
    print("=" * 70)
    print("  第 1 次调度")
    print("=" * 70)
    r1 = await _schedule_fetch_async()
    print(f"  {r1}")
    await report("after run 1")

    print()
    print("=" * 70)
    print("  第 2 次调度（立即重跑：应当几乎全部被判定为'已在队列'而跳过）")
    print("=" * 70)
    r2 = await _schedule_fetch_async()
    print(f"  {r2}")
    await report("after run 2")


asyncio.run(main())
