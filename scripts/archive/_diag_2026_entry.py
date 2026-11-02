"""诊断：内容流里出现的「2026年」条目在库里的真实状态。"""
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
                           a.p1_relevance_score, a.final_rank_score
                    FROM articles a JOIN sources s ON s.id = a.source_id
                    WHERE a.domain_id = 23
                      AND (a.title LIKE '2026%' OR a.title LIKE '%2026年%')
                    ORDER BY a.id
                    """
                )
            )
        ).all()

        print(f"标题含「2026」的条目 {len(rows)} 条：")
        for r in rows:
            print(f"  id={r[0]} src={r[4]} deleted={r[5]} top20={r[6]} rank={r[7]}")
            print(f"    title={r[1]!r}")
            print(f"    url={r[2]}")
            print(f"    published={r[8]} fetched={r[9]} wc={r[10]}")
            print(f"    rel={r[11]} final={r[12]}")

        # 同源里标题像栏目页的条目（数字/年份型）
        print("\n--- 该域所有标题极短（<=8字）的有效文章 ---")
        short = (
            await conn.execute(
                text(
                    """
                    SELECT a.id, a.title, s.name, a.url, a.fetched_at
                    FROM articles a JOIN sources s ON s.id = a.source_id
                    WHERE a.domain_id = 23 AND a.is_deleted = false
                      AND length(a.title) <= 8
                    ORDER BY a.fetched_at DESC NULLS LAST
                    LIMIT 15
                    """
                )
            )
        ).all()
        for r in short:
            print(f"  id={r[0]} {r[1]!r:<24} src={r[2][:12]:<12} fetched={r[4]} {r[3]}")


if __name__ == "__main__":
    asyncio.run(main())
