"""One-off: deactivate a source that slipped through the promotion gate.

Soft delete (is_active=False + status='inactive'), so the row and its
history stay in the database.

Usage:
    python scripts/_deactivate_source.py <source_id> [reason]
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import engine  # noqa: E402


async def main() -> None:
    source_id = int(sys.argv[1])
    reason = sys.argv[2] if len(sys.argv) > 2 else "manual review"

    async with engine.begin() as c:
        row = (
            await c.execute(
                text(
                    "SELECT id, domain_id, name, url, is_active, status "
                    "FROM sources WHERE id = :i"
                ),
                {"i": source_id},
            )
        ).first()
        if not row:
            print(f"source {source_id} not found")
            return
        print(f"before: id={row[0]} domain={row[1]} name={row[2]}")
        print(f"        url={row[3]} is_active={row[4]} status={row[5]}")

        await c.execute(
            text(
                "UPDATE sources SET is_active = false, status = 'inactive' "
                "WHERE id = :i"
            ),
            {"i": source_id},
        )
        # The candidate that produced it stays promoted (it *was* promoted),
        # but the reason is recorded so the pool shows why it was dropped.
        await c.execute(
            text(
                "UPDATE source_discoveries SET rejection_reason = :r "
                "WHERE promoted_source_id = :i"
            ),
            {"r": f"Deactivated after review: {reason}", "i": source_id},
        )

        row = (
            await c.execute(
                text(
                    "SELECT id, is_active, status FROM sources WHERE id = :i"
                ),
                {"i": source_id},
            )
        ).first()
        print(f"after : id={row[0]} is_active={row[1]} status={row[2]}")


asyncio.run(main())
