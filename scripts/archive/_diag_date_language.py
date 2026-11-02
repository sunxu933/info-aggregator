"""侦察：①published_at 缺失分布 ②非中文文章规模与语言分布。"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import engine  # noqa: E402

CJK = "一"


async def main() -> None:
    async with engine.connect() as conn:
        print("=" * 78)
        print("① published_at 缺失（按域）")
        rows = (
            await conn.execute(
                text(
                    """
                    SELECT d.name,
                           count(*) AS total,
                           count(*) FILTER (WHERE a.published_at IS NULL) AS no_date,
                           round(100.0 * count(*) FILTER (WHERE a.published_at IS NULL)
                                 / count(*), 1) AS pct
                    FROM articles a JOIN domains d ON d.id = a.domain_id
                    WHERE a.is_deleted = false AND a.is_duplicate = false
                    GROUP BY d.name ORDER BY no_date DESC
                    """
                )
            )
        ).all()
        print(f"{'域':<22}{'总数':>7}{'无日期':>8}{'占比%':>8}")
        for r in rows:
            print(f"{r[0]:<22}{r[1]:>7}{r[2]:>8}{str(r[3]):>8}")

        print()
        print("=" * 78)
        print("② 语言分布（language 列）")
        langs = (
            await conn.execute(
                text(
                    """
                    SELECT COALESCE(language, '(null)') AS lang, count(*) AS n
                    FROM articles
                    WHERE is_deleted = false AND is_duplicate = false
                    GROUP BY 1 ORDER BY n DESC LIMIT 12
                    """
                )
            )
        ).all()
        for r in langs:
            print(f"  {r[0]:<12} {r[1]:>6}")

        print()
        print("=" * 78)
        print("③ 标题为非中文的规模（按源 top 12）")
        non_cn = (
            await conn.execute(
                text(
                    """
                    SELECT s.name, count(*) AS n
                    FROM articles a JOIN sources s ON s.id = a.source_id
                    WHERE a.is_deleted = false AND a.is_duplicate = false
                      AND a.title !~ '[一-龥]'
                    GROUP BY s.name ORDER BY n DESC LIMIT 12
                    """
                )
            )
        ).all()
        total_noncn = (
            await conn.execute(
                text(
                    """
                    SELECT count(*) FROM articles
                    WHERE is_deleted = false AND is_duplicate = false
                      AND title !~ '[一-龥]'
                    """
                )
            )
        ).scalar()
        total = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM articles "
                    "WHERE is_deleted = false AND is_duplicate = false"
                )
            )
        ).scalar()
        for r in non_cn:
            print(f"  {r[0][:40]:<42}{r[1]:>6}")
        print(f"  非中文标题合计 {total_noncn} / {total} "
              f"({round(100 * total_noncn / total, 1) if total else 0}%)")

        print()
        print("=" * 78)
        print("④ 最近 7 天新增（翻译的增量工作量）")
        recent = (
            await conn.execute(
                text(
                    """
                    SELECT count(*) AS n,
                           count(*) FILTER (WHERE title !~ '[一-龥]') AS non_cn,
                           count(*) FILTER (WHERE published_at IS NULL) AS no_date
                    FROM articles
                    WHERE created_at > now() - interval '7 days'
                      AND is_deleted = false AND is_duplicate = false
                    """
                )
            )
        ).first()
        print(f"  新增 {recent[0]} 篇，其中非中文 {recent[1]} 篇，无日期 {recent[2]} 篇")


if __name__ == "__main__":
    asyncio.run(main())
