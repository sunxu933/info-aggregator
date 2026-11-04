"""把 user_id 为空的信源挂到**所属域**的用户名下。

为什么必须修
------------
用户作用域按 ``sources.user_id`` 过滤（``Article.source_id IN
(SELECT id FROM sources WHERE user_id = :uid)``），而 ``user_id IS NULL``
的源对**所有**用户都不可见 —— 文章抓了、评分了、进了榜单，前端却看不到。

实测：全库 40 个源留空，292 篇文章用户看不到，其中政策域 113 篇（占 42%）。

根因是各建源脚本（``_add_policy_sources.py`` 等）忘了填 ``user_id`` ——
``_seed_policy_domain.py`` 里早就写了注释提醒过："新源必须挂到同一个
user_id，否则前端看不到文章"。

回填规则
--------
按**域的归属**回填：``sources.user_id = domains.user_id``。源属于哪个域，
就属于那个域的主人 —— 而不是一律挂到 admin（域本身可能属于别的用户）。

域的 user_id 也为空时保持为空（不猜）。

用法::  python -u scripts/_fix_null_source_user_ids.py [--dry-run]
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import and_, func, select, update  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.domain import Domain  # noqa: E402
from app.models.source import Source  # noqa: E402


async def main() -> None:
    dry = "--dry-run" in sys.argv

    async with get_db_context() as db:
        print("域的 user_id 分布:")
        rows = (
            await db.execute(
                select(
                    Domain.id,
                    Domain.name,
                    Domain.user_id,
                    func.count(Source.id),
                )
                .outerjoin(Source, Source.domain_id == Domain.id)
                .group_by(Domain.id, Domain.name, Domain.user_id)
                .order_by(Domain.id)
            )
        ).all()
        for did, name, uid, cnt in rows:
            print(f"   域 {did:<3} {name[:24]:<24} user_id={uid}  源 {cnt}")

        # 待修复的源：user_id 为空，且其域有明确的 user_id
        targets = (
            await db.execute(
                select(Source.id, Source.name, Source.domain_id, Domain.user_id)
                .join(Domain, Domain.id == Source.domain_id)
                .where(Source.user_id.is_(None), Domain.user_id.is_not(None))
            )
        ).all()
        print(f"\n待回填: {len(targets)} 个源")
        for sid, sname, did, duid in targets:
            print(f"   [{sid}] 域{did} {sname[:40]} -> {duid}")

        if not targets:
            return
        if dry:
            print("\n[dry-run] 未执行")
            return

        for sid, _sname, _did, duid in targets:
            await db.execute(
                update(Source)
                .where(Source.id == sid)
                .values(user_id=duid)
            )
        await db.commit()
        print(f"\n已回填 {len(targets)} 个源")

        # 复核：还有多少文章用户看不到
        left = (
            await db.execute(
                select(func.count())
                .select_from(Article)
                .join(Source, Source.id == Article.source_id)
                .where(
                    Source.user_id.is_(None),
                    Article.is_deleted.is_(False),
                )
            )
        ).scalar()
        print(f"复核：user_id 仍为空的源产出的文章 = {left} 篇")


asyncio.run(main())
