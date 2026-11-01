"""One-off: quality distribution + feed coverage for candidates and sources."""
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
        print("== 已评估候选的 quality_estimate 分布 (全部 / 相关) ==")
        r = await c.execute(
            text(
                """
                SELECT
                  count(*) FILTER (WHERE quality_estimate < 0.45),
                  count(*) FILTER (WHERE quality_estimate >= 0.45 AND quality_estimate < 0.5),
                  count(*) FILTER (WHERE quality_estimate >= 0.5  AND quality_estimate < 0.55),
                  count(*) FILTER (WHERE quality_estimate >= 0.55 AND quality_estimate < 0.6),
                  count(*) FILTER (WHERE quality_estimate >= 0.6  AND quality_estimate < 0.65),
                  count(*) FILTER (WHERE quality_estimate >= 0.65),
                  count(*)
                FROM source_discoveries
                WHERE is_promoted IS NOT TRUE AND quality_estimate IS NOT NULL
                """
            )
        )
        row = r.first()
        print("  <0.45 | 0.45-0.5 | 0.5-0.55 | 0.55-0.6 | 0.6-0.65 | >=0.65 | total")
        print("  " + " | ".join(str(x) for x in row))

        r = await c.execute(
            text(
                """
                SELECT
                  count(*) FILTER (WHERE quality_estimate < 0.45),
                  count(*) FILTER (WHERE quality_estimate >= 0.45 AND quality_estimate < 0.5),
                  count(*) FILTER (WHERE quality_estimate >= 0.5  AND quality_estimate < 0.55),
                  count(*) FILTER (WHERE quality_estimate >= 0.55 AND quality_estimate < 0.6),
                  count(*) FILTER (WHERE quality_estimate >= 0.6  AND quality_estimate < 0.65),
                  count(*) FILTER (WHERE quality_estimate >= 0.65),
                  count(*)
                FROM source_discoveries
                WHERE is_promoted IS NOT TRUE AND quality_estimate IS NOT NULL
                  AND domain_relevance >= 0.3
                """
            )
        )
        row = r.first()
        print("  相关候选同上: " + " | ".join(str(x) for x in row))

        print()
        print("== 现役信源: 有无 rss_url ==")
        r = await c.execute(
            text(
                """
                SELECT domain_id, count(*), count(rss_url),
                       count(*) FILTER (WHERE fetch_strategy = 'rss')
                FROM sources
                WHERE is_active AND status = 'active'
                GROUP BY domain_id ORDER BY domain_id
                """
            )
        )
        print("domain | active | with_rss | strategy_rss")
        for row in r:
            print(" | ".join(str(x) for x in row))

        print()
        print("== 现役信源里 domain_relevance 的分布(提升时写入) ==")
        r = await c.execute(
            text(
                """
                SELECT count(*),
                       count(*) FILTER (WHERE discovery_metadata::jsonb ->> 'domain_relevance' IS NOT NULL),
                       round(avg((discovery_metadata::jsonb ->> 'domain_relevance')::numeric), 3)
                FROM sources WHERE is_active AND status = 'active'
                """
            )
        )
        row = r.first()
        print(f"  active={row[0]} with_relevance_key={row[1]} avg={row[2]}")

        print()
        print("== 现役信源的平均文章产出(近30天) ==")
        r = await c.execute(
            text(
                """
                SELECT s.id, s.domain_id, s.name, left(s.url, 50) AS url,
                       count(a.id) AS articles
                FROM sources s
                LEFT JOIN articles a
                       ON a.source_id = s.id
                      AND a.fetched_at > now() - interval '30 days'
                WHERE s.is_active AND s.status = 'active'
                GROUP BY s.id, s.domain_id, s.name, s.url
                ORDER BY articles DESC
                LIMIT 12
                """
            )
        )
        for row in r:
            print(f"  {row[0]:>5} d{row[1]:<3} {row[3]:<52} {row[2]:<24} {row[4]}")
    await engine.dispose()


asyncio.run(main())
