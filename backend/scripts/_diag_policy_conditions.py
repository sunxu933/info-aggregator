"""逐条拆解 Top20 候选 SQL 的每个条件，看是哪一条把候选砍到 11 条。

只读。
"""
import asyncio
import datetime
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import and_, desc, func, or_, select  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.article import Article  # noqa: E402


async def count(db, *conds) -> int:
    q = select(func.count()).select_from(Article).where(
        Article.domain_id == 23,
        Article.is_deleted.is_(False),
        *conds,
    )
    return (await db.execute(q)).scalar()


async def main() -> None:
    today = datetime.datetime.now(datetime.UTC).replace(
        tzinfo=None, hour=0, minute=0, second=0, microsecond=0
    )
    age_cut = today - datetime.timedelta(days=90)
    win_cut = (today - datetime.timedelta(days=7)).date()

    async with get_db_context() as db:
        print("逐条加条件:")
        print("  域内未删除                    :", await count(db))
        print("  + published_at 90天闸门       :", await count(db, or_(
            Article.published_at.is_(None), Article.published_at >= age_cut)))
        print("  + final_rank_score 非空       :", await count(db, or_(
            Article.published_at.is_(None), Article.published_at >= age_cut),
            Article.final_rank_score.is_not(None)))
        print("  + is_duplicate == False       :", await count(db, or_(
            Article.published_at.is_(None), Article.published_at >= age_cut),
            Article.final_rank_score.is_not(None),
            Article.is_duplicate == False))
        print("  + hidden_by_feedback 非True   :", await count(db, or_(
            Article.published_at.is_(None), Article.published_at >= age_cut),
            Article.final_rank_score.is_not(None),
            Article.is_duplicate == False,
            Article.hidden_by_feedback.is_not(True)))
        print("  + score_date 7天窗口 (生产口径) :", await count(db, or_(
            Article.published_at.is_(None), Article.published_at >= age_cut),
            Article.final_rank_score.is_not(None),
            Article.is_duplicate == False,
            Article.hidden_by_feedback.is_not(True),
            Article.score_date >= win_cut))

        print("\n窗口内(final_rank_score 为空的)按 status 分布:")
        rows = (await db.execute(
            select(Article.processing_status, Article.score_date.is_(None),
                   func.count())
            .where(Article.domain_id == 23, Article.is_deleted.is_(False),
                   Article.final_rank_score.is_(None),
                   or_(Article.published_at.is_(None), Article.published_at >= age_cut))
            .group_by(Article.processing_status, Article.score_date.is_(None))
        )).all()
        for r in rows:
            print(f"   status={r[0]}  score_date为空={r[1]}  {r[2]} 篇")

        print("\n窗口内 final_rank_score 非空的 status 分布:")
        rows = (await db.execute(
            select(Article.processing_status, func.count())
            .where(Article.domain_id == 23, Article.is_deleted.is_(False),
                   Article.final_rank_score.is_not(None),
                   or_(Article.published_at.is_(None), Article.published_at >= age_cut))
            .group_by(Article.processing_status)
        )).all()
        for r in rows:
            print(f"   status={r[0]}  {r[1]} 篇")


asyncio.run(main())
