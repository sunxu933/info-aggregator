"""一次性清理：AI企业应用域 0 分源降级停用 + 其全部文章物理删除。

用户决策（2026-11-05）：宁缺毋滥 —— quality_score=0 的 active 源
（2026-08 出链扩散批量入池、无过滤的遗留垃圾，约 698 个）降级 inactive，
其产出的全部文章（约 6602 篇，占该域文章 90%）物理删除。

用法：
    python _cleanup_zero_score_sources.py            # dry-run：只打印计数
    python _cleanup_zero_score_sources.py --apply    # 实际执行

动作（单事务，任一步失败整体回滚）：
    1. 锁定目标源行（FOR UPDATE，稳定集合）
    2. 删 scoring_feedback 子记录（article_id 指向目标文章）
    3. 清 articles.duplicate_of 指向目标文章的引用（自引用 FK）
    4. 删目标源的全部文章
    5. 源降级：is_active=False, status='inactive', updated_at=now()
       （与 source_management.manager.deactivate_source 同一约定，
        调度 _crawlable_filter 的两个分支都不会再捞到 inactive）
事务提交后最多再做 3 轮清扫，处理清理期间在途抓取任务插入的零星文章。

备份：删除前把文章元数据导出 logs/deleted_articles_zero_score_YYYY-MM-DD.csv
（id/source_id/URL/标题/发布与入库时间/Top20 标记；正文与向量不备份 ——
均为垃圾页，URL 可追溯、源已停用不会再产出）。
"""
import asyncio
import csv
import sys
from datetime import date
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
BACKEND = Path(__file__).resolve().parent.parent

CRITERION = """
select s.id from sources s join domains d on d.id = s.domain_id
where d.name = 'AI企业应用' and s.status = 'active' and s.quality_score = 0
"""


def database_dsn() -> str:
    env = (BACKEND / ".env").read_text(encoding="ascii")
    for line in env.splitlines():
        if line.startswith("DATABASE_URL="):
            return line.split("=", 1)[1].strip().replace(
                "postgresql+asyncpg://", "postgresql://"
            )
    raise SystemExit("DATABASE_URL not found")


def n_from_status(status: str) -> int:
    return int(status.split()[-1])


async def fetch_article_meta(conn, src_ids: list[int]) -> list[dict]:
    return await conn.fetch(
        """
        select a.id, a.source_id, a.url, a.title,
               a.published_at, a.created_at, a.is_top20
        from articles a where a.source_id = any($1::int[])
        order by a.id
        """,
        src_ids,
    )


