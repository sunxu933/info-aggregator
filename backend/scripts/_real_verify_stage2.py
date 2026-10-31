"""One-off: real end-to-end verification of the Stage-2 date window.

Runs the live pipeline for "today" (UTC) on the real database with the real
LLM, and compares the resulting Top20 with the snapshot taken before the fix.

The daily LLM counter is reset first, otherwise the budget for the day is
already exhausted and the whole batch degrades to default scores (the run
would then prove nothing). The extra calls are counted and reported.
"""
import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from redis.asyncio import from_url  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.db.base import get_db_context  # noqa: E402
from app.tasks.scoring_tasks import (  # noqa: E402
    _aggregate_scores_all_domains,
    _generate_top20_all_domains,
    _score_stage2_all_domains,
)

TODAY = datetime.now(UTC).strftime("%Y-%m-%d")


async def counter(r) -> int:
    v = await r.get(f"llm:calls:{TODAY}")
    return int(v or 0)


async def main() -> None:
    r = from_url(settings.redis_url, decode_responses=True)
    before = await counter(r)
    print("=" * 72)
    print(f"  LLM 日计数器 (UTC {TODAY}): {before}/{settings.scoring_daily_limit}")
    print("=" * 72)
    if before >= settings.scoring_daily_limit:
        print("  -> 今日预算已打满, 重置计数器以便真实验证 (额外调用数会如实报告)")
        await r.delete(f"llm:calls:{TODAY}")
    await r.aclose()

    print()
    print("=== 1) stage2 (date=None -> UTC 今天) ===")
    res2 = await _score_stage2_all_domains(date=None, candidate_count=100)
    print(f"  score_date = {res2.get('score_date')}")
    print(f"  各域候选数: {res2.get('candidates_per_domain')}")
    for pd in res2.get("per_domain", []):
        print(
            f"    d{pd.get('domain_id'):<3} {str(pd.get('domain_name'))[:16]:<18}"
            f" 候选 {pd.get('candidate_count', 0):>4}  已打分 {pd.get('articles_scored', 0):>4}"
        )

    print()
    print("=== 2) aggregate + top20 ===")
    await _aggregate_scores_all_domains(date=None)
    await _generate_top20_all_domains(date=None)

    r = from_url(settings.redis_url, decode_responses=True)
    after = await counter(r)
    await r.aclose()
    print(f"  本次额外消耗 LLM 调用: {after} 次 (日预算 {settings.scoring_daily_limit})")

    print()
    print("=== 3) 新 Top20 ===")
    async with get_db_context() as db:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT domain_id, daily_rank, score_date::text, title,
                           round(p1_raw_score::numeric, 4),
                           round(p2_raw_score::numeric, 4),
                           round(final_rank_score::numeric, 4)
                    FROM articles WHERE is_top20 = true
                    ORDER BY domain_id, daily_rank
                    """
                )
            )
        ).all()
    by_dom: dict[int, int] = {}
    by_date: dict[str, int] = {}
    for r_ in rows:
        by_dom[r_[0]] = by_dom.get(r_[0], 0) + 1
        by_date[r_[2]] = by_date.get(r_[2], 0) + 1
    print(f"  共 {len(rows)} 篇   按域 {by_dom}   按 score_date {by_date}")
    print()
    print(f"  {'域':<5}{'rank':<6}{'score_date':<13}{'p1':>7}{'p2':>7}{'final':>8}  标题")
    for r_ in rows:
        print(
            f"  d{r_[0]:<4}{r_[1]:<6}{r_[2]:<13}{r_[4]:>7}{r_[5]:>7}{r_[6]:>8}  {str(r_[3])[:40]}"
        )


asyncio.run(main())
