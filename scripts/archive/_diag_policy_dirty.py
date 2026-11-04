"""查清 Top20 候选里的脏分数文章（只读）。

脏 = final_rank_score 非空，但没通过域级白名单/排除组 ——
说明它们没被本轮聚合期过滤清理（聚合候选集比 Top20 候选集窄）。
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
from app.models.domain import Domain  # noqa: E402
from app.services.policy.fields import (  # noqa: E402
    hits_required_groups,
    hits_title_exclude_groups,
)


async def main() -> None:
    today = datetime.datetime.now(datetime.UTC).replace(
        tzinfo=None, hour=0, minute=0, second=0, microsecond=0
    )
    age_cut = today - datetime.timedelta(days=90)
    async with get_db_context() as db:
        cfg = (
            await db.execute(select(Domain.semantic_config).where(Domain.id == 23))
        ).scalar() or {}
        rows = (
            await db.execute(
                select(
                    Article.title,
                    Article.final_rank_score,
                    Article.processing_status,
                    Article.score_date,
                    Article.p2_raw_score,
                    Article.p1_raw_score,
                )
                .where(
                    and_(
                        Article.domain_id == 23,
                        Article.final_rank_score.is_not(None),
                        Article.is_deleted.is_(False),
                        Article.is_duplicate == False,  # noqa: E712
                        Article.hidden_by_feedback.is_not(True),
                        or_(
                            Article.published_at.is_(None),
                            Article.published_at >= age_cut,
                        ),
                    )
                )
                .order_by(desc(Article.final_rank_score))
                .limit(30)
            )
        ).all()
        st = (
            await db.execute(
                select(Article.processing_status, func.count())
                .where(
                    Article.domain_id == 23,
                    Article.is_deleted.is_(False),
                )
                .group_by(Article.processing_status)
            )
        ).all()

    req = cfg.get("required_groups") or {}
    exc = cfg.get("title_exclude_groups") or {}

    print("域内 processing_status 分布:")
    for s, c in st:
        print(f"   {s}  {c}")
    print()

    bad = 0
    for i, r in enumerate(rows, 1):
        title = r[0] or ""
        ok = hits_required_groups(title, req) and not hits_title_exclude_groups(
            title, exc
        )
        if ok:
            continue
        bad += 1
        print(
            f"{i:>2} 脏 rank={r[1]:.4f} status={r[2]} "
            f"score_date={r[3]} p2={r[4]} p1={r[5]}"
        )
        print(f"     {title[:70]}")
    print(f"\n前 30 条里脏的 {bad} 条")


asyncio.run(main())