def write_backup_csv(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(
            ["id", "source_id", "url", "title", "published_at", "created_at", "is_top20"]
        )
        for r in rows:
            w.writerow(
                [
                    r["id"],
                    r["source_id"],
                    r["url"],
                    r["title"],
                    r["published_at"],
                    r["created_at"],
                    r["is_top20"],
                ]
            )


def append_backup_csv(path: Path, rows: list[dict]) -> None:
    with open(path, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        for r in rows:
            w.writerow(
                [
                    r["id"],
                    r["source_id"],
                    r["url"],
                    r["title"],
                    r["published_at"],
                    r["created_at"],
                    r["is_top20"],
                ]
            )


async def main(apply: bool) -> None:
    import asyncpg

    conn = await asyncpg.connect(database_dsn())

    # ---- 0) 快照（dry-run 与 apply 共用同一口径）----
    src_rows = await conn.fetch(CRITERION)
    src_ids = [r["id"] for r in src_rows]
    print(f"目标源（AI企业应用 / active / quality_score=0）: {len(src_ids)} 个")

    art_rows = await fetch_article_meta(conn, src_ids)
    n_feedback = (
        await conn.fetchval(
            "select count(*) from scoring_feedback where article_id in"
            " (select id from articles where source_id = any($1::int[]))",
            src_ids,
        )
        if src_ids
        else 0
    )
    n_dupref = (
        await conn.fetchval(
            "select count(*) from articles where duplicate_of in"
            " (select id from articles where source_id = any($1::int[]))",
            src_ids,
        )
        if src_ids
        else 0
    )
    n_top20 = sum(1 for r in art_rows if r["is_top20"])

    print(f"待删文章: {len(art_rows)} 篇（其中带 Top20 标记: {n_top20}）")
    print(f"将一并删除 scoring_feedback 子记录: {n_feedback} 条")
    print(f"将清空的 duplicate_of 引用: {n_dupref} 条")

    if not src_ids:
        print("没有符合条件的源，退出。")
        await conn.close()
        return

    if not apply:
        print("\n[dry-run] 未执行。加 --apply 实际执行。")
        await conn.close()
        return

    # ---- 1) 备份文章元数据 ----
    backup = (
        BACKEND.parent / "logs" / f"deleted_articles_zero_score_{date.today()}.csv"
    )
    if backup.exists():
        raise SystemExit(f"备份文件已存在，拒绝覆盖: {backup}")
    backup.parent.mkdir(parents=True, exist_ok=True)
    write_backup_csv(backup, art_rows)
    print(f"\n已备份文章元数据: {backup} ({len(art_rows)} 行)")

    # ---- 2) 主事务 ----
    async with conn.transaction():
        locked = await conn.fetch(CRITERION + " for update")
        locked_ids = [r["id"] for r in locked]
        if set(locked_ids) != set(src_ids):
            raise SystemExit(
                f"锁定期间目标集合漂移（{len(src_ids)} -> {len(locked_ids)}），中止"
            )

        c1 = n_from_status(
            await conn.execute(
                "delete from scoring_feedback where article_id in"
                " (select id from articles where source_id = any($1::int[]))",
                locked_ids,
            )
        )
        c2 = n_from_status(
            await conn.execute(
                "update articles set duplicate_of = null where duplicate_of in"
                " (select id from articles where source_id = any($1::int[]))",
                locked_ids,
            )
        )
        c3 = n_from_status(
            await conn.execute(
                "delete from articles where source_id = any($1::int[])",
                locked_ids,
            )
        )
        c4 = n_from_status(
            await conn.execute(
                "update sources set is_active = false, status = 'inactive',"
                " updated_at = now() where id = any($1::int[])",
                locked_ids,
            )
        )
        if c4 != len(locked_ids):
            raise SystemExit(
                f"源降级行数不符（{c4} != {len(locked_ids)}），整体回滚"
            )
        print(
            f"主事务完成: scoring_feedback 删 {c1} 条, duplicate_of 清 {c2} 条,"
            f" 文章删 {c3} 篇, 源降级 {c4} 个（已提交）"
        )

    # ---- 3) 在途清扫（抓取任务在主事务后才提交的零星文章）----
    for i in range(1, 4):
        left = await conn.fetchval(
            "select count(*) from articles where source_id = any($1::int[])",
            src_ids,
        )
        if not left:
            print(f"第 {i} 轮清扫: 无在途残留")
            break
        late = await fetch_article_meta(conn, src_ids)
        async with conn.transaction():
            await conn.execute(
                "delete from scoring_feedback where article_id in"
                " (select id from articles where source_id = any($1::int[]))",
                src_ids,
            )
            await conn.execute(
                "delete from articles where source_id = any($1::int[])", src_ids
            )
        append_backup_csv(backup, late)
        print(f"第 {i} 轮清扫: 补删 {len(late)} 篇在途文章（已追加进备份 CSV）")

    # ---- 4) 终态核对 ----
    remain = await conn.fetchval(
        "select count(*) from articles where source_id = any($1::int[])", src_ids
    )
    print("\n== 终态 ==")
    print(f"目标源残留文章: {remain} 篇（应为 0）")
    stats = await conn.fetch(
        """
        select s.status, count(*) n from sources s
        join domains d on d.id = s.domain_id
        where d.name = 'AI企业应用' group by s.status order by n desc
        """
    )
    for r in stats:
        print(f"  AI企业应用域源 status={r['status']}: {r['n']}")
    domain_articles = await conn.fetchval(
        """
        select count(*) from articles a join domains d on d.id = a.domain_id
        where d.name = 'AI企业应用'
        """
    )
    print(f"  AI企业应用域剩余文章: {domain_articles} 篇")

    await conn.close()


if __name__ == "__main__":
    asyncio.run(main(apply="--apply" in sys.argv))
