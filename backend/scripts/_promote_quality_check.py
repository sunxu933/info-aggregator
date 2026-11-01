"""One-off: are the 7,215 validated-but-unpromoted discoveries good enough
to promote, or would promoting them just add junk sources?

Checks the quality signals that are already stored on them.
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
        print("=" * 78)
        print("  已验证但未提升的发现: 质量信号")
        print("=" * 78)
        q = text(
            """
            SELECT count(*) AS total,
                   count(quality_estimate) AS has_quality,
                   round(avg(quality_estimate)::numeric, 3) AS avg_q,
                   round(min(quality_estimate)::numeric, 3) AS min_q,
                   round(max(quality_estimate)::numeric, 3) AS max_q,
                   count(authority_estimate) AS has_auth,
                   round(avg(authority_estimate)::numeric, 1) AS avg_a,
                   count(*) FILTER (WHERE quality_estimate >= 0.6) AS q_above,
                   count(*) FILTER (WHERE authority_estimate >= 60) AS a_above
            FROM source_discoveries
            WHERE is_validated AND NOT is_promoted
            """
        )
        r = (await db.execute(q)).one()
        print(f"  总数 {r[0]}")
        print(f"  有 quality_estimate : {r[1]}  均值 {r[2]}  区间 [{r[3]}, {r[4]}]")
        print(f"  有 authority_estimate: {r[5]}  均值 {r[6]}")
        print(f"  quality >= 0.6      : {r[7]}")
        print(f"  authority >= 60     : {r[8]}")

        print()
        print("=" * 78)
        print("  按 discovery_method 看 quality_estimate 覆盖率")
        print("=" * 78)
        q = text(
            """
            SELECT discovery_method, count(*), count(quality_estimate),
                   round(avg(quality_estimate)::numeric, 3)
            FROM source_discoveries
            WHERE is_validated AND NOT is_promoted
            GROUP BY 1 ORDER BY 2 DESC
            """
        )
        for r in (await db.execute(q)).all():
            print(f"  {str(r[0]):<20}{r[1]:>6} 条   有质量分 {r[2]:>6}   均值 {str(r[3])}")

        print()
        print("=" * 78)
        print("  样本: quality_estimate 最高的几条 (看它们是不是像样的信源)")
        print("=" * 78)
        q = text(
            """
            SELECT name, url, quality_estimate, authority_estimate, discovery_method
            FROM source_discoveries
            WHERE is_validated AND NOT is_promoted AND quality_estimate IS NOT NULL
            ORDER BY quality_estimate DESC LIMIT 12
            """
        )
        for r in (await db.execute(q)).all():
            print(f"  q={str(r[2]):<6} a={str(r[3]):<6} {str(r[1])[:50]:<52}{str(r[0])[:34]}")

        print()
        print("=" * 78)
        print("  已提升的 1,442 条 web_crawl 是什么 (对照组)")
        print("=" * 78)
        q = text(
            """
            SELECT count(*), round(avg(quality_estimate)::numeric, 3),
                   count(*) FILTER (WHERE quality_estimate IS NULL)
            FROM source_discoveries
            WHERE is_promoted AND discovery_method = 'web_crawl'
            """
        )
        r = (await db.execute(q)).one()
        print(f"  已提升 web_crawl: {r[0]} 条, 平均 quality_estimate {r[1]}, 无质量分 {r[2]}")


asyncio.run(main())
