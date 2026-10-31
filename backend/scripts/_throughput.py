"""One-off: measure the fetch throughput and the duplication factor.

Before the enqueue-dedup guard the same source was queued over and over
(26 copies on average, up to 36), so a day of "completed" task rows could
correspond to far fewer distinct sources actually being refreshed.
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402


async def main() -> None:
    async with get_db_context() as db:
        print("=" * 66)
        print("  近 8 小时: 完成的任务行 vs 实际刷新的不同信源")
        print("=" * 66)
        q = text(
            """
            SELECT date_trunc('hour', completed_at) AS h,
                   count(*) FILTER (WHERE status='completed') AS done,
                   count(DISTINCT source_id) FILTER (WHERE status='completed') AS src,
                   count(*) FILTER (WHERE status='failed') AS failed
            FROM fetch_tasks
            WHERE completed_at > (now() AT TIME ZONE 'UTC') - interval '8 hours'
            GROUP BY 1 ORDER BY 1
            """
        )
        print(f"  {'小时':<20}{'完成':>7}{'不同信源':>10}{'失败':>7}{'重复倍数':>10}")
        for r in (await db.execute(q)).all():
            dup = round(r[1] / r[2], 2) if r[2] else 0
            print(f"  {str(r[0])[:19]:<20}{r[1]:>7}{r[2]:>10}{r[3]:>7}{dup:>10}")

        print()
        print("=" * 66)
        print("  每日: 任务行 vs 不同信源 (重复倍数 = 冗余抓取量)")
        print("=" * 66)
        q = text(
            """
            SELECT date_trunc('day', created_at) AS d,
                   count(*) AS rows,
                   count(DISTINCT source_id) AS srcs
            FROM fetch_tasks
            WHERE created_at > (now() AT TIME ZONE 'UTC') - interval '12 days'
            GROUP BY 1 ORDER BY 1
            """
        )
        print(f"  {'日期':<22}{'任务行':>8}{'不同信源':>10}{'重复倍数':>10}")
        for r in (await db.execute(q)).all():
            dup = round(r[1] / r[2], 2) if r[2] else 0
            print(f"  {str(r[0])[:10]:<22}{r[1]:>8}{r[2]:>10}{dup:>10}")

        print()
        print("=" * 66)
        print("  pending 锚点行 (排队中, 此前在库里完全不可见)")
        print("=" * 66)
        q = text(
            """
            SELECT count(*) AS pending,
                   count(DISTINCT source_id) AS sources,
                   count(*) FILTER (WHERE created_at < now() - interval '2 hours') AS stale
            FROM fetch_tasks WHERE status = 'pending'
            """
        )
        r = (await db.execute(q)).one()
        print(f"  pending 行 {r[0]} 条, 覆盖 {r[1]} 个信源, 其中超时僵尸 {r[2]} 条")


asyncio.run(main())
