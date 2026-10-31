"""One-off: fetch-queue arrival rate vs consumption rate, and cache TTL."""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from redis.asyncio import from_url  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.db.base import get_db_context  # noqa: E402


async def main() -> None:
    async with get_db_context() as db:
        print("=" * 72)
        print("  入队 vs 消费 (fetch_tasks 每日)")
        print("=" * 72)
        q = text(
            """
            SELECT date_trunc('day', created_at) AS d,
                   count(*) AS created,
                   count(DISTINCT source_id) AS sources
            FROM fetch_tasks
            WHERE created_at > now() - interval '10 days'
            GROUP BY 1 ORDER BY 1
            """
        )
        rows = (await db.execute(q)).all()
        created = {str(r[0])[:10]: (r[1], r[2]) for r in rows}

        q = text(
            """
            SELECT date_trunc('day', completed_at) AS d,
                   count(*) FILTER (WHERE status='completed') AS done,
                   count(*) FILTER (WHERE status='failed')    AS failed
            FROM fetch_tasks
            WHERE completed_at > now() - interval '10 days'
            GROUP BY 1 ORDER BY 1
            """
        )
        rows = (await db.execute(q)).all()
        done = {str(r[0])[:10]: (r[1], r[2]) for r in rows}

        print(f"  {'日期':<12} {'新建':>7} {'信源':>7} {'完成':>7} {'失败':>7} {'吞吐/新建':>10}")
        for d in sorted(set(created) | set(done)):
            c, s = created.get(d, (0, 0))
            dn, fl = done.get(d, (0, 0))
            ratio = (dn / c) if c else 0
            print(f"  {d:<12} {c:>7} {s:>7} {dn:>7} {fl:>7} {ratio:>9.2f}")

        print()
        q = text(
            """
            SELECT count(*) AS total, sum(c) AS sum_tasks, max(c) AS max_per_source
            FROM (SELECT source_id, count(*) c FROM fetch_tasks GROUP BY source_id) t
            """
        )
        r = (await db.execute(q)).one()
        print(f"  fetch_tasks 总行数 {r[1]}  信源数 {r[0]}  单源最多 {r[2]} 次")

        print()
        print("  卡在 running 的僵尸任务")
        q = text(
            """
            SELECT count(*) AS running, min(created_at) AS oldest,
                   count(*) FILTER (WHERE created_at < now() - interval '1 day') AS older_1d
            FROM fetch_tasks WHERE status='running'
            """
        )
        print("  ", (await db.execute(q)).one())

    r = from_url(settings.redis_url, decode_responses=True)
    print()
    print("=" * 72)
    print("  Redis 缓存 TTL 分布")
    print("=" * 72)
    for prefix in ["dedup:", "llm_score:"]:
        keys = []
        async for k in r.scan_iter(match=f"{prefix}*", count=1000):
            keys.append(k)
        sample = keys[:120]
        no_ttl = has_ttl = 0
        ttls = []
        for k in sample:
            t = await r.ttl(k)
            if t == -1:
                no_ttl += 1
            elif t >= 0:
                has_ttl += 1
                ttls.append(t)
        print(f"  {prefix:<12} 共 {len(keys):>6} keys; 抽样 {len(sample)}")
        print(f"      永不过期(-1) = {no_ttl}    有 TTL = {has_ttl}")
        if ttls:
            print(f"      TTL 范围 {min(ttls)}s ~ {max(ttls)}s")
    await r.aclose()


asyncio.run(main())
