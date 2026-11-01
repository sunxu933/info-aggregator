"""One-off: what off-topic categories are still in the ACTIVE source pool?

After the first tier-A/B drop, this measures what is left, by category.
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _build_drop_list import OFFTOPIC_RULES, classify  # noqa: E402


async def main() -> None:
    async with get_db_context() as db:
        q = text(
            """
            SELECT s.id, s.name, s.url, s.domain_id, d.name,
                   count(a.id) AS arts,
                   count(a.id) FILTER (WHERE a.is_top20) AS hits,
                   max(a.fetched_at)::text AS last_fetch
            FROM sources s
            JOIN domains d ON d.id = s.domain_id
            LEFT JOIN articles a ON a.source_id = s.id
                AND a.fetched_at > now() - interval '30 days'
            WHERE s.is_active
            GROUP BY s.id, s.name, s.url, s.domain_id, d.name
            """
        )
        rows = (await db.execute(q)).all()
        print(f"当前 active 信源: {len(rows)}")

        by_cat: dict[str, list] = {}
        clean = []
        for r in rows:
            cat = classify(r[1] or "", r[2] or "")
            if cat:
                by_cat.setdefault(cat, []).append(r)
            else:
                clean.append(r)

        print()
        print("=" * 84)
        print("  仍 active 的跑题信源 (按类别)")
        print("=" * 84)
        total_off = 0
        for cat in sorted(by_cat, key=lambda c: -len(by_cat[c])):
            rs = by_cat[cat]
            total_off += len(rs)
            arts = sum(x[5] for x in rs)
            hits = sum(x[6] for x in rs)
            print(f"  {cat:<22}{len(rs):>5} 个   近30天产出 {arts:>5} 篇   Top20 命中 {hits:>3}")
            for r in sorted(rs, key=lambda x: -x[5])[:6]:
                print(f"       {str(r[1])[:44]:<46}{r[5]:>5} 篇  hits={r[6]}")
        print(f"\n  跑题合计 {total_off} 个 / active {len(rows)} 个；干净 {len(clean)} 个")

        print()
        print("=" * 84)
        print("  清理后的 active 池按域")
        print("=" * 84)
        q2 = text(
            """
            SELECT d.id, d.name, count(s.id),
                   count(s.id) FILTER (WHERE s.consecutive_failures < 5)
            FROM domains d LEFT JOIN sources s ON s.domain_id = d.id AND s.is_active
            GROUP BY d.id, d.name ORDER BY d.id
            """
        )
        print(f"  {'域':<5}{'名称':<22}{'active':>8}{'可抓':>7}")
        for r in (await db.execute(q2)).all():
            print(f"  {r[0]:<5}{str(r[1])[:20]:<22}{r[2]:>8}{r[3]:>7}")


asyncio.run(main())
