"""量化政策域候选池在各过滤阶段的存活数量。

只读。用来判断"榜单只有 11 条"是过滤过头还是供给本来就少。
"""
import asyncio
import datetime
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.domain import Domain  # noqa: E402
from app.services.policy.fields import (  # noqa: E402
    hits_required_groups,
    hits_title_exclude_groups,
)

DOMAIN_ID = 23


async def main() -> None:
    today = datetime.date.today()
    async with get_db_context() as db:
        cfg = (
            await db.execute(
                select(Domain.semantic_config).where(Domain.id == DOMAIN_ID)
            )
        ).scalar() or {}
        rows = (
            await db.execute(
                select(Article.title, Article.published_at, Article.is_top20)
                .where(
                    Article.domain_id == DOMAIN_ID,
                    Article.is_deleted.is_(False),
                )
            )
        ).all()

    req = cfg.get("required_groups") or {}
    exc = cfg.get("title_exclude_groups") or {}

    for days in (90, 120, 180, 365):
        cut = today - datetime.timedelta(days=days)
        in_win = [r for r in rows if r[1] and r[1].date() >= cut]
        in_win_no_date = [r for r in rows if not r[1]]
        passed = [
            r
            for r in in_win
            if hits_required_groups(r[0] or "", req)
            and not hits_title_exclude_groups(r[0] or "", exc)
        ]
        print(
            f"窗口 {days:>3} 天: 日期在窗口内 {len(in_win):>3} 篇 | "
            f"过白名单+排除 {len(passed):>3} 篇 | 其中已入榜 "
            f"{sum(1 for r in passed if r[2]):>3} 篇"
        )

    # 无日期的文章（闸门不挡它们）
    no_date = [r for r in rows if not r[1]]
    no_date_ok = [
        r
        for r in no_date
        if hits_required_groups(r[0] or "", req)
        and not hits_title_exclude_groups(r[0] or "", exc)
    ]
    print(
        f"\n无日期 {len(no_date)} 篇 | 过白名单+排除 {len(no_date_ok)} 篇 | "
        f"已入榜 {sum(1 for r in no_date_ok if r[2])} 篇"
    )
    for r in no_date_ok:
        print(f"   {'TOP' if r[2] else '   '} {(r[0] or '')[:70]}")


asyncio.run(main())
