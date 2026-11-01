"""One-off: what text is each domain's centre vector actually built from?

The centre vector comes from ``name + description + keywords`` via the
embedding API -- and it is only generated when the domain has none yet, so
a domain keeps whatever vector it was born with.
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402


async def main() -> None:
    async with get_db_context() as db:
        q = text(
            "SELECT id, name, description, keywords, semantic_config, updated_at::text "
            "FROM domains ORDER BY id"
        )
        for r in (await db.execute(q)).all():
            print("=" * 78)
            print(f"  domain {r[0]}  {r[1]}")
            print("=" * 78)
            print(f"  description : {r[2]!r}")
            kw = r[3] or {}
            if isinstance(kw, dict):
                print(f"  keywords   : {list(kw.keys())}")
            else:
                print(f"  keywords   : {kw}")
            print(f"  has semantic_config: {bool(r[4])}")
            print(f"  updated_at : {r[5]}")
            print()

        print("=" * 78)
        print("  domain 9 的实际文章标题样本 (中心向量要代表的就是这些)")
        print("=" * 78)
        q = text(
            """
            SELECT a.title FROM articles a
            JOIN sources s ON s.id = a.source_id
            WHERE a.domain_id = 9 AND s.is_active
              AND a.fetched_at > now() - interval '30 days'
            ORDER BY a.fetched_at DESC LIMIT 25
            """
        )
        for r in (await db.execute(q)).all():
            print(f"    {str(r[0])[:72]}")


asyncio.run(main())
