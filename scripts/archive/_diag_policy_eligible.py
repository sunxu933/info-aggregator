"""用生产的那段 eligible 表达式，逐条查 14 篇"合格但没分数"的文章。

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
from app.models.article import Article, ProcessingStatus  # noqa: E402
from app.models.domain import Domain  # noqa: E402
from app.services.policy.fields import (  # noqa: E402
    hits_required_groups,
    hits_title_exclude_groups,
)

DOMAIN_ID = 23
TITLES = [
    "天津市出台新房购置新规",
    "住房城乡建设部　自然资源部　金融监管总局 关于完善商品住房销售制度的通知",
    "关于推动我市房地产高质量发展的通知",
    "加强预售管理 有序实施现房销售 上海出台商品住房销售制度改革地方实施意见",
]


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
                    Article.id,
                    Article.title,
                    Article.is_duplicate,
                    Article.processing_status,
                    Article.p2_raw_score,
                    Article.final_rank_score,
                    Article.human_reviewed_at,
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

    # 生产里的 eligible 表达式（include_stage1_only=True）
    stage2_eligible = or_(
        Article.processing_status == ProcessingStatus.STAGE2_COMPLETED,
        and_(
            Article.processing_status == ProcessingStatus.COMPLETED,
            Article.human_reviewed_at.is_not(None),
        ),
    )
    eligible = or_(
        and_(Article.p2_raw_score.is_not(None), stage2_eligible),
        and_(
            Article.p2_raw_score.is_(None),
            Article.processing_status == ProcessingStatus.STAGE1_COMPLETED,
        ),
        and_(
            Article.p2_raw_score.is_not(None),
            Article.processing_status == ProcessingStatus.COMPLETED,
            Article.human_reviewed_at.is_(None),
        ),
    )

    passed = [
        r
        for r in rows
        if hits_required_groups(r[1] or "", req)
        and not hits_title_exclude_groups(r[1] or "", exc)
    ]

    async with get_db_context() as db:
        matched = set(
            (
                await db.execute(
                    select(Article.id).where(
                        Article.domain_id == DOMAIN_ID,
                        Article.is_deleted.is_(False),
                        eligible,
                    )
                )
            ).scalars()
        )
        matched_dup = set(
            (
                await db.execute(
                    select(Article.id).where(
                        Article.domain_id == DOMAIN_ID,
                        Article.is_deleted.is_(False),
                        eligible,
                        Article.is_duplicate == False,  # noqa: E712
                    )
                )
            ).scalars()
        )

    print(f"合格但没分数: {len(passed)} 篇\n")
    for r in passed:
        print(
            f"id={r[0]} is_duplicate={r[2]} status={r[3]} p2={r[4]} "
            f"human={r[6]} score_date={r[7]}"
        )
        print(f"   {r[1][:66]}")
        print(
            f"   -> 命中 eligible: {r[0] in matched} | "
            f"命中 eligible+is_duplicate==False: {r[0] in matched_dup}"
        )


asyncio.run(main())
