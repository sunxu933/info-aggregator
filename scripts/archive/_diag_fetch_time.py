"""查最近 24h 采集失败的**时间分布**（只读）。

DNS 解析失败如果集中在某些时段，就是并发/网络抖动；如果均匀散布，
就是逐个源的持续性问题。
"""
import asyncio
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.fetch_task import FetchTask  # noqa: E402


async def main() -> None:
    cutoff = datetime.utcnow() - timedelta(hours=24)
    async with get_db_context() as db:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT date_trunc('hour', created_at) AS h, status, count(*)
                    FROM fetch_tasks
                    WHERE created_at >= :cut
                    GROUP BY 1, 2
                    ORDER BY 1
                    """
                ),
                {"cut": cutoff},
            )
        ).all()

    by_hour: dict[datetime, dict[str, int]] = {}
    for hour, status, cnt in rows:
        by_hour.setdefault(hour, {})[status] = cnt

    print("按小时（UTC）：总任务 / 失败 / 成功率")
    for hour in sorted(by_hour):
        d = by_hour[hour]
        total = sum(d.values())
        failed = d.get("failed", 0)
        rate = (total - failed) / total if total else 1
        bar = "#" * int(rate * 20)
        print(
            f"   {hour.strftime('%m-%d %H')}  {total:>4} / {failed:>3}  "
            f"{rate:6.1%}  {bar}"
        )


asyncio.run(main())
