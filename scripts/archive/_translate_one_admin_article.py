"""翻译一篇指定 id 的文章（用于验证前端显示）。"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import engine  # noqa: E402


async def main() -> None:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    """
                    SELECT a.id, a.title, left(coalesce(a.excerpt,''),300) AS excerpt
                    FROM articles a JOIN sources s ON s.id=a.source_id
                    JOIN users u ON u.id=s.user_id
                    WHERE a.title_zh IS NULL
                      AND a.title !~ '[一-鿿]'
                      AND a.is_deleted = false AND a.is_duplicate = false
                      AND u.username = 'admin'
                      AND length(coalesce(a.excerpt,'')) > 80
                    ORDER BY a.id DESC
                    LIMIT 1
                    """
                )
            )
        ).first()

    if row is None:
        print("没有可翻译的 admin 英文文章")
        return

    aid, title, excerpt = row
    print(f"id={aid}\n  原文: {title}\n  摘要: {excerpt[:140]}")

    from app.services.translation import translate_article

    result = await translate_article(title, excerpt)
    print(f"\n  译文: {result['title']}\n  摘要: {result['excerpt'][:140]}")

    from datetime import UTC, datetime

    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                UPDATE articles
                SET title_zh = :t, excerpt_zh = :e, translated_at = :ts,
                    translation_source_lang = :lang, translation_checked = true,
                    updated_at = now()
                WHERE id = :id
                """
            ),
            {
                "t": result["title"],
                "e": result["excerpt"] or None,
                "ts": datetime.now(UTC).replace(tzinfo=None),
                "lang": result["source_lang"],
                "id": aid,
            },
        )
    print(f"\n已落库 id={aid}")


if __name__ == "__main__":
    asyncio.run(main())
