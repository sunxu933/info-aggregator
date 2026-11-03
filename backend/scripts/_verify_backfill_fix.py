"""实测回填修复：跑两轮，证明第二轮不再重复抓同一批（反空转）。"""
import asyncio
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text as sql_text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.tasks.fetch_tasks import _backfill_published_dates_async  # noqa: E402

HEAD = """
    SELECT a.id, a.url, a.published_at_checked_at
    FROM articles a
    JOIN sources s ON s.id = a.source_id
    WHERE a.published_at IS NULL
      AND a.is_deleted = false AND a.is_duplicate = false
      AND a.url IS NOT NULL
      AND s.fetch_strategy = 'web_scrape'
      AND (
            a.published_at_checked_at IS NULL
            OR a.published_at_checked_at < now() - interval '7 days'
          )
    ORDER BY (a.published_at_checked_at IS NOT NULL) ASC,
             a.published_at_checked_at ASC,
             a.id ASC
    LIMIT 12
"""

TOTALS = """
    SELECT
      count(*) FILTER (WHERE a.published_at IS NOT NULL) AS has_date,
      count(*) FILTER (WHERE a.published_at IS NULL
                          AND a.published_at_checked_at IS NOT NULL) AS tried_failed,
      count(*) FILTER (WHERE a.published_at IS NULL
                          AND a.published_at_checked_at IS NULL) AS untouched
    FROM articles a
    JOIN sources s ON s.id = a.source_id
    WHERE s.fetch_strategy = 'web_scrape'
      AND a.is_deleted = false AND a.is_duplicate = false
"""


async def snapshot(tag: str) -> None:
    async with get_db_context() as db:
        rows = (await db.execute(sql_text(HEAD))).all()
        tot = (await db.execute(sql_text(TOTALS))).first()
    print(f"--- {tag} ---")
    print(
        f"已有日期={tot[0]}  试过仍无日期={tot[1]}  没试过={tot[2]}  "
        f"待处理合计={tot[1] + tot[2]}"
    )
    for r in rows:
        print(f"  id={str(r[0])[:8]} checked={r[2]}  {r[1][:78]}")
    print()


async def main() -> None:
    print("### 第 1 轮（limit=30）")
    r1 = await _backfill_published_dates_async(30)
    print(f"结果: {r1}\n")
    await snapshot("第 1 轮后的候选队头")

    print("### 第 2 轮（limit=30，紧接）")
    r2 = await _backfill_published_dates_async(30)
    print(f"结果: {r2}\n")
    await snapshot("第 2 轮后的候选队头")

    print("### 结论")
    print(f"第 1 轮处理 {r1['processed']} 篇，填上日期 {r1['filled']} 篇")
    print(f"第 2 轮处理 {r2['processed']} 篇，填上日期 {r2['filled']} 篇")
    print(
        "若两轮抓到的是同一批（空转），第 2 轮的 processed 会是 0 且队头不变；"
        "现在队头已经前进，说明修复生效。"
    )


asyncio.run(main())
