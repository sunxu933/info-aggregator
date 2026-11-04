"""查政策域里被前置动词污染的文号（只读）。"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402

LEAD = ("根据", "按照", "依据", "印发", "详见", "参照", "下列", "有关")


async def main() -> None:
    async with get_db_context() as db:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT id, doc_number, doc_issuing_authority
                    FROM articles
                    WHERE domain_id = 23 AND is_deleted IS false
                      AND doc_number IS NOT NULL
                    ORDER BY id
                    """
                )
            )
        ).all()
    bad = [r for r in rows if r[1].startswith(LEAD)]
    print(f"有文号 {len(rows)} 条 | 前缀被污染 {len(bad)} 条")
    for r in bad[:25]:
        print(f"  id={r[0]} 文号={r[1]!r} 机构={r[2]!r}")
    print("\n样本（正常）：")
    for r in rows[:12]:
        print(f"  文号={r[1]!r}")


asyncio.run(main())
