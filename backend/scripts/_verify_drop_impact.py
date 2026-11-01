"""One-off: would deleting the tier-A sources actually save scheduling bandwidth?

A tier-A source is "consecutive_failures >= 3 and no output in 30 days".
But the scheduler's own filter may already exclude those:

    or_(
        and_(status == "active", consecutive_failures < SUSPEND_FAILURE_THRESHOLD),
        and_(status == "suspended", last_fetch_at < cooldown_cutoff),
    )

so a source can be tier-A and still be scheduled (suspended + cooldown expired),
or tier-A and already excluded (active + too many failures). This script
runs the *actual* scheduler query over the tier-A set and reports how many
of them are still picked up today.
"""
import asyncio
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.source import Source  # noqa: E402

CANDIDATES = Path(__file__).resolve().parent / "_source_drop_candidates.json"


async def main() -> None:
    rows = json.loads(CANDIDATES.read_text(encoding="utf-8"))
    a_ids = [r["source_id"] for r in rows if r["tier"] == "A"]
    print(f"A 级源: {len(a_ids)} 条")

    async with get_db_context() as db:
        print()
        print("=" * 74)
        print("  A 级源的当前状态分布")
        print("=" * 74)
        q = text(
            f"""
            SELECT s.status, s.is_active, count(*),
                   count(*) FILTER (WHERE s.last_fetch_at IS NULL) AS never,
                   count(*) FILTER (WHERE s.last_fetch_at > now() - interval '7 days') AS recent7
            FROM sources s WHERE s.id IN ({','.join(str(i) for i in a_ids)})
            GROUP BY s.status, s.is_active ORDER BY 3 DESC
            """
        )
        print(f"  {'status':<14}{'is_active':<11}{'条数':>7}{'未抓过':>8}{'7天内抓过':>10}")
        for r in (await db.execute(q)).all():
            print(f"  {str(r[0]):<14}{str(r[1]):<11}{r[2]:>7}{r[3]:>8}{r[4]:>10}")

        # --- run the REAL scheduler filter over the tier-A set ---
        # Imported from production so the口径 can never drift from the code
        # that actually picks sources.
        from app.tasks.fetch_tasks import _crawlable_filter

        print()
        print("=" * 74)
        print("  用调度器自己的筛选条件跑一遍 A 级源")
        print("=" * 74)
        today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        one_hour_ago = datetime.utcnow() - timedelta(hours=1)

        q = text(
            f"""
            SELECT sources.id, sources.name, sources.url, sources.status, sources.is_active,
                   sources.consecutive_failures, sources.fetch_strategy, sources.last_fetch_at::text
            FROM sources WHERE sources.id IN ({','.join(str(i) for i in a_ids)})
              AND sources.is_active
              AND {_crawlable_filter().compile(compile_kwargs={"literal_binds": True})}
              AND (
                sources.status = 'suspended'
                OR sources.last_fetch_at IS NULL
                OR (sources.fetch_strategy = 'rss' AND sources.last_fetch_at < :one_hour)
                OR (sources.fetch_strategy <> 'rss' AND sources.last_fetch_at < :today_start)
              )
            """
        )
        picked = (
            await db.execute(
                q,
                {"one_hour": one_hour_ago, "today_start": today_start},
            )
        ).all()

        print(f"  A 级里**今天仍会被调度**的: {len(picked)} 条")
        if picked:
            print(f"  {'信源':<40}{'status':<12}{'失败':>5}{'策略':<12}URL")
            for r in picked[:15]:
                print(
                    f"  {str(r[1])[:38]:<40}{str(r[3]):<12}{r[5]:>5}"
                    f"{str(r[6]):<12}{str(r[2])[:40]}"
                )
            if len(picked) > 15:
                print(f"  ... 另有 {len(picked) - 15} 条")

        # how many of the tier-A set is suspended (i.e. waiting for cooldown)
        q = text(
            f"""
            SELECT count(*) FILTER (WHERE status='suspended') AS susp,
                   count(*) FILTER (WHERE status='active') AS act
            FROM sources WHERE id IN ({','.join(str(i) for i in a_ids)})
            """
        )
        r = (await db.execute(q)).one()
        print(f"\n  其中 status=suspended {r[0]} 条 / status=active {r[1]} 条")
        print("  (active 的那些已经被 failures>=3 排除, 删了只清库不省带宽;")
        print("   suspended 的要等冷却期到期才会被重新挑中)")


asyncio.run(main())
