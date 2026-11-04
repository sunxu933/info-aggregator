"""模拟两种 Top20 候选口径的差异（只读）。

口径 A（现状）：score_date >= 目标日 - 7 天  +  published_at 90 天闸门
口径 B（候选）：published_at 90 天闸门（不看 score_date）
"""
import asyncio
import datetime
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import and_, desc, or_, select  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.domain import Domain  # noqa: E402
from app.services.policy.fields import (  # noqa: E402
    hits_required_groups,
    hits_title_exclude_groups,
)

DOMAIN_ID = 23


async def main() -> None:
    today = datetime.datetime.now(datetime.UTC).replace(
        tzinfo=None, hour=0, minute=0, second=0, microsecond=0
    )
    age_cut = today - datetime.timedelta(days=90)
    win_cut = (today - datetime.timedelta(days=7)).date()

    async with get_db_context() as db:
        cfg = (
            await db.execute(
                select(Domain.semantic_config).where(Domain.id == DOMAIN_ID)
            )
        ).scalar() or {}
        base = and_(
            Article.domain_id == DOMAIN_ID,
            Article.final_rank_score.is_not(None),
            Article.hidden_by_feedback.is_not(True),
            Article.is_duplicate == False,  # noqa: E712
            Article.is_deleted == False,  # noqa: E712
            or_(Article.published_at.is_(None), Article.published_at >= age_cut),
        )
        a = (
            await db.execute(
                select(Article, Article.score_date)
                .where(base, Article.score_date >= win_cut)
                .order_by(desc(Article.final_rank_score))
                .limit(25)
            )
        ).all()
        b = (
            await db.execute(
                select(Article)
                .where(base)
                .order_by(desc(Article.final_rank_score))
                .limit(25)
            )
        ).all()

    print(f"口径A 取回 {len(a)} 行 | 口径B 取回 {len(b)} 行")
    req = cfg.get("required_groups") or {}
    exc = cfg.get("title_exclude_groups") or {}

    def show(rows, label, with_date):
        print(f"\n=== {label} ===")
        n = 0
        for r in rows:
            art = r[0]
            title = art.title or ""
            if not hits_required_groups(title, req):
                continue
            if hits_title_exclude_groups(title, exc):
                continue
            n += 1
            if n > 20:
                break
            pub = art.published_at.strftime("%m-%d") if art.published_at else "无日期"
            extra = ""
            if with_date:
                extra = f" score_date={r[1]}"
            print(
                f"{n:>2}. rank={art.final_rank_score:.4f} [{pub}]{extra} "
                f"{title[:60]}"
            )
        print(f"   合格 {n} 篇")

    show(a, "口径A 现状（score_date 7天窗口）", True)
    show(b, "口径B 候选（只看 published_at 闸门）", False)


asyncio.run(main())
