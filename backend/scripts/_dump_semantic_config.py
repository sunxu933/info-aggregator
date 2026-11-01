"""One-off: dump the semantic config of every domain, and the off-topic
vocabulary of the two domains that have one.
"""
import asyncio
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402


async def main() -> None:
    async with get_db_context() as db:
        q = text("SELECT id, name, semantic_config FROM domains ORDER BY id")
        for r in (await db.execute(q)).all():
            sc = r[2] or {}
            if not sc:
                continue
            print("=" * 78)
            print(f"  domain {r[0]}  {r[1]}")
            print("=" * 78)
            for key in ("tech_groups", "news_groups", "off_topic_groups"):
                groups = sc.get(key) or {}
                print(f"  [{key}]  {len(groups)} 组")
                for name, kws in groups.items():
                    print(f"     {name}:")
                    print(f"        {json.dumps(kws, ensure_ascii=False)}")
            print()


asyncio.run(main())
