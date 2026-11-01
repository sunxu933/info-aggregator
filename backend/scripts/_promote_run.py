"""One-off: run the promotion step and report exactly what was created.

    python scripts/_promote_run.py [--min-quality 0.55] [--min-relevance 0.3]
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import engine  # noqa: E402
from app.db.base import get_db_context  # noqa: E402
from app.services.source_discovery.discoverer import SourceDiscoverer  # noqa: E402


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-quality", type=float, default=0.55)
    ap.add_argument("--min-relevance", type=float, default=0.3)
    ap.add_argument("--min-confidence", type=float, default=0.6)
    args = ap.parse_args()

    async with get_db_context() as db:
        discoverer = SourceDiscoverer(session=db)
        try:
            promoted = await discoverer.batch_promote(
                min_confidence=args.min_confidence,
                min_quality=args.min_quality,
                min_relevance=args.min_relevance,
            )
            await db.commit()
            print(f"promoted {len(promoted)} sources", flush=True)
            for s in promoted:
                print(
                    f"  [{s.domain_id}] id={s.id} {(s.name or '')[:40]:<40} "
                    f"{(s.url or '')[:66]} q={s.quality_score} "
                    f"c={s.discovery_confidence}",
                    flush=True,
                )
        finally:
            await discoverer.close()

    async with engine.connect() as c:
        r = await c.execute(
            text(
                """
                SELECT domain_id, count(*), count(rss_url)
                FROM sources WHERE is_active AND status = 'active'
                GROUP BY domain_id ORDER BY domain_id
                """
            )
        )
        print("\n现役信源 (domain | active | with_rss):")
        for row in r:
            print("  " + " | ".join(str(x) for x in row))


asyncio.run(main())
