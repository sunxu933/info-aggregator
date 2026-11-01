"""One-off: why do validated discoveries never get promoted?

``batch_promote`` filters on ``SourceDiscovery.confidence >= min_confidence``
(0.6 by default). This measures the confidence distribution of pending
discoveries, by discovery method.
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
        print("  SourceDiscovery.confidence 分布")
        print("=" * 78)
        q = text(
            """
            SELECT discovery_method, is_promoted, count(*),
                   round(min(confidence)::numeric, 3),
                   round(max(confidence)::numeric, 3),
                   round(avg(confidence)::numeric, 3),
                   count(*) FILTER (WHERE confidence >= 0.6) AS above
            FROM source_discoveries
            GROUP BY 1, 2 ORDER BY 1, 2
            """
        )
        print(
            f"  {'method':<20}{'promoted':<10}{'条数':>7}{'min':>8}{'max':>8}{'avg':>8}{'>=0.6':>8}"
        )
        for r in (await db.execute(q)).all():
            print(
                f"  {str(r[0]):<20}{str(r[1]):<10}{r[2]:>7}{str(r[3]):>8}{str(r[4]):>8}"
                f"{str(r[5]):>8}{r[6]:>8}"
            )

        print()
        print("=" * 78)
        print("  其它 promote 条件: rss_url / fetch_strategy")
        print("=" * 78)
        q = text(
            """
            SELECT discovery_method,
                   count(*) FILTER (WHERE rss_url IS NOT NULL) AS has_rss,
                   count(*) FILTER (WHERE fetch_strategy IN ('web_scrape','search','api','rss')) AS ok_strategy,
                   count(*) AS total
            FROM source_discoveries WHERE NOT is_promoted
            GROUP BY 1
            """
        )
        for r in (await db.execute(q)).all():
            print(f"  {str(r[0]):<20} 共 {r[3]:>6}  有rss_url {r[1]:>6}  策略命中 {r[2]:>6}")


asyncio.run(main())
