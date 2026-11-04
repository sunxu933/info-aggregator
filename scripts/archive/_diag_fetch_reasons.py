"""从 FetchTask.result_summary 里挖出最近 24h 失败任务的真实原因（只读）。

error_message 历史上没写，但整个抓取结果存在 result_summary JSON 里。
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


def _reason(row) -> str:
    summary = row.result_summary or {}
    if not isinstance(summary, dict):
        return f"(summary 非字典: {type(summary).__name__})"
    err = summary.get("error")
    if isinstance(err, str) and err.strip():
        return err.strip()[:90]
    errs = summary.get("errors")
    if isinstance(errs, list) and errs:
        return "; ".join(str(e).strip() for e in errs[:2])[:90]
    if summary.get("fetch_status"):
        return f"fetch_status={summary.get('fetch_status')}"
    return "(summary 里没有原因字段)"


async def main() -> None:
    cutoff = datetime.utcnow() - timedelta(hours=24)
    async with get_db_context() as db:
        rows = (
            await db.execute(
                select(
                    FetchTask.id,
                    FetchTask.error_message,
                    FetchTask.result_summary,
                    Source.name,
                    Domain.name,
                    Source.status,
                )
                .join(Source, Source.id == FetchTask.source_id)
                .join(Domain, Domain.id == Source.domain_id)
                .where(
                    FetchTask.created_at >= cutoff,
                    FetchTask.status == "failed",
                )
                .order_by(FetchTask.id.desc())
            )
        ).all()

        total = (
            await db.execute(
                select(func.count())
                .select_from(FetchTask)
                .where(
                    FetchTask.created_at >= cutoff,
                    FetchTask.status.in_(["completed", "failed"]),
                )
            )
        ).scalar()

    print(f"最近 24h 任务 {total} 个，失败 {len(rows)} 个\n")

    counter: dict[str, int] = {}
    for r in rows:
        key = _reason(r)
        counter[key] = counter.get(key, 0) + 1

    print("失败原因分布（从 result_summary 挖出）:")
    for reason, cnt in sorted(counter.items(), key=lambda kv: -kv[1]):
        print(f"   {cnt:>4}  {reason}")

    print("\n按 状态 x 原因 汇总:")
    by_status: dict[tuple[str, str], int] = {}
    for r in rows:
        key = (r[5] or "?", _reason(r)[:60])
        by_status[key] = by_status.get(key, 0) + 1
    for (status, reason), cnt in sorted(by_status.items(), key=lambda kv: -kv[1]):
        print(f"   {cnt:>4}  [{status:<10}] {reason}")


asyncio.run(main())
