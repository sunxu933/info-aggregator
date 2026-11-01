"""One-off: after the source cleanup, what is each domain actually fetching?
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
        for did in (9, 1, 12):
            row = (
                await db.execute(text("SELECT name FROM domains WHERE id=:d"), {"d": did})
            ).first()
            print("=" * 80)
            print(f"  domain {did} ({row[0] if row else '?'}) —— 清理后仍在产文的信源")
            print("=" * 80)
            q = text(
                f"""
                SELECT s.name, s.url, count(a.id) AS arts,
                       round(avg(a.p1_relevance_score)::numeric, 3) AS avg_rel
                FROM sources s
                JOIN articles a ON a.source_id = s.id
                    AND a.fetched_at > now() - interval '14 days'
                WHERE s.domain_id = {did} AND s.is_active
                GROUP BY s.id, s.name, s.url
                ORDER BY arts DESC LIMIT 10
                """
            )
            rows = (await db.execute(q)).all()
            for r in rows:
                print(f"    {str(r[0])[:44]:<46}{r[2]:>5} 篇  均相关 {str(r[3]):>6}")
                print(f"        {str(r[1])[:70]}")

            print("    -- 它们最近的标题 --")
            q = text(
                f"""
                SELECT a.title FROM articles a JOIN sources s ON s.id = a.source_id
                WHERE a.domain_id = {did} AND s.is_active
                  AND a.fetched_at > now() - interval '7 days'
                ORDER BY a.fetched_at DESC LIMIT 14
                """
            )
            for r in (await db.execute(q)).all():
                print(f"        {str(r[0])[:74]}")
            print()


asyncio.run(main())
