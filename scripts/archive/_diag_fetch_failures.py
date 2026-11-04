"""查采集失败的源分布（只读）。

采集成功率告警是全局的（216/1761 失败），要看清楚失败集中在哪。
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, select  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.domain import Domain  # noqa: E402
from app.models.source import Source  # noqa: E402


async def main() -> None:
    async with get_db_context() as db:
        # 源级：连续失败次数
        rows = (
            await db.execute(
                select(
                    Source.id,
                    Source.name,
                    Source.domain_id,
                    Domain.name,
                    Source.consecutive_failures,
                    Source.crawl_success_rate,
                    Source.status,
                    Source.is_active,
                )
                .join(Domain, Domain.id == Source.domain_id)
                .where(
                    Source.consecutive_failures.is_not(None),
                    Source.consecutive_failures > 0,
                )
                .order_by(Source.consecutive_failures.desc())
            )
        ).all()

        print(f"连续失败的源: {len(rows)} 个")
        print(f"{'id':<6}{'失败':<6}{'成功率':<9}{'状态':<10}{'域':<22}源名")
        for sid, sname, did, dname, fails, rate, status, active in rows:
            r = f"{rate:.2f}" if rate is not None else "-"
            print(
                f"{sid:<6}{fails:<6}{r:<9}{status:<10}{str(dname)[:20]:<22}"
                f"{str(sname)[:46]}"
            )

        print("\n按域统计连续失败的源:")
        agg = (
            await db.execute(
                select(
                    Domain.name,
                    func.count(Source.id),
                    func.sum(Source.consecutive_failures),
                )
                .join(Source, Source.domain_id == Domain.id)
                .where(Source.consecutive_failures.is_not(None))
                .group_by(Domain.name)
                .order_by(func.count(Source.id).desc())
            )
        ).all()
        for dname, cnt, tot in agg:
            print(f"   {str(dname)[:24]:<26} {cnt} 个源  累计失败 {tot}")

        # 文章级：有没有反复抓同一篇失败的
        print("\n各源产出文章数 top（用于看抓取是否真的在工作）:")
        rows2 = (
            await db.execute(
                select(
                    Source.id,
                    Source.name,
                    Source.consecutive_failures,
                    func.count(Article.id),
                )
                .join(Domain, Domain.id == Source.domain_id)
                .outerjoin(
                    Article,
                    (Article.source_id == Source.id) & (Article.is_deleted.is_(False)),
                )
                .where(Source.is_active.is_(True))
                .group_by(Source.id, Source.name, Source.consecutive_failures)
                .order_by(func.count(Article.id).desc())
                .limit(15)
            )
        ).all()
        for sid, sname, fails, cnt in rows2:
            print(f"   [{sid}] 失败{fails} 篇{cnt:<5} {str(sname)[:56]}")


asyncio.run(main())
