"""One-off: run the full discovery loop against the real database.

    search by domain keywords -> validate (quality + topical relevance)
    -> promote the candidates that pass all three gates

Usage:
    python scripts/_discovery_loop.py --domain 12 [--search-limit 60] [--no-search]

Every step prints what it did, so the run can be audited afterwards.
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import engine  # noqa: E402
from app.models.domain import Domain  # noqa: E402
from app.services.source_discovery.discoverer import SourceDiscoverer  # noqa: E402
from app.services.source_discovery.domain_relevance import (  # noqa: E402
    DOMAIN_RELEVANCE_PROMOTE_THRESHOLD,
    QUALITY_PROMOTE_THRESHOLD,
)
from app.tasks.discovery_tasks import _validate_sources_async  # noqa: E402


async def domain_keywords(domain_id: int) -> tuple[str, list[str]]:
    async with engine.connect() as c:
        r = await c.execute(
            text("SELECT name, keywords FROM domains WHERE id = :d"),
            {"d": domain_id},
        )
        row = r.first()
    if not row:
        raise SystemExit(f"domain {domain_id} not found")
    keywords = row[1] or {}
    names = list(keywords.keys())
    # Highest weight first: the top keywords describe the domain best.
    names.sort(key=lambda k: -(keywords[k] if isinstance(keywords[k], (int, float)) else 1))
    return row[0], names


async def snapshot(domain_id: int, label: str) -> dict:
    async with engine.connect() as c:
        r = await c.execute(
            text(
                """
                SELECT count(*) AS total,
                       count(*) FILTER (WHERE quality_estimate IS NOT NULL) AS assessed,
                       count(*) FILTER (
                           WHERE confidence >= 0.6
                             AND quality_estimate >= :q
                             AND domain_relevance >= :r
                             AND is_promoted IS NOT TRUE
                       ) AS promotable
                FROM source_discoveries
                WHERE domain_id = :d AND is_promoted IS NOT TRUE
                """
            ),
            {
                "d": domain_id,
                "q": QUALITY_PROMOTE_THRESHOLD,
                "r": DOMAIN_RELEVANCE_PROMOTE_THRESHOLD,
            },
        )
        row = r.first()
    print(
        f"  [{label}] unpromoted={row[0]} quality_assessed={row[1]} "
        f"passing_all_gates={row[2]}"
    )
    return {"total": row[0], "assessed": row[1], "promotable": row[2]}


async def run_search(domain_id: int, keywords: list[str], limit: int) -> int:
    """search_supplement with the domain's own keywords."""
    async with engine.connect() as c:
        pass
    from app.db.base import get_db_context

    async with get_db_context() as db:
        discoverer = SourceDiscoverer(session=db)
        try:
            stats = await discoverer.discover(
                domain_id=domain_id,
                strategies=["search_supplement"],
            )
            await db.commit()
            print(
                f"  [search] processed={stats.total_processed} new={stats.new_discoveries} "
                f"updated={stats.updated_discoveries} dup={stats.skipped_duplicates} "
                f"errors={stats.errors}"
            )
            return stats.new_discoveries
        finally:
            await discoverer.close()


async def run_validate(domain_id: int) -> dict:
    return await _validate_sources_async(domain_id=domain_id, limit=None)


async def run_promote() -> list[dict]:
    from app.db.base import get_db_context

    async with get_db_context() as db:
        discoverer = SourceDiscoverer(session=db)
        try:
            promoted = await discoverer.batch_promote()
            await db.commit()
            out = [
                {
                    "id": s.id,
                    "domain_id": s.domain_id,
                    "name": s.name,
                    "url": s.url,
                    "quality": s.quality_score,
                    "confidence": s.discovery_confidence,
                }
                for s in promoted
            ]
            return out
        finally:
            await discoverer.close()


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--domain", type=int, required=True)
    ap.add_argument("--keyword-limit", type=int, default=6)
    ap.add_argument("--no-search", action="store_true")
    ap.add_argument("--no-validate", action="store_true")
    ap.add_argument("--no-promote", action="store_true")
    args = ap.parse_args()

    name, keywords = await domain_keywords(args.domain)
    used = keywords[: args.keyword_limit]
    print(f"=== domain {args.domain} ({name}) ===")
    print(f"  keywords({len(keywords)}): {used}")

    await snapshot(args.domain, "before")

    if not args.no_search:
        print("  [search] running search_supplement ...")
        await run_search(args.domain, used, 0)
        await snapshot(args.domain, "after-search")

    if not args.no_validate:
        print("  [validate] running quality + relevance assessment ...")
        result = await run_validate(args.domain)
        print(
            f"  [validate] total={result.get('total')} validated={result.get('validated')} "
            f"failed={result.get('failed')} assessed={result.get('quality_assessed')} "
            f"relevant={result.get('relevant')}"
        )
        await snapshot(args.domain, "after-validate")

    if not args.no_promote:
        print("  [promote] promoting candidates that pass all gates ...")
        promoted = await run_promote()
        print(f"  [promote] promoted={len(promoted)}")
        for p in promoted:
            print(
                f"     - [{p['domain_id']}] {p['name'][:40]:<40} {p['url'][:60]} "
                f"q={p['quality']} c={p['confidence']}"
            )
        await snapshot(args.domain, "after-promote")


asyncio.run(main())
