"""One-off: source-pool topic analysis per domain.

The Top20 pipeline now works, but its *content* is off-topic for some
domains (房产科技 PropTech was filled with legal news from 正义网). That is
a source-pool problem, not a scoring problem.

This measures, per source, over the recent window:
  * how many articles it produced;
  * the average stage-1 relevance of those articles (the pipeline already
    computes this against the domain's own semantic config);
  * whether any of its articles ever reached Top20;
  * crawl health.

Everything is read-only.
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402

WINDOW = "30 days"


async def main() -> None:
    async with get_db_context() as db:
        print("=" * 84)
        print(f"  1. p1_relevance_score 分布 (近 {WINDOW} 的文章) -- 用它定'跑题'阈值")
        print("=" * 84)
        q = text(
            """
            SELECT width_bucket(p1_relevance_score, 0, 1.0, 10) AS b,
                   count(*),
                   round(min(p1_relevance_score)::numeric, 3),
                   round(max(p1_relevance_score)::numeric, 3)
            FROM articles
            WHERE fetched_at > now() - interval '30 days'
              AND p1_relevance_score IS NOT NULL
            GROUP BY b ORDER BY b
            """
        )
        print(f"  {'区间':<16}{'篇数':>8}{'最小':>8}{'最大':>8}")
        for r in (await db.execute(q)).all():
            print(f"  [{r[2]:>5},{r[3]:>5}) {r[1]:>8}")

        q = text(
            """
            SELECT round(avg(p1_relevance_score)::numeric, 3),
                   round(percentile_cont(0.1) WITHIN GROUP (ORDER BY p1_relevance_score)::numeric, 3),
                   round(percentile_cont(0.25) WITHIN GROUP (ORDER BY p1_relevance_score)::numeric, 3),
                   round(percentile_cont(0.5) WITHIN GROUP (ORDER BY p1_relevance_score)::numeric, 3)
            FROM articles
            WHERE fetched_at > now() - interval '30 days' AND p1_relevance_score IS NOT NULL
            """
        )
        r = (await db.execute(q)).one()
        print(f"\n  整体: 均值 {r[0]}  p10 {r[1]}  p25 {r[2]}  中位 {r[3]}")

        print()
        print("=" * 84)
        print("  2. 每个域的信源池构成")
        print("=" * 84)
        q = text(
            """
            SELECT d.id, d.name,
                   count(DISTINCT s.id) AS sources,
                   count(DISTINCT s.id) FILTER (WHERE s.consecutive_failures >= 3) AS failing,
                   count(DISTINCT s.id) FILTER (WHERE s.last_crawl_at IS NULL) AS never_crawled,
                   count(DISTINCT a.id) AS articles,
                   round(avg(a.p1_relevance_score)::numeric, 3) AS avg_rel
            FROM domains d
            LEFT JOIN sources s ON s.domain_id = d.id
            LEFT JOIN articles a ON a.source_id = s.id AND a.fetched_at > now() - interval '30 days'
            GROUP BY d.id, d.name ORDER BY d.id
            """
        )
        print(f"  {'域':<5}{'名称':<20}{'信源':>6}{'失败>=3':>8}{'未抓过':>7}{'30天文章':>9}{'均相关':>7}")
        for r in (await db.execute(q)).all():
            print(
                f"  {r[0]:<5}{str(r[1])[:18]:<20}{r[2]:>6}{r[3] or 0:>8}{r[4] or 0:>7}"
                f"{r[5] or 0:>9}{str(r[6] or '-'):>7}"
            )

        print()
        print("=" * 84)
        print("  3. 产出最多的信源: 跑题的还是对题的? (按域)")
        print("=" * 84)
        for did in (1, 9, 12):
            row = (
                await db.execute(text("SELECT name FROM domains WHERE id=:d"), {"d": did})
            ).first()
            print(f"  --- domain {did} ({row[0] if row else '?'}) ---")
            q = text(
                f"""
                SELECT s.id, s.name, s.url, s.status, s.consecutive_failures,
                       count(a.id) AS arts,
                       round(avg(a.p1_relevance_score)::numeric, 3) AS avg_rel,
                       count(a.id) FILTER (WHERE a.is_top20) AS top20_hits,
                       max(a.fetched_at)::text AS last_fetch
                FROM sources s
                LEFT JOIN articles a ON a.source_id = s.id
                    AND a.fetched_at > now() - interval '30 days'
                WHERE s.domain_id = {did}
                GROUP BY s.id, s.name, s.url, s.status, s.consecutive_failures
                ORDER BY arts DESC, avg_rel ASC NULLS LAST
                LIMIT 12
                """
            )
            print(f"     {'信源':<34}{'篇':>5}{'均相关':>8}{'Top20':>7}{'失败':>6}  名称")
            for r in (await db.execute(q)).all():
                print(
                    f"     {str(r[1])[:32]:<34}{r[5]:>5}{str(r[6] or '-'):>8}{r[7]:>7}{r[4]:>6}"
                    f"  {str(r[2])[:52]}"
                )


asyncio.run(main())
