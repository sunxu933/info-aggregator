"""查最近 24h 采集失败的真实构成（只读）。

告警口径 = FetchTask 表最近 24h status=failed 的比例。
"""
import asyncio
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, select  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.domain import Domain  # noqa: E402
from app.models.fetch_task import FetchTask  # noqa: E402
from app.models.source import Source  # noqa: E402


async def main() -> None:
    cutoff = datetime.utcnow() - timedelta(hours=24)
    async with get_db_context() as db:
        rows = (
            await db.execute(
                select(
                    Source.id,
                    Source.name,
                    Source.domain_id,
                    Domain.name,
                    Source.status,
                    Source.is_active,
                    func.count(FetchTask.id),
                )
                .join(Domain, Domain.id == Source.domain_id)
                .join(FetchTask, FetchTask.source_id == Source.id)
                .where(
                    FetchTask.created_at >= cutoff,
                    FetchTask.status == "failed",
                )
                .group_by(
                    Source.id,
                    Source.name,
                    Source.domain_id,
                    Domain.name,
                    Source.status,
                    Source.is_active,
                )
                .order_by(func.count(FetchTask.id).desc())
            )
        ).all()

        print(f"最近 24h 失败的源: {len(rows)} 个")
        for sid, sname, did, dname, status, active, cnt in rows:
            print(
                f"   [{sid}] {cnt:>3} 次  {status:<10} 域{str(dname)[:14]:<14} "
                f"{str(sname)[:52]}"
            )

        print("\n按域汇总:")
        agg = (
            await db.execute(
                select(
                    Domain.name,
                    func.count(FetchTask.id),
                    func.count(func.distinct(FetchTask.source_id)),
                )
                .join(Source, Source.domain_id == Domain.id)
                .join(FetchTask, FetchTask.source_id == Source.id)
                .where(
                    FetchTask.created_at >= cutoff,
                    FetchTask.status == "failed",
                )
                .group_by(Domain.name)
                .order_by(func.count(FetchTask.id).desc())
            )
        ).all()
        for dname, cnt, srcs in agg:
            print(f"   {str(dname)[:24]:<26} {cnt:>4} 次失败 / {srcs} 个源")

        print("\n失败原因 Top:")
        reasons = (
            await db.execute(
                select(FetchTask.error_message, func.count())
                .where(
                    FetchTask.created_at >= cutoff,
                    FetchTask.status == "failed",
                )
                .group_by(FetchTask.error_message)
                .order_by(func.count().desc())
                .limit(25)
            )
        ).all()
        for msg, cnt in reasons:
            print(f"   {cnt:>4}  {str(msg)[:110]}")


asyncio.run(main())
