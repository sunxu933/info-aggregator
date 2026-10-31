"""One-off: the two architecture questions the slimming work left open.

1. **Throughput ceiling** -- the fetch worker runs ``--pool=solo`` (one task
   at a time). Is the arrival rate above or below the service rate?
2. **Scoring pipeline gap** -- how many articles reach stage 1 but never get
   a final score? Those rows are both a capability gap and a data backlog.
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402


async def main() -> None:
    async with get_db_context() as db:
        print("=" * 72)
        print("  1. 采集吞吐: 服务率 vs 需求率")
        print("=" * 72)
        q = text(
            """
            SELECT count(*) AS n,
                   avg(extract(epoch FROM (completed_at - started_at))) AS avg_s,
                   percentile_cont(0.5) WITHIN GROUP (
                       ORDER BY extract(epoch FROM (completed_at - started_at))
                   ) AS med_s,
                   max(extract(epoch FROM (completed_at - started_at))) AS max_s
            FROM fetch_tasks
            WHERE status='completed' AND started_at IS NOT NULL
              AND completed_at IS NOT NULL
              AND started_at > (now() AT TIME ZONE 'UTC') - interval '3 hours'
            """
        )
        r = (await db.execute(q)).one()
        n, avg_s, med_s, max_s = r
        if avg_s:
            per_hour = 3600 / float(avg_s)
            print(f"  近 3 小时完成 {n} 次抓取")
            print(f"  单次平均耗时 {float(avg_s):.1f}s (中位 {float(med_s):.1f}s, 最长 {float(max_s):.0f}s)")
            print(f"  => 单线程(solo 池)服务率上限 ≈ {per_hour:.0f} 次/小时 = {per_hour*24:.0f} 次/天")
        q = text(
            """
            SELECT count(*) FROM sources
            WHERE is_active AND status='active' AND consecutive_failures < 3
            """
        )
        active = (await db.execute(q)).scalar()
        print(f"  每轮需求: {active} 个可抓信源 (rss 每天 1 次 + web_scrape 每天 1 次)")
        if avg_s:
            need_h = active / 24
            have_h = 3600 / float(avg_s)
            verdict = "需求 < 服务率 (有余量)" if need_h < have_h else "需求 > 服务率 (结构性积压)"
            print(f"  需求率 ≈ {need_h:.0f} 次/小时 vs 服务率 ≈ {have_h:.0f} 次/小时  => {verdict}")

        print()
        print("=" * 72)
        print("  2. 打分流水线断裂: 过了阶段一却没出最终分")
        print("=" * 72)
        q = text(
            """
            SELECT
                count(*) FILTER (WHERE p1_raw_score IS NOT NULL) AS p1_done,
                count(*) FILTER (WHERE p1_raw_score IS NOT NULL
                                   AND final_rank_score IS NULL) AS p1_no_final,
                count(*) FILTER (WHERE final_rank_score IS NOT NULL) AS has_final,
                count(*) FILTER (WHERE p2_raw_score IS NOT NULL) AS p2_done
            FROM articles
            """
        )
        r = (await db.execute(q)).one()
        print(f"  阶段一已完成      : {r[0]}")
        print(f"  其中没有最终分    : {r[1]}  ({r[1]*100//max(r[0],1)}%)")
        print(f"  有最终分          : {r[2]}")
        print(f"  阶段二跑过        : {r[3]}")

        q = text(
            """
            SELECT processing_status, count(*),
                   count(*) FILTER (WHERE p2_raw_score IS NOT NULL) AS p2,
                   count(*) FILTER (WHERE final_rank_score IS NOT NULL) AS fin
            FROM articles GROUP BY 1 ORDER BY 2 DESC
            """
        )
        print(f"  {'processing_status':<22}{'总数':>7}{'有p2':>7}{'有最终分':>9}")
        for row in (await db.execute(q)).all():
            print(f"  {str(row[0]):<22}{row[1]:>7}{row[2]:>7}{row[3]:>9}")

        print()
        print("  按 score_date 看 (阶段二本该覆盖的日期):")
        q = text(
            """
            SELECT score_date, count(*) AS n,
                   count(*) FILTER (WHERE p2_raw_score IS NOT NULL) AS p2,
                   count(*) FILTER (WHERE final_rank_score IS NOT NULL) AS fin
            FROM articles WHERE score_date IS NOT NULL
            GROUP BY 1 ORDER BY 1 DESC LIMIT 8
            """
        )
        for row in (await db.execute(q)).all():
            print(f"    {str(row[0])[:10]:<14}{row[1]:>6}{row[2]:>7}{row[3]:>9}")

        print()
        print("=" * 72)
        print("  3. 数据库可回收空间 (删了行但文件没缩)")
        print("=" * 72)
        q = text(
            """
            SELECT pg_size_pretty(pg_database_size(current_database())) AS total,
                   (SELECT pg_size_pretty(sum(pg_total_relation_size(c.oid)))
                    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE c.relkind='r' AND n.nspname='public') AS tables,
                   (SELECT pg_size_pretty(pg_total_relation_size(c.oid))
                    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE c.relkind='r' AND n.nspname='public'
                      AND c.relname='articles') AS articles_tbl,
                   (SELECT pg_size_pretty(pg_total_relation_size(c.oid))
                    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE c.relkind='r' AND n.nspname='public'
                      AND c.relname='fetch_tasks') AS fetch_tasks_tbl
            """
        )
        r = (await db.execute(q)).one()
        print(f"  数据库总计 {r[0]} / 各表合计 {r[1]}")
        print(f"  articles {r[2]}   fetch_tasks {r[3]}")


asyncio.run(main())
