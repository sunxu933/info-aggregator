"""清理临时诊断源（只做检查，不删别的）。

诊断脚本建的源都用完即软删，这里确认没有残留的活跃临时源。
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select, update  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.source import Source  # noqa: E402


async def main() -> None:
    async with get_db_context() as db:
        rows = (
            await db.execute(
                select(Source.id, Source.name, Source.status, Source.is_active)
                .where(Source.name.like("__临时诊断源%"))
            )
        ).all()
        if not rows:
            print("没有临时诊断源")
            return
        print("临时诊断源:")
        for sid, name, status, active in rows:
            print(f"   id={sid} {name} status={status} active={active}")
        # 全部软删（诊断脚本应该已经删过，这里兜底）
        await db.execute(
            update(Source)
            .where(Source.name.like("__临时诊断源%"))
            .values(status="deleted", is_active=False)
        )
        await db.commit()
        print("已全部软删除")


asyncio.run(main())
