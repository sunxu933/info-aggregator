"""One-off: how much LLM budget is left, and how much is actually being used?

``scoring_daily_limit`` is a hard cap of LLM calls per UTC day. If it is
the binding constraint, then re-ordering the Stage-2 candidate selection
cannot help much -- the budget would still be spent on the same 200
articles per day.
"""
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from redis.asyncio import from_url  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.db.base import get_db_context  # noqa: E402


async def main() -> None:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    r = from_url(settings.redis_url, decode_responses=True)
    count = await r.get(f"llm:calls:{today}")
    ttl = await r.ttl(f"llm:calls:{today}")
    print("=" * 70)
    print("  LLM 日预算")
    print("=" * 70)
    print(f"  scoring_daily_limit = {settings.scoring_daily_limit}")
    print(f"  今天(UTC {today})已用 = {count}  (ttl {ttl}s)")
    if count is not None:
        used = int(count)
        print(f"  剩余额度 = {max(0, settings.scoring_daily_limit - used)}")
        print(f"  用量占比 = {used * 100 // max(settings.scoring_daily_limit, 1)}%")

    print()
    print("  最近 5 天的 llm:calls 计数 (TTL 48h, 所以只保留两天):")
    for d in range(0, 5):
        key = f"llm:calls:{(datetime.now(timezone.utc)).strftime('%Y-%m-%d')}"
        break
    keys = [k async for k in r.scan_iter(match="llm:calls:*")]
    for k in sorted(keys):
        print(f"    {k} = {await r.get(k)}")
    await r.aclose()

    print()
    print("=" * 70)
    print("  阶段二实际产出 vs 预算")
    print("=" * 70)
    async with get_db_context() as db:
        q = text(
            """
            SELECT score_date::date AS d, count(*) AS scored
            FROM articles
            WHERE p2_raw_score IS NOT NULL AND score_date IS NOT NULL
            GROUP BY 1 ORDER BY 1 DESC LIMIT 6
            """
        )
        print("  每日拿到阶段二分数的文章数:")
        for row in (await db.execute(q)).all():
            print(f"    {str(row[0])[:10]:<14}{row[1]:>6}")
        q = text(
            """
            SELECT count(*) FROM articles
            WHERE p2_raw_score IS NOT NULL
              AND updated_at > (now() AT TIME ZONE 'UTC') - interval '24 hours'
            """
        )
        print(f"\n  近 24 小时被阶段二打分的文章数 = {(await db.execute(q)).scalar()}")
        print(f"  日预算 = {settings.scoring_daily_limit}  => 预算够不够覆盖当日新产出?")


asyncio.run(main())
