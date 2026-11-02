"""精确查「2026年」那条（北京住建委-政策文件）。"""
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
                    SELECT a.id, a.title, a.url, a.source_id, s.name AS src,
                           a.is_deleted, a.is_top20, a.daily_rank,
                           a.published_at, a.fetched_at, a.word_count,
                           a.p1_relevance_score, a.final_rank_score,
                           a.processing_status, a.score_date
                    FROM articles a JOIN sources s ON s.id = a.source_id
                    WHERE a.domain_id = 23
                      AND trim(a.title) IN ('2026年', '2026')
                    ORDER BY a.id
                    """
                )
            )
        ).all()

        print(f"精确匹配标题 '2026年'/'2026' 的条目 {len(rows)} 条：")
        for r in rows:
            print(f"  id={r[0]}  src={r[4]}  deleted={r[5]}  top20={r[6]}  rank={r[7]}")
            print(f"    title={r[1]!r}")
            print(f"    url={r[2]}")
            print(f"    published={r[8]}  fetched={r[9]}  wc={r[10]}")
            print(f"    rel={r[11]}  final={r[12]}  status={r[13]}  score_date={r[14]}")
            print()


if __name__ == "__main__":
    asyncio.run(main())
