"""列出被判定为噪音但来自活跃政策源的文章（检查是否误杀）。"""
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
                    SELECT s.name, s.status, a.title, a.url, a.word_count
                    FROM articles a JOIN sources s ON s.id = a.source_id
                    WHERE a.domain_id = :d AND a.is_deleted = false
                    """
                ),
                {"d": dom},
            )
        ).all()

    print("=== 活跃源里被判为噪音的文章（检查误杀）===")
    for name, status, title, url, wc in rows:
        if status != "deleted" and is_noise(title, url, wc):
            print(f"  [{name}] (wc={wc}) {str(title)[:52]}")
            print(f"        {url}")

    print("\n=== 已移除源的文章计数 ===")
    removed = {}
    for name, status, title, url, wc in rows:
        if status == "deleted":
            removed[name] = removed.get(name, 0) + 1
    for k, v in removed.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    asyncio.run(main())
