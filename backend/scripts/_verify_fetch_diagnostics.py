"""投一批真实抓取任务，验证 FetchTask 的错误原因是否被记录。

用法: python -u scripts/_verify_fetch_diagnostics.py
"""
import asyncio
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.fetch_task import FetchTask  # noqa: E402
from app.models.source import Source  # noqa: E402
from app.tasks.fetch_tasks import fetch_source_task  # noqa: E402


async def main() -> None:
    async with get_db_context() as db:
        ids = (
            await db.execute(
                select(Source.id)
                .where(
                    Source.domain_id == 23,
                    Source.is_active.is_(True),
                    Source.status == "active",
                )
                .order_by(Source.id)
                .limit(8)
            )
        ).scalars().all()

    print(f"投递 {len(ids)} 个政策域源的抓取任务")
    before = time.time()
    for sid in ids:
        fetch_source_task.apply_async(args=[sid], queue="fetch")
    print(f"已投递，等待 worker 执行…")

    # 等任务落库
    deadline = time.time() + 240
    while time.time() < deadline:
        await asyncio.sleep(15)
        async with get_db_context() as db:
            rows = (
                await db.execute(
                    select(FetchTask)
                    .where(FetchTask.source_id.in_(ids))
                    .order_by(FetchTask.id.desc())
                    .limit(len(ids))
                )
            ).scalars().all()
        done = [r for r in rows if r.status in ("completed", "failed")]
        print(f"  [{int(time.time() - before):>3}s] 已完成 {len(done)}/{len(ids)}")
        if len(done) >= len(ids):
            break

    async with get_db_context() as db:
        rows = (
            await db.execute(
                select(FetchTask)
                .where(FetchTask.source_id.in_(ids))
                .order_by(FetchTask.id.desc())
                .limit(len(ids))
            )
        ).scalars().all()

    print("\n结果:")
    ok = 0
    for r in rows:
        print(
            f"  source={r.source_id:<6} {r.status:<10} "
            f"取到={r.articles_fetched:<4} "
            f"原因={r.error_message or '(无)'}"
        )
        if r.status == "completed":
            ok += 1
    print(f"\n完成 {ok}/{len(rows)}；error_message 为空的有 "
          f"{sum(1 for r in rows if not r.error_message)} 条")


asyncio.run(main())
