"""One-off: is the Top20 content actually on-topic for its domain?

The repaired pipeline produces a well-formed Top20, but domain 1
(房产科技 PropTech) was filled with legal news from 正义网 and an
electronics forum. That smells like a *source-pool* problem rather than a
scoring problem, so measure the source composition per domain.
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
        print("=" * 74)
        print("  每个域: 信源数 / 可抓信源 / 近 7 天文章数")
        print("=" * 74)
        q = text(
            """
            SELECT d.id, d.name,
                   count(DISTINCT s.id) AS sources,
                   count(DISTINCT s.id) FILTER (WHERE s.consecutive_failures < 3) AS ok_sources,
                   count(DISTINCT a.id) FILTER (WHERE a.fetched_at > now() - interval '7 days') AS articles
            FROM domains d
            LEFT JOIN sources s ON s.domain_id = d.id
            LEFT JOIN articles a ON a.domain_id = d.id
            GROUP BY d.id, d.name ORDER BY d.id
            """
        )
        print(f"  {'域':<5}{'名称':<20}{'信源':>6}{'可抓':>6}{'7天文章':>9}")
        for r in (await db.execute(q)).all():
            print(f"  {r[0]:<5}{str(r[1])[:18]:<20}{r[2]:>6}{r[3]:>6}{r[4]:>9}")

        print()
        print("=" * 74)
        print("  各域近 7 天产文最多的信源 (看主题是否对得上)")
        print("=" * 74)
        for did in (1, 9, 12):
            row = (await db.execute(text("SELECT name FROM domains WHERE id=:d"), {"d": did})).first()
            print(f"  --- domain {did} ({row[0] if row else '?'}) ---")
            q = text(
                f"""
                SELECT s.name, count(a.id) AS arts
                FROM sources s
                LEFT JOIN articles a ON a.source_id = s.id
                    AND a.fetched_at > now() - interval '7 days'
                WHERE s.domain_id = {did}
                GROUP BY s.id, s.name ORDER BY arts DESC LIMIT 6
                """
            )
            for r in (await db.execute(q)).all():
                print(f"     {r[1]:>5} 篇  {str(r[0])[:46]}")


asyncio.run(main())
