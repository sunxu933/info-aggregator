"""查看政策域已入库文章的质量与相关性。"""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import asyncio  # noqa: E402

from sqlalchemy import select  # noqa: E402

from app.db.base import engine  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.domain import Domain  # noqa: E402
from app.models.source import Source  # noqa: E402


async def main() -> None:
    async with engine.connect() as conn:
        dom = (
            await conn.execute(select(Domain.id).where(Domain.name == "房地产政策"))
        ).scalar()
        rows = (
            await conn.execute(
                select(Article.title, Source.name, Article.word_count,
                       Article.published_at, Article.processing_status,
                       Article.is_duplicate, Article.score_date)
                .join(Source, Source.id == Article.source_id)
                .where(Article.domain_id == dom)
                .order_by(Article.id.desc())
                .limit(40)
            )
        ).all()

    print(f"最新 {len(rows)} 篇（政策域 id={dom}）：\n")
    for t, s, wc, pub, st, dup, sd in rows:
        title = (t or "")[:56]
        print(f"  [{s[:14]:<14}] wc={str(wc):>5} dup={dup} st={st} score_date={sd}")
        print(f"      {title}")

    async with engine.connect() as conn:
        stats = (
            await conn.execute(
                select(Article.processing_status, Article.is_duplicate,
                       Article.published_at.is_(None))
                .where(Article.domain_id == dom)
            )
        ).all()
    n = len(stats)
    n_dup = sum(1 for r in stats if r[1])
    n_no_pub = sum(1 for r in stats if r[2])
    n_pending = sum(1 for r in stats if r[0] == "pending")
    print(f"\n合计 {n} 篇；重复 {n_dup}；无发布时间 {n_no_pub}；待处理 {n_pending}")


if __name__ == "__main__":
    asyncio.run(main())
