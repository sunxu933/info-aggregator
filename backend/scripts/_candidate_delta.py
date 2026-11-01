"""One-off: how many sources does the scheduler pick per day, before/after
the tier-A drop? Uses the production ``_crawlable_filter`` so the number
cannot drift from the code that actually schedules.
"""
import asyncio
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.tasks.fetch_tasks import _crawlable_filter  # noqa: E402


async def main() -> None:
    today = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    one_h = datetime.utcnow() - timedelta(hours=1)
    filt = _crawlable_filter().compile(compile_kwargs={"literal_binds": True})

    async with get_db_context() as db:
        base = f"""
            AND {filt}
            AND (sources.status='suspended' OR sources.last_fetch_at IS NULL
                 OR (sources.fetch_strategy='rss' AND sources.last_fetch_at < :oh)
                 OR (sources.fetch_strategy<>'rss' AND sources.last_fetch_at < :ts))
        """
        q = text(f"SELECT count(*) FROM sources WHERE sources.is_active {base}")
        after = (await db.execute(q, {"oh": one_h, "ts": today})).scalar()

        q = text(f"SELECT count(*) FROM sources WHERE 1=1 {base}")
        before = (await db.execute(q, {"oh": one_h, "ts": today})).scalar()

        print("=" * 70)
        print("  调度器今天会挑中的信源数")
        print("=" * 70)
        print(f"  剔除前 (全部信源)   : {before}")
        print(f"  剔除后 (active 源)  : {after}")
        print(f"  减少                : {before - after} ({100 * (before - after) // max(before, 1)}%)")

        q = text(
            "SELECT fetch_strategy, count(*) FROM sources WHERE is_active GROUP BY 1"
        )
        print(f"\n  剩余 active 按抓取策略: {dict((await db.execute(q)).all())}")

        q = text(
            """
            SELECT d.id, d.name, count(s.id) AS active,
                   count(s.id) FILTER (WHERE s.consecutive_failures < 5) AS crawlable
            FROM domains d LEFT JOIN sources s ON s.domain_id = d.id AND s.is_active
            GROUP BY d.id, d.name ORDER BY d.id
            """
        )
        print(f"\n  {'域':<5}{'名称':<22}{'active':>8}{'可抓':>7}")
        for r in (await db.execute(q)).all():
            print(f"  {r[0]:<5}{str(r[1])[:20]:<22}{r[2]:>8}{r[3]:>7}")


asyncio.run(main())
