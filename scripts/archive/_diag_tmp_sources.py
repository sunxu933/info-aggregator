"""查临时诊断源的 FetchTask 记录（只读）。"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select, text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.fetch_task import FetchTask  # noqa: E402
from app.models.source import Source  # noqa: E402


async def main() -> None:
    async with get_db_context() as db:
        srcs = (
            await db.execute(
                select(Source.id, Source.name, Source.status, Source.is_active)
                .where(Source.name.like("__临时诊断源%"))
            )
        ).all()
        print("临时源:")
        for s in srcs:
            print(f"   id={s[0]} {s[1]} status={s[2]} active={s[3]}")

        rows = (
            await db.execute(
                select(FetchTask)
                .where(FetchTask.source_id.in_([s[0] for s in srcs]))
                .order_by(FetchTask.id.desc())
            )
        ).scalars().all()
        print(f"\nFetchTask 记录 {len(rows)} 条:")
        for r in rows:
            print(
                f"   id={r.id} source={r.source_id} status={r.status} "
                f"retry={r.retry_count}/{r.max_retries} "
                f"err={r.error_message!r}"
            )
            print(f"      summary={str(r.result_summary)[:160]}")

        recent = (
            await db.execute(
                text(
                    """
                    SELECT id, source_id, status, error_message, created_at
                    FROM fetch_tasks
                    ORDER BY id DESC LIMIT 12
                    """
                )
            )
        ).all()
        print("\n最近的 FetchTask:")
        for r in recent:
            print(f"   id={r[0]} src={r[1]} {r[2]} err={str(r[3])[:60]} {r[4]}")


asyncio.run(main())
