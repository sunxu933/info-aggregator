"""One-off: recompute ``source_discoveries.domain_relevance`` for the whole pool.

Relevance is a pure function of stored data (candidate name + description +
url vs the domain's keyword list), so it can be recomputed without touching
the network. Needed whenever the scoring formula changes.

Usage:
    python scripts/_rescore_relevance.py [--apply] [--domain 12]
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

from app.services.source_discovery.domain_relevance import (  # noqa: E402
    DOMAIN_RELEVANCE_PROMOTE_THRESHOLD,
    score_domain_relevance,
)

URL = "postgresql+asyncpg://postgres:postgres@localhost:5433/info_aggregator"


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write the new values")
    ap.add_argument("--domain", type=int, default=None)
    args = ap.parse_args()

    engine = create_async_engine(URL)
    async with engine.begin() as c:
        rows = (
            await c.execute(
                text(
                    """
                    SELECT d.id, d.name, d.keywords FROM domains d
                    ORDER BY d.id
                    """
                )
            )
        ).all()
        keywords_by_domain = {r[0]: (r[1], r[2] or {}) for r in rows}

        candidates = (
            await c.execute(
                text(
                    """
                    SELECT sd.id, sd.domain_id, sd.name, sd.description, sd.url,
                           sd.domain_relevance, sd.quality_estimate
                    FROM source_discoveries sd
                    WHERE sd.is_promoted IS NOT TRUE
                    ORDER BY sd.id
                    """
                )
            )
        ).all()

        changed = 0
        promotable = []
        buckets = {"0": 0, "lt0.3": 0, "0.3-0.5": 0, "0.5+": 0}

        for (
            did,
            domain_id,
            name,
            description,
            url,
            old_rel,
            quality,
        ) in candidates:
            if args.domain is not None and domain_id != args.domain:
                continue
            _, keywords = keywords_by_domain.get(domain_id, (None, {}))
            text_blob = " ".join(
                p for p in (name or "", description or "", url or "") if p
            )
            new_rel = score_domain_relevance(text_blob, keywords)
            if new_rel is None:
                continue

            if abs((old_rel or 0) - new_rel) > 1e-9:
                changed += 1
                if args.apply:
                    await c.execute(
                        text(
                            "UPDATE source_discoveries SET domain_relevance = :r "
                            "WHERE id = :i"
                        ),
                        {"r": new_rel, "i": did},
                    )

            if new_rel < 0.01:
                buckets["0"] += 1
            elif new_rel < DOMAIN_RELEVANCE_PROMOTE_THRESHOLD:
                buckets["lt0.3"] += 1
            elif new_rel < 0.5:
                buckets["0.3-0.5"] += 1
            else:
                buckets["0.5+"] += 1

            if (
                new_rel >= DOMAIN_RELEVANCE_PROMOTE_THRESHOLD
                and quality is not None
                and quality >= 0.55
            ):
                promotable.append((did, domain_id, name, url, quality, new_rel))

        print(f"candidates scanned: {len(candidates)}  changed: {changed}")
        print("relevance buckets:")
        for k, v in buckets.items():
            print(f"  {k:>8}: {v}")
        print()
        print(f"passing relevance + quality gates: {len(promotable)}")
        for row in promotable[:40]:
            print(
                f"  [{row[1]}] {row[0]} {(row[2] or '')[:36]:<36} "
                f"{(row[3] or '')[:58]} q={row[4]} rel={row[5]:.3f}"
            )

        if args.apply:
            print("\nAPPLIED.")


asyncio.run(main())
