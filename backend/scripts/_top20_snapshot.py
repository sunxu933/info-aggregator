"""One-off: snapshot / compare the live Top20 sets.

Usage:
    python scripts/_top20_snapshot.py save [tag]
    python scripts/_top20_snapshot.py show <tag>
"""
import asyncio
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402

SNAP_DIR = Path(__file__).resolve().parent


async def fetch() -> list[dict]:
    async with get_db_context() as db:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT domain_id, daily_rank, score_date::text, title,
                           url, round(p1_raw_score::numeric, 4),
                           round(p2_raw_score::numeric, 4), round(final_rank_score::numeric, 4)
                    FROM articles WHERE is_top20 = true
                    ORDER BY domain_id, daily_rank
                    """
                )
            )
        ).all()
    return [
        {
            "domain_id": r[0], "daily_rank": r[1], "score_date": r[2], "title": r[3],
            "url": r[4], "p1": float(r[5]) if r[5] is not None else None,
            "p2": float(r[6]) if r[6] is not None else None,
            "final": float(r[7]) if r[7] is not None else None,
        }
        for r in rows
    ]


async def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "show"
    tag = sys.argv[2] if len(sys.argv) > 2 else "current"
    data = await fetch()

    if cmd == "save":
        p = SNAP_DIR / f"_top20_live_{tag}.json"
        p.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  已保存 {len(data)} 条 -> {p.name}")
        by_dom: dict[int, int] = {}
        by_date: dict[str, int] = {}
        for d in data:
            by_dom[d["domain_id"]] = by_dom.get(d["domain_id"], 0) + 1
            by_date[d["score_date"]] = by_date.get(d["score_date"], 0) + 1
        print(f"  按域: {by_dom}")
        print(f"  按 score_date: {by_date}")
        return

    print(f"  当前 Top20 共 {len(data)} 条")
    by_dom: dict[int, int] = {}
    by_date: dict[str, int] = {}
    for d in data:
        by_dom[d["domain_id"]] = by_dom.get(d["domain_id"], 0) + 1
        by_date[d["score_date"]] = by_date.get(d["score_date"], 0) + 1
    print(f"  按域: {by_dom}")
    print(f"  按 score_date: {by_date}")


asyncio.run(main())
