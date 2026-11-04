"""查 #1/#3 的完整标题与机构抽取路径（只读）。"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.source import Source  # noqa: E402
from app.services.policy.fields import (  # noqa: E402
    extract_authority,
    extract_doc_number,
    extract_policy_fields,
)


async def main() -> None:
    async with get_db_context() as db:
        rows = (
            await db.execute(
                select(Article.id, Article.title, Article.content, Source.name)
                .join(Source, Source.id == Article.source_id)
                .where(
                    Article.domain_id == 23,
                    Article.is_top20.is_(True),
                )
                .order_by(Article.daily_rank)
            )
        ).all()

    for aid, title, content, sname in rows[:4]:
        print(f"--- id={aid}  信源={sname}")
        print(f"    标题: {title!r}")
        num, code = extract_doc_number(title, content, None)
        print(f"    文号={num!r} 代字={code!r}")
        print(f"    extract_authority(标题) = {extract_authority(title)!r}")
        f = extract_policy_fields(title, content, sname)
        print(f"    最终: 机构={f.issuing_authority!r} 地区={f.region!r} 文种={f.doc_type!r}")
        print()


asyncio.run(main())
