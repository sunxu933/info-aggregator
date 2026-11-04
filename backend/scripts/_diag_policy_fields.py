"""政策域结构化字段覆盖率（只读）。"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402

FIELDS = (
    ("doc_issuing_authority", "机构"),
    ("doc_type", "文种"),
    ("doc_region", "地区"),
    ("doc_number", "文号"),
    ("doc_effective_date", "生效日期"),
)


async def main() -> None:
    async with get_db_context() as db:
        total = (
            await db.execute(
                text(
                    """
                    SELECT count(*) FROM articles
                    WHERE domain_id = 23 AND is_deleted IS false
                      AND doc_fields_extracted_at IS NOT NULL
                    """
                )
            )
        ).scalar()
        print(f"域23 已抽字段文章: {total}")
        for col, label in FIELDS:
            n = (
                await db.execute(
                    text(
                        f"""
                        SELECT count({col}) FROM articles
                        WHERE domain_id = 23 AND is_deleted IS false
                          AND doc_fields_extracted_at IS NOT NULL
                        """
                    )
                )
            ).scalar()
            pct = n * 100 // max(total, 1)
            print(f"  {label} 命中 {n:>3} / {total}  ({pct}%)")


asyncio.run(main())
