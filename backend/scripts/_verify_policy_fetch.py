"""真实抓取验证：对政策域的每个源跑一次生产抓取路径。

探针只验证了"列表页能否解析出链接"，这一步验证的是**完整生产链路**：
列表页解析 → 逐篇抓正文 → 正文提取 → 落库 → 四层去重。

用法::
    python -u scripts/_verify_policy_fetch.py               # 全域
    python -u scripts/_verify_policy_fetch.py --limit 3     # 只跑 3 个源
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
from app.tasks.fetch_tasks import _fetch_source_async  # noqa: E402


async def main(limit: int | None, only: str | None) -> None:
    async with engine.connect() as conn:
        dom = (
            await conn.execute(
                select(Domain.id).where(Domain.name == "房地产政策")
            )
        ).scalar()
        if dom is None:
            print("域「房地产政策」不存在")
            return
        rows = (
            await conn.execute(
                select(Source.id, Source.name, Source.url)
                .where(Source.domain_id == dom)
                .order_by(Source.id)
            )
        ).all()
    sources = list(rows)
    if only:
        keys = {k.strip() for k in only.split(",") if k.strip()}
        sources = [
            s
            for s in sources
            if str(s[0]) in keys or any(k in s[1] for k in keys)
        ]
    if limit:
        sources = sources[:limit]

    print(f"政策域 id={dom}，共 {len(rows)} 个源，本轮实跑 {len(sources)} 个\n")

    total_added = 0
    ok_count = 0
    for sid, name, url in sources:
        try:
            res = await _fetch_source_async(sid)
        except Exception as exc:
            print(f"[ERR] {name:<26} {type(exc).__name__}: {exc}"[:150])
            continue
        added = res.get("articles_added", 0)
        found = res.get("articles_found", 0)
        skipped = res.get("articles_skipped", 0)
        success = res.get("success")
        total_added += added
        ok_count += bool(success and added >= 0)
        flag = "OK " if success and added > 0 else ("WARN" if success else "FAIL")
        print(
            f"[{flag}] {name:<26} found={found:>3} added={added:>3} skipped={skipped:>3} "
            f"{'' if success else res.get('error')}"
        )

    print(f"\n合计新增文章: {total_added}")

    async with engine.connect() as conn:
        cnt = (
            await conn.execute(
                select(func.count())
                .select_from(Article)
                .where(Article.domain_id == dom)
            )
        ).scalar()
        print(f"政策域库内文章总数: {cnt}")
        top = (
            await conn.execute(
                select(Article.title, Article.source_id, Article.published_at)
                .where(Article.domain_id == dom)
                .order_by(Article.id.desc())
                .limit(8)
            )
        ).all()
    print("\n最新入库样本:")
    for t, s, p in top:
        print(f"  [src {s}] {str(t)[:70]}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument(
        "--only",
        default=None,
        help="只跑指定源：逗号分隔的源 ID 或名称子串，如 '3559,3562' 或 '北京'",
    )
    args = parser.parse_args()
    asyncio.run(main(args.limit, args.only))
