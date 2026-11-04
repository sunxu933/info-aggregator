"""区分"被过滤置空"和"从没进过聚合候选集"。

只读。
"""
import asyncio
import datetime
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import and_, or_, select  # noqa: E402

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

    async with get_db_context() as db:
        cfg = (
            await db.execute(select(Domain.semantic_config).where(Domain.id == DOMAIN_ID))
        ).scalar() or {}
        rows = (
            await db.execute(
                select(
                    Article.title,
                    Article.final_rank_score,
                    Article.processing_status,
                    Article.p2_raw_score,
                    Article.p1_raw_score,
                    Article.score_date,
                )
                .where(
                    and_(
                        Article.domain_id == DOMAIN_ID,
                        Article.is_deleted.is_(False),
                        Article.final_rank_score.is_(None),
                        or_(
                            Article.published_at.is_(None),
                            Article.published_at >= age_cut,
                        ),
                    )
                )
            )
        ).all()

    req = cfg.get("required_groups") or {}
    exc = cfg.get("title_exclude_groups") or {}

    passed = []
    for r in rows:
        title = r[0] or ""
        if hits_required_groups(title, req) and not hits_title_exclude_groups(title, exc):
            passed.append(r)

    print(f"窗口内 final_rank_score 为空: {len(rows)} 篇")
    print(f"  其中通过白名单+排除（应该有数）: {len(passed)} 篇")
    print(f"  被过滤置空: {len(rows) - len(passed)} 篇\n")

    print("=== 合格但没分数的明细 ===")
    for r in passed:
        title = r[0] or ""
        print(
            f"  status={r[2]:<18} p2={r[4 - 1] if False else r[3]} "
            f"p1={r[4]} score_date={r[5]}"
        )
        print(f"     {title[:72]}")


asyncio.run(main())
