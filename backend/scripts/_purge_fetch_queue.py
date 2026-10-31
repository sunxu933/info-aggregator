"""One-off: purge the stale Celery fetch backlog (pre-dedup-guard).

The 43,484 queued messages are all "fetch source X" tasks. Before the
enqueue-dedup guard, the same source was re-queued every 15 minutes, so the
queue was ~26x oversubscribed. After the guard the scheduler re-queues only
what is actually due (~1 source per source), so dropping the stale backlog
loses nothing: the scheduler re-creates the work within one tick.
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from redis.asyncio import from_url  # noqa: E402

from app.core.config import settings  # noqa: E402


async def main() -> None:
    r = from_url(settings.celery_broker_url, decode_responses=True)
    print("清空前:")
    for q in ["fetch", "scoring", "discovery", "celery", "default"]:
        print(f"  {q:<12} {await r.llen(q):>8}")

    removed = await r.llen("fetch")
    await r.delete("fetch")
    print(f"\n  已删除 fetch 队列 {removed} 条陈旧消息")
    print("清空后:")
    for q in ["fetch", "scoring", "discovery", "celery", "default"]:
        print(f"  {q:<12} {await r.llen(q):>8}")
    await r.aclose()


asyncio.run(main())
