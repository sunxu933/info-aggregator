"""One-off: new vs old Stage-2 candidate selection, article by article.

The old candidate query had **no date condition** -- it took the top-N by
``p1_raw_score`` across every ``stage1_completed`` article of the domain.
The new one is restricted to the target ``score_date``.

This runs both queries read-only against the live database and reports the
overlap plus the score_date distribution of each set, i.e. exactly where
the LLM budget would have gone before vs now.
"""
import asyncio
import sys
from datetime import date
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402

CANDIDATE_LIMIT = 100


async def main() -> None:
    target_dates = sys.argv[1:] or ["2026-10-31", "2026-10-30", "2026-10-29"]

    async with get_db_context() as db:
        domains = (
            await db.execute(
                text("SELECT id, name FROM domains WHERE status='active' ORDER BY id")
            )
        ).all()

        for target in target_dates:
            print("=" * 78)
            print(f"  目标评分日 score_date = {target}")
            print("=" * 78)
            print(f"  {'domain':<20}{'旧选文':>7}{'新选文':>7}{'重合':>6}   旧选文的 score_date 分布")
            for did, dname in domains:
                old_rows = (
                    await db.execute(
                        text(
                            """
                            SELECT id, score_date, p1_raw_score FROM articles
                            WHERE domain_id = :d AND p1_raw_score IS NOT NULL
                              AND processing_status IN ('stage1_completed','stage2_failed')
                              AND is_duplicate = false AND is_deleted = false
                            ORDER BY p1_raw_score DESC
                            LIMIT :lim
                            """
                        ),
                        {"d": did, "lim": CANDIDATE_LIMIT},
                    )
                ).all()
                new_rows = (
                    await db.execute(
                        text(
                            """
                            SELECT id, score_date, p1_raw_score FROM articles
                            WHERE domain_id = :d AND score_date = :sd AND p1_raw_score IS NOT NULL
                              AND processing_status IN ('stage1_completed','stage2_failed')
                              AND is_duplicate = false AND is_deleted = false
                            ORDER BY p1_raw_score DESC
                            LIMIT :lim
                            """
                        ),
                        {"d": did, "sd": date.fromisoformat(target), "lim": CANDIDATE_LIMIT},
                    )
                ).all()

                if not old_rows and not new_rows:
                    continue

                old_ids = {r[0] for r in old_rows}
                new_ids = {r[0] for r in new_rows}
                overlap = len(old_ids & new_ids)

                dist: dict[str, int] = {}
                for r in old_rows:
                    dist[str(r[1])] = dist.get(str(r[1]), 0) + 1
                dist_s = ", ".join(f"{k}:{v}" for k, v in sorted(dist.items(), reverse=True))

                print(
                    f"  {str(dname)[:18]:<20}{len(old_rows):>7}{len(new_rows):>7}{overlap:>6}   {dist_s}"
                )

            print()

        print("=" * 78)
        print("  结论依据: 预算消耗")
        print("=" * 78)
        q = text(
            """
            SELECT count(*) FILTER (WHERE processing_status IN ('stage1_completed','stage2_failed')
                                     AND p1_raw_score IS NOT NULL) AS pending_p2,
                   count(*) FILTER (WHERE processing_status IN ('stage1_completed','stage2_failed')
                                     AND p1_raw_score IS NOT NULL
                                     AND score_date = (SELECT max(score_date) FROM articles)) AS latest_date
            FROM articles
            """
        )
        r = (await db.execute(q)).one()
        print(f"  等待阶段二的文章总数            : {r[0]}")
        print(f"  其中属于最新评分日的            : {r[1]}")
        print(f"  日预算 (scoring_daily_limit)     : 200 篇")
        print(f"  Top20 实际需求 (6 域 x 20 篇)   : 120 篇")
        print("  => 预算够用; 问题是它被花在了历史文章上。")


asyncio.run(main())
