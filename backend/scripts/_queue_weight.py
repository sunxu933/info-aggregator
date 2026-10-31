"""One-off: measure the Redis/Celery queue backlog and cache weight."""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from redis.asyncio import from_url  # noqa: E402

from app.core.config import settings  # noqa: E402


async def main() -> None:
    r = from_url(settings.celery_broker_url, decode_responses=True)
    print("=" * 66)
    print(f"  Celery 队列积压 (broker = {settings.celery_broker_url})")
    print("=" * 66)
    total = 0
    for q in ["fetch", "scoring", "discovery", "celery", "default"]:
        n = await r.llen(q)
        total += n
        print(f"  queue {q:<12} {n:>8}")
    print(f"  {'合计':<14} {total:>8}")
    await r.aclose()

    r = from_url(settings.redis_url, decode_responses=True)

    print()
    print("=" * 66)
    print("  Redis 内存占用")
    print("=" * 66)
    info = await r.info("memory")
    print(f"  used_memory_human      : {info.get('used_memory_human')}")
    print(f"  used_memory_peak_human : {info.get('used_memory_peak_human')}")
    print(f"  maxmemory_human        : {info.get('maxmemory_human')}")

    print()
    print("=" * 66)
    print("  Redis key 空间 (db0 主库)")
    print("=" * 66)
    keys = await r.keys("*")
    buckets: dict[str, int] = {}
    for k in keys:
        prefix = k.split(":")[0] if ":" in k else k
        buckets[prefix] = buckets.get(prefix, 0) + 1
    for k, v in sorted(buckets.items(), key=lambda x: -x[1])[:15]:
        print(f"  {k:<24} {v:>7} keys")

    print()
    print("  各 db 的 key 数")
    for db in range(4):
        url = settings.redis_url.rsplit("/", 1)[0] + f"/{db}"
        conn = from_url(url, decode_responses=True)
        n = len(await conn.keys("*"))
        await conn.aclose()
        print(f"  db{db}: {n} keys  ({url})")

    await r.aclose()


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
