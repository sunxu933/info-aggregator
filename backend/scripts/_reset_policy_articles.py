"""清理政策域旧文章（published_at 全空的一批），以便重抓验证日期修复。

为什么要物理删除而不是软删除
----------------------------
``ArticleStorage`` 的 URL 唯一性检查是 ``Article.url == url``，
**不排除 is_deleted**。所以软删除的旧文章依然会挡住重抓 —— 验证
"列表页日期兜底"必须先物理清掉。

范围严格限定在 domain_id = 房地产政策 的域内（本次新建的域，
数据全部来自本轮抓取，可再生）。

用法::
    python -u scripts/_reset_policy_articles.py            # 先看将删多少
    python -u scripts/_reset_policy_articles.py --execute   # 真删
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import engine  # noqa: E402


async def main(execute: bool) -> None:
    async with engine.begin() as conn:
        dom = (
            await conn.execute(
                text("SELECT id FROM domains WHERE name = '房地产政策'")
            )
        ).scalar()
        if dom is None:
            print("域不存在")
            return

        before = (
            await conn.execute(
                text(
                    """
                    SELECT count(*),
                           count(published_at),
                           count(*) FILTER (WHERE is_deleted)
                    FROM articles WHERE domain_id = :d
                    """
                ),
                {"d": dom},
            )
        ).first()
        print(f"域 id={dom}：文章 {before[0]} 篇，其中 published_at 非空 {before[1]} 篇，"
              f"已软删 {before[2]} 篇")

        if not execute:
            print("\n[dry-run] 未执行删除。加 --execute 真删。")
            return

        # 连带清理引用这些文章的评分/去重记录
        deleted = (
            await conn.execute(
                text("DELETE FROM articles WHERE domain_id = :d RETURNING id"),
                {"d": dom},
            )
        ).rowcount
        print(f"已物理删除 {deleted} 篇文章")

        # fetch_tasks 里指向该域的历史行清理掉（否则调度器会以为这些源在跑）
        ft = (
            await conn.execute(
                text("DELETE FROM fetch_tasks WHERE domain_id = :d RETURNING id"),
                {"d": dom},
            )
        ).rowcount
        print(f"已清理 {ft} 条 fetch_tasks 记录")

        after = (
            await conn.execute(
                text("SELECT count(*) FROM articles WHERE domain_id = :d"), {"d": dom}
            )
        ).scalar()
        print(f"清理后该域文章数: {after}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    asyncio.run(main(args.execute))
