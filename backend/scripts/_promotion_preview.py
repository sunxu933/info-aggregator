"""One-off: dry-run of the promotion gate -- what would be promoted?

Shows every candidate that passes the three gates, with the article-page
check applied, so the list can be eyeballed before anything is created.

Usage:
    python scripts/_promotion_preview.py [--limit 60]
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

from app.models.source_discovery import (  # noqa: E402
    PROMOTE_MIN_CONFIDENCE,
    PROMOTE_MIN_QUALITY,
    PROMOTE_MIN_RELEVANCE,
)
from app.services.source_discovery.discoverer import SourceDiscoverer  # noqa: E402

URL = "postgresql+asyncpg://postgres:postgres@localhost:5433/info_aggregator"


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=60)
    args = ap.parse_args()

    engine = create_async_engine(URL)
    async with engine.connect() as c:
        r = await c.execute(
            text(
                """
                SELECT id, domain_id, name, url, rss_url, fetch_strategy,
                       confidence, quality_estimate, domain_relevance,
                       discovery_method
                FROM source_discoveries
                WHERE is_promoted IS NOT TRUE
                  AND is_validated
                  AND rejection_reason IS NULL
                  AND confidence >= :c
                  AND quality_estimate >= :q
                  AND domain_relevance >= :r
                ORDER BY domain_relevance DESC, quality_estimate DESC
                LIMIT :lim
                """
            ),
            {
                "c": PROMOTE_MIN_CONFIDENCE,
                "q": PROMOTE_MIN_QUALITY,
                "r": PROMOTE_MIN_RELEVANCE,
                "lim": args.limit,
            },
        )
        rows = r.all()

        print(f"通过三道门槛的候选: {len(rows)}")
        print("id | dom | feed | conf | qual | rel | 名称 | URL")
        for row in rows:
            feed = "RSS" if row[4] else "----"
            article = (
                "  <<文章页,会被拦>>"
                if row[4] is None and SourceDiscoverer._is_article_page(row[3])
                else ""
            )
            print(
                f"{row[0]:>6} | d{row[1]:<3} | {feed} | {row[6]:.2f} | "
                f"{row[7]:.3f} | {row[8]:.3f} | {(row[2] or '')[:30]:<30} | "
                f"{(row[3] or '')[:70]}{article}"
            )
    await engine.dispose()


asyncio.run(main())
