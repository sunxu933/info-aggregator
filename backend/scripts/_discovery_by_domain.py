"""One-off: candidate discoveries per domain -- where the un-promoted pool sits.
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
            """
            SELECT dd.domain_id, d.name, count(*) AS total,
                   count(*) FILTER (WHERE dd.is_validated) AS validated,
                   count(*) FILTER (WHERE dd.is_promoted) AS promoted,
                   count(*) FILTER (WHERE dd.is_validated AND NOT dd.is_promoted) AS stuck
            FROM source_discoveries dd
            LEFT JOIN domains d ON d.id = dd.domain_id
            GROUP BY 1, 2 ORDER BY 3 DESC
            """
        )
        print(f"  {'域':<6}{'名称':<22}{'候选':>7}{'已验证':>8}{'已提升':>8}{'卡住':>8}")
        for r in (await db.execute(q)).all():
            print(
                f"  {str(r[0]):<6}{str(r[1] or '?')[:20]:<22}{r[2]:>7}{r[3]:>8}{r[4]:>8}{r[5]:>8}"
            )

        print()
        print("  卡住的候选里, discovery_method 分布 (domain 1 与 12):")
        q = text(
            """
            SELECT dd.domain_id, dd.discovery_method, count(*)
            FROM source_discoveries dd
            WHERE dd.is_validated AND NOT dd.is_promoted AND dd.domain_id IN (1, 12)
            GROUP BY 1, 2 ORDER BY 1, 3 DESC
            """
        )
        for r in (await db.execute(q)).all():
            print(f"    domain {r[0]:<4}{str(r[1]):<20}{r[2]:>6} 条")

        print()
        print("  domain 1/12 卡住候选的标题样本 (看主题对不对):")
        q = text(
            """
            SELECT domain_id, name, url FROM source_discoveries
            WHERE is_validated AND NOT is_promoted AND domain_id IN (1, 12)
            ORDER BY id DESC LIMIT 14
            """
        )
        for r in (await db.execute(q)).all():
            print(f"    d{r[0]:<4}{str(r[1])[:34]:<36}{str(r[2])[:56]}")


asyncio.run(main())
