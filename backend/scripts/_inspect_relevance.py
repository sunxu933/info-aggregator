"""One-off: inspect assessed candidates for one domain (relevance debug)."""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

URL = "postgresql+asyncpg://postgres:postgres@localhost:5433/info_aggregator"


async def main() -> None:
    domain_id = int(sys.argv[1]) if len(sys.argv) > 1 else 12
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else 25
    engine = create_async_engine(URL)
    async with engine.connect() as c:
        r = await c.execute(
            text("SELECT keywords FROM domains WHERE id = :d"), {"d": domain_id}
        )
        print("keywords:", r.scalar())

        r = await c.execute(
            text(
                """
                SELECT id, name, url, confidence, quality_estimate,
                       domain_relevance, discovery_method,
                       left(coalesce(description,''), 60)
                FROM source_discoveries
                WHERE domain_id = :d AND quality_estimate IS NOT NULL
                ORDER BY quality_estimate DESC NULLS LAST
                LIMIT :lim
                """
            ),
            {"d": domain_id, "lim": limit},
        )
        print("\nid | rel | q | conf | method | name | url")
        for row in r:
            print(
                f"{row[0]} | {row[5]} | {row[4]} | {row[3]} | {row[6]} | "
                f"{(row[1] or '')[:36]} | {(row[2] or '')[:60]}"
            )

        r = await c.execute(
            text(
                """
                SELECT count(*),
                       count(*) FILTER (WHERE domain_relevance > 0),
                       round(max(domain_relevance)::numeric, 3),
                       round(avg(domain_relevance)::numeric, 3),
                       round(max(quality_estimate)::numeric, 3),
                       round(avg(quality_estimate)::numeric, 3)
                FROM source_discoveries
                WHERE domain_id = :d AND quality_estimate IS NOT NULL
                """
            ),
            {"d": domain_id},
        )
        row = r.first()
        print(
            f"\nassessed={row[0]} rel>0={row[1]} max_rel={row[2]} avg_rel={row[3]} "
            f"max_q={row[4]} avg_q={row[5]}"
        )
    await engine.dispose()


asyncio.run(main())
