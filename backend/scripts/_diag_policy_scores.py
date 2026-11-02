"""诊断：政策域 Top20 的分数构成（相关性/时效性/重要性）。"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import engine  # noqa: E402


async def main() -> None:
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    """
                    SELECT a.daily_rank, a.title, s.name,
                           round(a.p1_relevance_score::numeric, 3) AS rel,
                           round(a.p1_timeliness_score::numeric, 3) AS tim,
                           round(a.p1_importance_score::numeric, 3) AS imp,
                           round(a.p1_raw_score::numeric, 3) AS p1,
                           round(a.final_rank_score::numeric, 3) AS final,
                           a.word_count, a.published_at
                    FROM articles a JOIN sources s ON s.id = a.source_id
                    WHERE a.domain_id = 23 AND a.is_top20 = true
                    ORDER BY a.daily_rank
                    """
                )
            )
        ).all()
        print(f"{'rk':>3} {'rel':>6} {'tim':>6} {'imp':>6} {'p1':>6} {'final':>6} {'wc':>6}  标题")
        for r in rows:
            print(
                f"{r[0]:>3} {r[3]:>6} {r[4]:>6} {r[5]:>6} {r[6]:>6} {r[7]:>6} {str(r[8]):>6}  {str(r[1])[:44]}"
            )

        # 全域相关性分布：相关性低于阈值的文章占比
        dist = (
            await conn.execute(
                text(
                    """
                    SELECT count(*) FILTER (WHERE p1_relevance_score < 0.3) AS rel_low,
                           count(*) FILTER (WHERE p1_relevance_score >= 0.6) AS rel_high,
                           count(*) AS total,
                           round(avg(p1_relevance_score)::numeric, 3) AS avg_rel
                    FROM articles WHERE domain_id = 23
                    """
                )
            )
        ).first()
        print(f"\n相关性分布: 低于0.3 = {dist[0]}，0.6以上 = {dist[1]}，共 {dist[2]}，平均 {dist[3]}")


if __name__ == "__main__":
    asyncio.run(main())
