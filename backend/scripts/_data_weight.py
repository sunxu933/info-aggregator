"""One-off: quantify the data-side slimming headroom with machine-checkable numbers.

Nothing is modified here -- read-only SELECTs only.
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.db.base import get_db_context  # noqa: E402


def section(title: str) -> None:
    print()
    print("=" * 76)
    print(f"  {title}")
    print("=" * 76)


async def run() -> None:
    async with get_db_context() as db:
        # ---------- 1. storage weight per table ----------
        section("1. 存储占用 TOP 20 表 (含索引)")
        q = text(
            """
            SELECT c.relname,
                   pg_size_pretty(pg_total_relation_size(c.oid))            AS total,
                   pg_size_pretty(pg_relation_size(c.oid))                  AS heap,
                   pg_size_pretty(pg_indexes_size(c.oid))                   AS idx,
                   COALESCE(st.n_live_tup, 0)
            FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            LEFT JOIN pg_stat_user_tables st ON st.relid = c.oid
            WHERE c.relkind='r' AND n.nspname='public'
            ORDER BY pg_total_relation_size(c.oid) DESC
            LIMIT 20
            """
        )
        rows = (await db.execute(q)).all()
        print(f"  {'table':<34} {'total':>10} {'heap':>10} {'idx':>10} {'rows':>9}")
        for r in rows:
            print(f"  {r[0]:<34} {r[1]:>10} {r[2]:>10} {r[3]:>10} {r[4]:>9}")

        total_db = (await db.execute(text(
            "SELECT pg_size_pretty(pg_database_size(current_database()))"))).scalar()
        print(f"\n  数据库总大小: {total_db}")

        # ---------- 2. index that nobody uses ----------
        section("2. 零扫描索引 (idx_scan = 0) -- 可删则写入更快、磁盘更小")
        q = text(
            """
            SELECT s.relname AS tbl, i.relname AS idx,
                   pg_size_pretty(pg_relation_size(i.oid)) AS size,
                   s.indexrelid, s.idx_scan
            FROM pg_stat_user_indexes s
            JOIN pg_class i ON i.oid = s.indexrelid
            WHERE s.idx_scan = 0 AND i.relkind='i'
            ORDER BY pg_relation_size(i.oid) DESC
            """
        )
        rows = (await db.execute(q)).all()
        total_zero = sum(r[3] for r in rows)
        print(f"  共 {len(rows)} 个零扫描索引, 合计 {total_zero/1024/1024:.1f} MB")
        for r in rows[:25]:
            print(f"  {r[0]:<28} {r[1]:<44} {r[2]:>9}  idx_scan={r[4]}")

        # ---------- 3. tables read only by seq scan ----------
        section("3. 纯顺序扫描表 (seq_scan >> idx_scan) -- 缺索引候选")
        q = text(
            """
            SELECT relname, seq_scan, idx_scan, n_live_tup
            FROM pg_stat_user_tables
            WHERE seq_scan > 100 AND n_live_tup > 100
            ORDER BY seq_scan DESC LIMIT 15
            """
        )
        for r in (await db.execute(q)).all():
            print(f"  {r[0]:<34} seq_scan={r[1]:<10} idx_scan={r[2]:<10} rows={r[3]}")

        # ---------- 4. task / monitoring row census ----------
        section("4. 表行数与分组分布 (精确 count(*))")
        for tbl, col in [
            ("fetch_tasks", "status"),
            ("monitoring_snapshots", None),
            ("monitoring_alerts", None),
            ("source_discoveries", "status"),
            ("sources", None),
            ("articles", None),
            ("source_links", None),
            ("scoring_feedback", None),
            ("users", None),
            ("domains", None),
        ]:
            exists = (await db.execute(text(
                "SELECT to_regclass('public.' || :t) IS NOT NULL"), {"t": tbl})).scalar()
            if not exists:
                print(f"  {tbl:<28} (表不存在)")
                continue
            n = (await db.execute(text(f'SELECT count(*) FROM "{tbl}"'))).scalar()
            print(f"  -- {tbl:<24} {n:>8} rows")
            cols = [r[0] for r in (await db.execute(text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name=:t ORDER BY ordinal_position"), {"t": tbl})).all()]
            print(f"       cols: {', '.join(cols)}")
            if col and col in cols:
                q = text(f'SELECT "{col}", count(*) FROM "{tbl}" GROUP BY 1 ORDER BY 2 DESC')
                for r in (await db.execute(q)).all():
                    print(f"       {str(r[0]):<28} {r[1]:>8}")

        # ---------- 4b. articles index breakdown ----------
        section("4b. articles 的全部索引 (74MB 索引 > 31MB 表体)")
        q = text(
            """
            SELECT i.relname,
                   pg_size_pretty(pg_relation_size(i.oid)) AS size,
                   COALESCE(s.idx_scan, 0) AS idx_scan,
                   am.amname AS method,
                   COALESCE(array_to_string(i.reloptions, ','), '') AS opts
            FROM pg_class i
            JOIN pg_index x ON x.indexrelid = i.oid
            JOIN pg_class t ON t.oid = x.indrelid
            JOIN pg_am am ON am.oid = i.relam
            LEFT JOIN pg_stat_user_indexes s ON s.indexrelid = i.oid
            WHERE t.relname = 'articles'
            ORDER BY pg_relation_size(i.oid) DESC
            """
        )
        for r in (await db.execute(q)).all():
            print(f"  {r[0]:<34} {r[1]:>9}  scan={r[2]:<9} {r[3]:<8} {r[4]}")

        # ---------- 5. fetch_tasks age ----------
        section("5. fetch_tasks 存量与时间跨度")
        q = text(
            """
            SELECT count(*) AS total,
                   min(created_at) AS oldest,
                   max(created_at) AS newest,
                   count(*) FILTER (WHERE status='completed') AS done,
                   count(*) FILTER (WHERE status='failed')    AS failed
            FROM fetch_tasks
            """
        )
        r = (await db.execute(q)).one()
        print(f"  total={r[0]}  completed={r[3]}  failed={r[4]}")
        print(f"  oldest={r[1]}  newest={r[2]}")

        # ---------- 6. sources pool ----------
        section("6. 信源池实况")
        q = text(
            """
            SELECT count(*) AS total,
                   count(*) FILTER (WHERE is_active) AS active,
                   count(*) FILTER (WHERE last_crawl_at IS NOT NULL
                                        OR last_fetch_at IS NOT NULL) AS ever_crawled,
                   count(*) FILTER (WHERE last_crawl_at IS NULL
                                        AND last_fetch_at IS NULL) AS never_crawled,
                   count(*) FILTER (WHERE update_frequency IS NULL) AS no_freq,
                   count(*) FILTER (WHERE status <> 'active') AS not_active_status
            FROM sources
            """
        )
        r = (await db.execute(q)).one()
        print(f"  total={r[0]}  is_active={r[1]}  ever_crawled={r[2]}  never_crawled={r[3]}")
        print(f"  update_frequency IS NULL={r[4]}  status<>'active'={r[5]}")
        q = text("SELECT status, count(*) FROM sources GROUP BY 1 ORDER BY 2 DESC")
        for row in (await db.execute(q)).all():
            print(f"       status={str(row[0]):<22} {row[1]:>6}")

        # ---------- 7. articles ----------
        section("7. 文章表存量")
        q = text(
            """
            SELECT count(*) AS total,
                   count(*) FILTER (WHERE is_top20)            AS top20,
                   count(*) FILTER (WHERE hidden_by_feedback)   AS hidden,
                   count(*) FILTER (WHERE embedding IS NOT NULL) AS embedded,
                   count(*) FILTER (WHERE final_rank_score IS NULL) AS no_final,
                   count(DISTINCT score_date)                   AS score_days
            FROM articles
            """
        )
        r = (await db.execute(q)).one()
        print(f"  total={r[0]}  top20={r[1]}  hidden={r[2]}  embedded={r[3]}  no_final_score={r[4]}  distinct score_date={r[5]}")

        # ---------- 8. empty tables ----------
        section("8. 空表 (schema 在但一行没有)")
        q = text(
            """
            SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE c.relkind='r' AND n.nspname='public'
            ORDER BY c.relname
            """
        )
        empties = []
        for (tbl,) in (await db.execute(q)).all():
            n = (await db.execute(text(f'SELECT count(*) FROM "{tbl}"'))).scalar()
            if n == 0:
                empties.append(tbl)
        print(f"  {len(empties)} 张空表: {', '.join(empties)}")

    print()
    print(f"  DB URL: {settings.DATABASE_URL.split('@')[-1]}")


if __name__ == "__main__":
    asyncio.run(run())
