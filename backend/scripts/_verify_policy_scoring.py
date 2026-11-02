"""政策域端到端验证：抓取 → 阶段一 → 聚合 → Top20。

用法::
    python -u scripts/_verify_policy_scoring.py            # 跑当天
    python -u scripts/_verify_policy_scoring.py --date 2026-11-02
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, select  # noqa: E402

from app.db.base import engine  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.domain import Domain  # noqa: E402
from app.models.source import Source  # noqa: E402


async def main(date_str: str | None) -> None:
    async with engine.connect() as conn:
        dom = (
            await conn.execute(select(Domain.id).where(Domain.name == "房地产政策"))
        ).scalar()
        if dom is None:
            print("域「房地产政策」不存在")
            return

        total, with_date = (
            await conn.execute(
                select(
                    func.count(Article.id),
                    func.count(Article.published_at),
                ).where(Article.domain_id == dom)
            )
        ).first()
        dup = (
            await conn.execute(
                select(func.count())
                .select_from(Article)
                .where(Article.domain_id == dom, Article.is_duplicate == True)  # noqa: E712
            )
        ).scalar()
        staged = (
            await conn.execute(
                select(Article.processing_status, func.count())
                .where(Article.domain_id == dom)
                .group_by(Article.processing_status)
            )
        ).all()

        print(f"政策域 id={dom}")
        print(f"  文章总数: {total}；有 published_at: {with_date} "
              f"({round(100 * with_date / total, 1) if total else 0}%)；标记重复: {dup}")
        print("  处理状态分布:")
        for st, n in staged:
            print(f"    {st}: {n}")

        if date_str:
            from datetime import date as date_cls

            sd = (
                await conn.execute(
                    select(func.count(), func.count(Article.p1_raw_score))
                    .where(
                        Article.domain_id == dom,
                        Article.score_date == date_cls.fromisoformat(date_str),
                    )
                )
            ).first()
            print(f"  score_date={date_str}: {sd[0]} 篇，其中已算阶段一 {sd[1]} 篇")

        top = (
            await conn.execute(
                select(Article.daily_rank, Article.title, Source.name, Article.final_rank_score)
                .join(Source, Source.id == Article.source_id)
                .where(Article.domain_id == dom, Article.is_top20 == True)  # noqa: E712
                .order_by(Article.daily_rank)
                .limit(20)
            )
        ).all()
        print(f"\n  Top20 共 {len(top)} 篇：")
        for rank, title, src, score in top:
            print(f"   #{rank:<3} [{str(src)[:12]:<12}] score={score} {str(title)[:46]}")

        samples = (
            await conn.execute(
                select(Article.title, Article.published_at, Article.score_date, Source.name)
                .join(Source, Source.id == Article.source_id)
                .where(Article.domain_id == dom, Article.published_at.isnot(None))
                .order_by(Article.published_at.desc())
                .limit(6)
            )
        ).all()
        print("\n  最新文章（带发布日期）：")
        for t, p, sd, s in samples:
            print(f"    [{str(s)[:12]:<12}] pub={p} score_date={sd} {str(t)[:44]}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=None)
    args = parser.parse_args()
    asyncio.run(main(args.date))
