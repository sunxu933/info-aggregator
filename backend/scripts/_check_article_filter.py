"""One-off: how would the article-page filter judge the live source pool?

The 395 active sources are known to work (they produce articles), so the
filter must not classify any of them as an article page. This script is the
regression check for that rule.

Usage:
    python scripts/_check_article_filter.py
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

from app.services.source_discovery.discoverer import SourceDiscoverer  # noqa: E402

URL = "postgresql+asyncpg://postgres:postgres@localhost:5433/info_aggregator"


async def main() -> None:
    engine = create_async_engine(URL)
    async with engine.connect() as c:
        r = await c.execute(
            text(
                """
                SELECT id, domain_id, name, url
                FROM sources
                WHERE is_active AND status = 'active'
                ORDER BY id
                """
            )
        )
        rows = r.all()

        blocked = [
            row for row in rows if SourceDiscoverer._is_article_page(row[3])
        ]
        print(f"active sources: {len(rows)}  flagged as article pages: {len(blocked)}")
        for row in blocked:
            print(f"  {row[0]:>5} d{row[1]:<3} {(row[2] or '')[:30]:<30} {row[3]}")

        print()
        r = await c.execute(
            text(
                """
                SELECT id, domain_id, name, url
                FROM source_discoveries
                WHERE is_promoted IS NOT TRUE
                  AND quality_estimate IS NOT NULL
                  AND domain_relevance >= 0.3
                ORDER BY id
                """
            )
        )
        rows = r.all()
        flagged = [row for row in rows if SourceDiscoverer._is_article_page(row[3])]
        print(
            f"relevant+assessed candidates: {len(rows)}  "
            f"flagged as article pages: {len(flagged)}"
        )
        for row in flagged:
            print(f"  {row[0]:>6} d{row[1]:<3} {(row[2] or '')[:30]:<30} {row[3]}")
    await engine.dispose()


asyncio.run(main())
