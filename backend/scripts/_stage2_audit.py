"""One-off: why does Stage 2 only cover a fraction of the articles?

Hypothesis: the Stage-2 candidate query has NO date window and a hard
``limit(candidate_count=100)`` per domain, ordered by ``p1_raw_score DESC``.
So a domain that has accumulated thousands of old ``stage1_completed``
articles keeps re-scoring the same high-scoring old ones, and brand-new
articles never make it into the LLM ranking.
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402


async def main() -> None:
    async with get_db_context() as db:
        print("=" * 74)
        print("  阶段二选中的文章是什么日期?")
        print("=" * 74)
        q = text(
            """
            SELECT score_date, count(*) AS n,
                   count(*) FILTER (WHERE p2_raw_score IS NOT NULL) AS p2
            FROM articles
            WHERE processing_status IN ('stage1_completed','completed')
              AND score_date IS NOT NULL
            GROUP BY 1 ORDER BY 1
            """
        )
        print(f"  {'score_date':<14}{'总数':>8}{'有p2':>8}{'覆盖率':>9}")
        for row in (await db.execute(q)).all():
            rate = f"{row[2]*100//max(row[1],1)}%"
            print(f"  {str(row[0])[:10]:<14}{row[1]:>8}{row[2]:>8}{rate:>9}")

        print()
        print("=" * 74)
        print("  每个 domain 的 stage1_completed 积压 vs 阶段二实际处理量")
        print("=" * 74)
        q = text(
            """
            SELECT d.id, d.name,
                   count(*) FILTER (WHERE a.processing_status='stage1_completed') AS stuck,
                   count(*) FILTER (WHERE a.p2_raw_score IS NOT NULL) AS scored,
                   max(a.score_date) FILTER (WHERE a.p2_raw_score IS NOT NULL) AS last_scored_date
            FROM domains d LEFT JOIN articles a ON a.domain_id = d.id
            GROUP BY d.id, d.name ORDER BY d.id
            """
        )
        print(f"  {'domain':<4}{'名称':<18}{'卡住的':>8}{'有p2':>8}  最后被精排的日期")
        for row in (await db.execute(q)).all():
            print(f"  {row[0]:<4}{str(row[1])[:16]:<18}{row[2]:>8}{row[3]:>8}  {row[4]}")

        print()
        print("=" * 74)
        print("  如果按'只取最新评分日'选文, 每天还需要精排多少篇?")
        print("=" * 74)
        q = text(
            """
            SELECT a.domain_id, a.score_date, count(*) AS n
            FROM articles a
            WHERE a.processing_status='stage1_completed'
            GROUP BY 1,2 ORDER BY 2 DESC LIMIT 12
            """
        )
        for row in (await db.execute(q)).all():
            print(f"    domain={row[0]:<4} score_date={str(row[1])[:10]:<12} {row[2]:>6} 篇待精排")
        print()
        print("  => 阶段二每轮每域只取 100 篇(按 p1 分数降序, 不限日期):")
        print("     积压 > 100 篇的日期会被老文章永久霸占配额, 新文章排不进去。")


asyncio.run(main())
