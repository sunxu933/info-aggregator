"""查这 13 篇"进了聚合候选集却被置空"的文章：到底命中了哪个过滤。

只读。分别用 标题 / 标题+摘要 两种文本跑 off_topic 判定。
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


def off_topic_hits(text: str, groups: dict[str, list[str]]) -> list[str]:
    out = []
    for cat, kws in groups.items():
        for kw in kws:
            if kw and kw.lower() in text:
                out.append(f"{cat}:{kw}")
    return out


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
                    Article.excerpt,
                    Article.final_rank_score,
                )
                .where(
                    and_(
                        Article.domain_id == DOMAIN_ID,
                        Article.is_deleted.is_(False),
                        Article.final_rank_score.is_(None),
                        Article.p2_raw_score.is_(None),
                        Article.processing_status == "stage1_completed",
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
    off = cfg.get("off_topic_groups") or {}

    print(f"窗口内 stage1_completed 且无分数: {len(rows)} 篇\n")
    title_only = 0
    for r in rows:
        title = r[1] or ""
        excerpt = r[2] or ""
        if not hits_required_groups(title, req):
            continue
        if hits_title_exclude_groups(title, exc):
            continue
        h_title = off_topic_hits(title.lower(), off)
        h_both = off_topic_hits((title + " " + excerpt).lower(), off)
        if h_title:
            title_only += 1
        tag = "标题命中" if h_title else ("摘要命中!" if h_both else "没命中?")
        print(f"id={r[0]} {tag}")
        print(f"   标题: {title[:66]}")
        if h_both:
            print(f"   off_topic: {h_both}")
            if not h_title:
                # 找出具体是哪个词只出现在摘要里
                for item in h_both:
                    kw = item.split(":", 1)[1]
                    print(
                        f"     -> '{kw}' 在标题? {kw.lower() in title.lower()} "
                        f"在摘要? {kw.lower() in excerpt.lower()}"
                    )
    print(f"\n标题就命中的 {title_only} 篇（其余应是摘要命中）")


asyncio.run(main())
