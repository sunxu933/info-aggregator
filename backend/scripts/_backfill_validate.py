"""One-off: quality-assess the whole candidate pool (backfill).

The legacy pool holds ~6,800 candidates that strategies had marked
"validated" merely because they were reachable, and which were therefore
never quality-assessed. This runs the assessment over all of them.

Usage:
    python scripts/_backfill_validate.py [--limit N] [--domain D]
"""
import argparse
import asyncio
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.tasks.discovery_tasks import _validate_sources_async  # noqa: E402


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--domain", type=int, default=None)
    args = ap.parse_args()

    started = time.time()
    result = await _validate_sources_async(
        domain_id=args.domain,
        limit=args.limit,
    )
    elapsed = time.time() - started
    print(result, flush=True)
    total = result.get("total", 0)
    print(
        f"elapsed={elapsed:.0f}s  "
        f"{total / max(elapsed, 1):.1f} candidates/s",
        flush=True,
    )


asyncio.run(main())
