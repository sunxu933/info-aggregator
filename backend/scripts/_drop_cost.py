"""One-off: how much worker time do the tier-A sources actually burn?

Counts the fetch attempts (fetch_tasks rows) against the tier-A set over
the last 7 days, which is the real bandwidth cost -- a source that is
scheduled every day and fails every time produces no articles but still
occupies a fetch slot for its full duration.
"""
import asyncio
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402

CANDIDATES = Path(__file__).resolve().parent / "_source_drop_candidates.json"


async def main() -> None:
    rows = json.loads(CANDIDATES.read_text(encoding="utf-8"))
    a_ids = [r["source_id"] for r in rows if r["tier"] == "A"]
    ids = ",".join(str(i) for i in a_ids)

    async with get_db_context() as db:
        print("=" * 76)
        print("  A 级源的真实抓取开销 (近 7 天)")
        print("=" * 76)
        q = text(
            f"""
            SELECT count(*) AS attempts,
                   count(*) FILTER (WHERE status='failed') AS failed,
                   count(*) FILTER (WHERE status='completed') AS done,
                   round(avg(extract(epoch FROM (completed_at - started_at)))::numeric, 1) AS avg_s
            FROM fetch_tasks WHERE source_id IN ({ids})
              AND created_at > now() - interval '7 days'
            """
        )
        r = (await db.execute(q)).one()
        attempts, failed, done, avg_s = r
        print(f"  抓取尝试次数   : {attempts}")
        print(f"    失败        : {failed}")
        print(f"    完成        : {done}")
        print(f"  单次平均耗时   : {avg_s or '-'} 秒")
        if attempts and avg_s:
            hours = attempts * float(avg_s) / 3600
            print(f"  => 近 7 天占用 worker 时间 ≈ {hours:.1f} 小时")
            print(f"  => 平均每天     ≈ {hours / 7:.1f} 小时")

        # compare with the whole pool
        q = text(
            """
            SELECT count(*), round(avg(extract(epoch FROM (completed_at - started_at)))::numeric, 1)
            FROM fetch_tasks
            WHERE created_at > now() - interval '7 days'
              AND completed_at IS NOT NULL AND started_at IS NOT NULL
            """
        )
        r = (await db.execute(q)).one()
        print()
        print(f"  对照: 全池近 7 天抓取 {r[0]} 次, 平均 {r[1]} 秒")
        if attempts and r[0]:
            print(f"  => A 级源占全部抓取次数的 {attempts * 100 // r[0]}%")

        # what the pool looks like after the drop
        q = text(
            f"""
            SELECT count(*) FROM fetch_tasks
            WHERE source_id IN ({ids})
              AND created_at > now() - interval '7 days'
              AND status='failed'
            """
        )
        failed_rows = (await db.execute(q)).scalar()
        print()
        print(f"  其中失败 {failed_rows} 次 —— 这些抓取纯粹是浪费。")


asyncio.run(main())
