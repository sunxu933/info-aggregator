"""One-off: cross-tab the candidate pool (relevance x quality x has-feed)."""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

URL = "postgresql+asyncpg://postgres:postgres@localhost:5433/info_aggregator"


async def main() -> None:
    engine = create_async_engine(URL)
    async with engine.connect() as c:
        print("== 全候选池: 相关性 x 有无RSS x 是否已评估 ==")
        r = await c.execute(
            text(
                """
                SELECT (rss_url IS NOT NULL) AS has_feed,
                       (quality_estimate IS NOT NULL) AS assessed,
                       (domain_relevance >= 0.3) AS relevant,
                       count(*)
                FROM source_discoveries
                WHERE is_promoted IS NOT TRUE
                GROUP BY 1,2,3 ORDER BY 1,2,3
                """
            )
        )
        print("has_feed | assessed | relevant | n")
        for row in r:
            print(" | ".join(str(x) for x in row))

        print()
        print("== 已评估且相关(>=0.3) 的候选明细 ==")
        r = await c.execute(
            text(
                """
                SELECT id, domain_id, name, url, rss_url, fetch_strategy,
                       quality_estimate, domain_relevance, discovery_method
                FROM source_discoveries
                WHERE is_promoted IS NOT TRUE
                  AND quality_estimate IS NOT NULL
                  AND domain_relevance >= 0.3
                ORDER BY domain_relevance DESC, quality_estimate DESC
                LIMIT 40
                """
            )
        )
        for row in r:
            feed = "RSS" if row[4] else "----"
            print(
                f"{row[0]:>6} d{row[1]:<3} {feed} q={row[6]} rel={row[7]:.3f} "
                f"{(row[2] or '')[:34]:<34} {(row[3] or '')[:62]}"
            )
    await engine.dispose()


asyncio.run(main())
