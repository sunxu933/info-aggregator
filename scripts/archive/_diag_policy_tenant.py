"""查政策域信源的 user_id 分布与租户可见性（只读）。"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, select  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.source import Source  # noqa: E402
from app.models.user import User  # noqa: E402


async def main() -> None:
    async with get_db_context() as db:
        rows = (
            await db.execute(
                select(Source.user_id, func.count())
                .where(Source.domain_id == 23)
                .group_by(Source.user_id)
            )
        ).all()
        print("政策域信源 user_id 分布:")
        for uid, c in rows:
            print(f"   user_id={uid}  {c} 个源")

        users = (await db.execute(select(User.id, User.username))).all()
        print("\n用户:")
        for uid, name in users:
            print(f"   {name}  {uid}")

        cnt = (
            await db.execute(
                select(
                    Article.is_top20.is_(True),
                    func.count(),
                )
                .where(Article.domain_id == 23, Article.is_deleted.is_(False))
                .group_by(Article.is_top20.is_(True))
            )
        ).all()
        print("\nis_top20 分布:")
        for flag, c in cnt:
            print(f"   is_top20={flag}  {c} 篇")


asyncio.run(main())
