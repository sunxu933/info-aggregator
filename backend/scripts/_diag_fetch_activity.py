"""查抓取活动是否真的停了（只读）。"""
import asyncio
import sys
from datetime import timedelta
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, select  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.fetch_task import FetchTask  # noqa: E402


async def main() -> None:
    async with get_db_context() as db:
        rows = (
            await db.execute(
                select(
                    FetchTask.id,
                    FetchTask.source_id,
                    FetchTask.status,
                    FetchTask.created_at,
                )
                .order_by(FetchTask.id.desc())
                .limit(10)
            )
        ).all()
        print("最近 10 条 FetchTask:")
        for r in rows:
            print(f"  id={r[0]} src={r[1]} {r[2]:<10} {r[3]}")

        cutoff = None
        from datetime import datetime, UTC

        cutoff = datetime.now(UTC) - timedelta(hours=6)
        st = (
            await db.execute(
                select(FetchTask.status, func.count())
                .where(FetchTask.created_at >= cutoff)
                .group_by(FetchTask.status)
            )
        ).all()
        print("\n近 6 小时按状态:")
        for s, c in st:
            print(f"   {s}: {c}")

        pend = (
            await db.execute(
                select(FetchTask.created_at, func.count())
                .where(FetchTask.status == "pending")
                .group_by(FetchTask.created_at)
                .order_by(FetchTask.created_at.desc())
                .limit(6)
            )
        ).all()
        print("\npending 锚点（按创建时间）:")
        for c, n in pend:
            print(f"   {c}  {n} 条")

        run = (
            await db.execute(
                select(FetchTask.status, func.count())
                .where(FetchTask.status == "running")
                .group_by(FetchTask.status)
            )
        ).all()
        print("\nrunning 中:", run)


asyncio.run(main())
