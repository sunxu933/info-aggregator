"""验证翻译功能端到端：真调 LLM 翻一篇，再查库落库结果。"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import engine  # noqa: E402


async def main() -> None:
    # 取一篇非中文、有摘要的文章
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    """
                    SELECT id, title, left(coalesce(excerpt, ''), 200) AS excerpt
                    FROM articles
                    WHERE title_zh IS NULL
                      AND title !~ '[一-龥]'
                      AND is_deleted = false AND is_duplicate = false
                      AND length(coalesce(excerpt, '')) > 50
                    ORDER BY id
                    LIMIT 1
                    """
                )
            )
        ).first()

    if row is None:
        print("没有可翻译的文章")
        return

    aid, title, excerpt = row
    print(f"原文 id={aid}")
    print(f"  标题: {title}")
    print(f"  摘要: {excerpt[:160]}")

    from app.services.translation import translate_article

    try:
        result = await translate_article(title, excerpt)
    except Exception as exc:
        print(f"\n翻译失败: {type(exc).__name__}: {exc}")
        return

    print(f"\n译文:")
    print(f"  标题: {result['title']}")
    print(f"  摘要: {result['excerpt'][:200]}")
    print(f"  源语言: {result['source_lang']}")

    # 落库
    from datetime import UTC, datetime

    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                UPDATE articles
                SET title_zh = :t, excerpt_zh = :e, translated_at = :ts,
                    translation_source_lang = :lang, updated_at = now()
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
