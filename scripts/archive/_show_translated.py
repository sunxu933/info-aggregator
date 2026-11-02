"""找一篇已翻译的文章，返回它的 id 与 API 路径。"""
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
                    SELECT id, title, title_zh, final_rank_score, domain_id
                    FROM articles
                    WHERE title_zh IS NOT NULL AND is_deleted = false
                    ORDER BY final_rank_score DESC NULLS LAST
                    LIMIT 5
                    """
                )
            )
        ).all()
        for r in rows:
            print(f"id={r[0]} score={r[3]} domain={r[4]}")
            print(f"  原文: {r[1][:70]}")
            print(f"  译文: {r[2][:70]}")


if __name__ == "__main__":
    asyncio.run(main())
