"""One-off: deactivate the tier-A (and tier-B zero-hit) sources.

Soft delete: ``is_active = false``. Nothing is removed from the table, so
every article and every fetch_tasks row keeps its source reference, and the
change is reversible with ``restore_dropped_sources.py``.

Before applying, the affected rows are written to a backup JSON.
"""
import asyncio
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402

HERE = Path(__file__).resolve().parent
CANDIDATES = HERE / "_source_drop_candidates.json"
BACKUP = HERE / "_dropped_sources_backup.json"

# Tier B sources that never reached Top20: dropping them cannot change any
# ranking, only the order inside Top20. The five that DID reach Top20 are
# deliberately excluded -- that is a content decision, not a hygiene one.
INCLUDE_B_WITHOUT_TOP20 = True


async def main() -> None:
    rows = json.loads(CANDIDATES.read_text(encoding="utf-8"))
    targets = [r for r in rows if r["tier"] == "A"]
    if INCLUDE_B_WITHOUT_TOP20:
        targets += [
            r for r in rows
            if r["tier"] == "B" and not r["top20_hits"]
        ]

    ids = sorted({r["source_id"] for r in targets})
    id_list = ",".join(str(i) for i in ids)
    print(f"目标: {len(ids)} 个源 (A 级 {sum(1 for r in rows if r['tier'] == 'A')} "
          f"+ B 级零命中 {sum(1 for r in rows if r['tier'] == 'B' and not r['top20_hits'])})")

    async with get_db_context() as db:
        # --- backup ---
        q = text(
            f"""
            SELECT id, domain_id, name, url, rss_url, source_type, status, is_active,
                   consecutive_failures, last_crawl_at::text, last_fetch_at::text,
                   quality_score, discovery_method, user_id
            FROM sources WHERE id IN ({id_list})
            """
        )
        result = await db.execute(q)
        cols = [c[0] for c in result.cursor.description]
        backup = [dict(zip(cols, row)) for row in result.all()]
        BACKUP.write_text(json.dumps(backup, ensure_ascii=False, indent=1, default=str),
                          encoding="utf-8")
        print(f"备份 {len(backup)} 行 -> {BACKUP.name}")

        # --- pre-check: none of them is currently producing Top20 content ---
        q = text(
            f"""
            SELECT count(DISTINCT a.source_id)
            FROM articles a WHERE a.is_top20 AND a.source_id IN ({id_list})
            """
        )
        top20_sources = (await db.execute(q)).scalar()
        print(f"其中当前 Top20 涉及的源: {top20_sources} 个 (必须为 0)")

        # --- apply ---
        q = text(
            f"""
            UPDATE sources SET is_active = false
            WHERE id IN ({id_list}) AND is_active = true
            """
        )
        result = await db.execute(q)
        await db.commit()
        print(f"已停用 {result.rowcount} 个源 (is_active=false, 数据与历史全部保留)")

        # --- verify ---
        q = text(
            f"""
            SELECT count(*) FILTER (WHERE is_active) AS still_active,
                   count(*) FILTER (WHERE NOT is_active) AS inactive
            FROM sources WHERE id IN ({id_list})
            """
        )
        r = (await db.execute(q)).one()
        print(f"复核: 仍 active {r[0]} / 已 inactive {r[1]}")

        # --- pool size now ---
        q = text(
            """
            SELECT count(*) AS total,
                   count(*) FILTER (WHERE is_active) AS active,
                   count(*) FILTER (WHERE is_active AND consecutive_failures < 5) AS crawlable
            FROM sources
            """
        )
        r = (await db.execute(q)).one()
        print(f"\n信源池: 总 {r[0]} -> active {r[1]} (可抓 {r[2]})")

        # --- nothing else was touched ---
        q = text("SELECT count(*) FROM articles")
        print(f"articles 行数 (应不变): {(await db.execute(q)).scalar()}")
        q = text("SELECT count(*) FROM fetch_tasks")
        print(f"fetch_tasks 行数 (应不变): {(await db.execute(q)).scalar()}")


asyncio.run(main())
