"""One-off: restore the sources deactivated by ``_drop_sources.py``.

Reversible counterpart -- the drop was a soft delete (``is_active=false``),
so restoring is a single UPDATE back to active.
"""
import asyncio
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402

BACKUP = Path(__file__).resolve().parent / "_dropped_sources_backup.json"


async def main() -> None:
    rows = json.loads(BACKUP.read_text(encoding="utf-8"))
    ids = [r["id"] for r in rows]
    id_list = ",".join(str(i) for i in ids)
    print(f"待恢复: {len(ids)} 个源")

    async with get_db_context() as db:
        q = text(
            f"""
            SELECT count(*) FILTER (WHERE is_active) AS active,
                   count(*) FILTER (WHERE NOT is_active) AS inactive
            FROM sources WHERE id IN ({id_list})
            """
        )
        r = (await db.execute(q)).one()
        print(f"当前: active {r[0]} / inactive {r[1]}")
        if not r[1]:
            print("没有需要恢复的源。")
            return

        q = text(f"UPDATE sources SET is_active = true WHERE id IN ({id_list}) AND is_active = false")
        result = await db.execute(q)
        await db.commit()
        print(f"已恢复 {result.rowcount} 个源")

        q = text(
            """
            SELECT count(*), count(*) FILTER (WHERE is_active)
            FROM sources
            """
        )
        r = (await db.execute(q)).one()
        print(f"信源池: 总 {r[0]} / active {r[1]}")


asyncio.run(main())
