"""按源统计：政策域里哪些文章被判为栏目页噪音。"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _clean_policy_noise import is_noise  # noqa: E402

from sqlalchemy import text  # noqa: E402

from app.db.base import engine  # noqa: E402


async def main() -> None:
    async with engine.connect() as conn:
        dom = (
            await conn.execute(
                text("SELECT id FROM domains WHERE name = '房地产政策'")
            )
        ).scalar()
        rows = (
            await conn.execute(
                text(
                    """
                    SELECT s.name, count(*) AS total,
                           sum(CASE WHEN a.is_deleted THEN 1 ELSE 0 END) AS deleted
                    FROM articles a JOIN sources s ON s.id = a.source_id
                    WHERE a.domain_id = :d
                    GROUP BY s.name ORDER BY total DESC
                    """
                ),
                {"d": dom},
            )
        ).all()
        arts = (
            await conn.execute(
                text(
                    "SELECT title, url, word_count FROM articles "
                    "WHERE domain_id = :d AND is_deleted = false"
                ),
                {"d": dom},
            )
        ).all()

    per_src: dict[str, list[int]] = {}
    for name, total, deleted in rows:
        per_src[name] = [total, deleted or 0]

    # 逐源判定
    async with engine.connect() as conn:
        detail = (
            await conn.execute(
                text(
                    """
                    SELECT s.name, a.title, a.url, a.word_count
                    FROM articles a JOIN sources s ON s.id = a.source_id
                    WHERE a.domain_id = :d AND a.is_deleted = false
                    """
                ),
                {"d": dom},
            )
        ).all()

    noise_by_src: dict[str, int] = {}
    keep_by_src: dict[str, int] = {}
    for name, title, url, wc in detail:
        if is_noise(title, url, wc):
            noise_by_src[name] = noise_by_src.get(name, 0) + 1
        else:
            keep_by_src[name] = keep_by_src.get(name, 0) + 1

    print(f"{'源':<28} {'保留':>5} {'判为噪音':>8}")
    for name, total, _ in rows:
        print(
            f"{name:<28} {keep_by_src.get(name, 0):>5} {noise_by_src.get(name, 0):>8}"
        )


if __name__ == "__main__":
    asyncio.run(main())
