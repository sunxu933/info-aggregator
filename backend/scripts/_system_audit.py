"""系统体检：一次性收集当前问题清单的证据（只读，不改任何数据）。

输出分五块：fetch_tasks / sources / articles / monitoring / redis+API。
"""
import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
BACKEND = Path(__file__).resolve().parent.parent


def database_dsn() -> str:
    env = (BACKEND / ".env").read_text(encoding="ascii")
    for line in env.splitlines():
        if line.startswith("DATABASE_URL="):
            url = line.split("=", 1)[1].strip()
            return url.replace("postgresql+asyncpg://", "postgresql://")
    raise SystemExit("DATABASE_URL not found")


NOW = datetime.now(timezone.utc).replace(tzinfo=None)


async def q(conn, title, sql, args=None):
    try:
        rows = await conn.fetch(sql, *(args or []))
        print(f"\n== {title}")
        if not rows:
            print("   (无行)")
        for r in rows:
            vals = []
            for k, v in dict(r).items():
                if isinstance(v, timedelta):
                    v = f"{v.total_seconds()/60:.0f}min"
                elif isinstance(v, datetime):
                    v = v.strftime("%m-%d %H:%M")
                vals.append(f"{k}={v}")
            print("   " + " | ".join(vals))
        return rows
    except Exception as exc:  # noqa: BLE001
        print(f"\n== {title}\n   查询失败: {exc!r}")
        return []


async def main() -> None:
    import asyncpg

    conn = await asyncpg.connect(database_dsn())
    try:
        print(f"===== 1. fetch_tasks（现在 {NOW:%m-%d %H:%M} UTC） =====")

        await q(conn, "1.1 状态分布（全表）", """
            select status, count(*) n, max(updated_at) latest
            from fetch_tasks group by status order by n desc
        """)

        await q(conn, "1.2 running 卡死（updated_at 超 30 分钟未动）", """
            select count(*) n, min(updated_at) oldest, max(updated_at) newest,
                   now() - min(updated_at) as oldest_age
            from fetch_tasks
            where status='running' and updated_at < now() - interval '30 minutes'
        """)

        await q(conn, "1.3 running 全部", """
            select id, source_id, status, started_at, updated_at
            from fetch_tasks where status='running' order by updated_at limit 10
        """)

        await q(conn, "1.4 pending 堆积", """
            select count(*) n, min(created_at) oldest,
                   now() - min(created_at) as oldest_age
            from fetch_tasks where status='pending'
        """)

        await q(conn, "1.5 采集成功率 1h / 24h", """
            select
              count(*) filter (where created_at > now() - interval '1 hour') as n_1h,
              count(*) filter (where created_at > now() - interval '1 hour' and status in ('completed')) as ok_1h,
              count(*) filter (where created_at > now() - interval '24 hours') as n_24h,
              count(*) filter (where created_at > now() - interval '24 hours' and status='completed') as ok_24h,
              count(*) filter (where created_at > now() - interval '24 hours' and status='failed') as fail_24h
            from fetch_tasks
            where status in ('completed','failed')
        """)

        await q(conn, "1.6 失败但无 error_message（24h）", """
            select count(*) n from fetch_tasks
            where status='failed' and error_message is null
              and created_at > now() - interval '24 hours'
        """)

        await q(conn, "1.7 24h 失败原因 top10", """
            select coalesce(left(error_message, 60), 'NULL') reason, count(*) n
            from fetch_tasks
            where status='failed' and created_at > now() - interval '24 hours'
            group by 1 order by n desc limit 10
        """)

        print("\n===== 2. sources =====")
        await q(conn, "2.1 全局状态分布", """
            select status, count(*) n from sources group by status order by n desc
        """)

        await q(conn, "2.2 连续失败分布", """
            select
              count(*) filter (where consecutive_failures >= 5) as ge5,
              count(*) filter (where consecutive_failures between 1 and 4) as mid,
              count(*) filter (where consecutive_failures = 0 or consecutive_failures is null) as zero
            from sources
        """)

        await q(conn, "2.3 每域源健康（top 8 域）", """
            select d.name, count(*) total,
              count(*) filter (where s.status='active') active,
              count(*) filter (where s.status='suspended') suspended,
              count(*) filter (where s.consecutive_failures >= 5) failing
            from sources s join domains d on d.id = s.domain_id
            group by d.name order by total desc limit 8
        """)

        await q(conn, "2.4 从未抓取过的 active 源", """
            select count(*) n from sources
            where status='active' and last_fetch_at is null
        """)

        await q(conn, "2.5 死链/重定向源样例（suspended & 失败>=10）", """
            select s.url, s.consecutive_failures, s.status
            from sources s
            where s.consecutive_failures >= 10 and s.status='suspended'
            order by s.consecutive_failures desc limit 8
        """)

        print("\n===== 3. articles =====")
        await q(conn, "3.1 总量与覆盖", """
            select count(*) total,
              count(*) filter (where created_at > now() - interval '24 hours') as new_24h,
              count(*) filter (where embedding is null) as emb_null,
              count(*) filter (where published_at is null) as pub_null,
              count(*) filter (where final_rank_score is not null) as ranked,
              pg_size_pretty(pg_total_relation_size('articles')) as disk_size
            from articles
        """)

        await q(conn, "3.2 每域文章量", """
            select d.name, count(*) n from articles a
            join domains d on d.id = a.domain_id
            group by d.name order by n desc limit 8
        """)

        await q(conn, "3.3 待翻译/待回填存量", """
            select
              count(*) filter (where translated_at is null and translation_checked = false) as trans_unchecked,
              count(*) filter (where published_at is null and published_at_checked_at is null) as pub_backlog
            from articles
        """)

        print("\n===== 4. monitoring & 表膨胀 =====")
        await q(conn, "4.1 活跃告警", """
            select alert_type, severity, message, last_seen_at
            from monitoring_alerts where status='active'
            order by last_seen_at desc limit 10
        """)

        await q(conn, "4.2 快照表大小", """
            select count(*) n, max(checked_at) latest from monitoring_snapshots
        """)

        await q(conn, "4.3 fetch_tasks 总行数", """
            select count(*) n from fetch_tasks
        """)

    finally:
        await conn.close()

    print("\n===== 5. redis & 监控 API =====")
    try:
        import redis as redis_mod

        r = redis_mod.Redis(host="127.0.0.1", port=6379, decode_responses=True)
        info = r.info("memory")
        print(f"   redis used_memory={info['used_memory_human']} "
              f"peak={info['peak_memory_human']} keys={r.dbsize()}")
        for queue in ("default", "fetch", "discovery", "scoring", "celery"):
            depth = r.llen(queue)
            if depth:
                print(f"   队列 {queue}: {depth} 条待处理")
        unacked = r.zcard(r.key_pattern and "unacked" or "unacked")
        print(f"   unacked(执行中): {unacked}")
    except Exception as exc:  # noqa: BLE001
        print(f"   redis 检查失败: {exc!r}")

    try:
        import httpx

        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get("http://localhost:8000/api/v1/monitor/status")
            body = resp.json()
            print(f"   /monitor/status -> {resp.status_code}")
            print("   " + json.dumps(body, ensure_ascii=False, default=str)[:1200])
    except Exception as exc:  # noqa: BLE001
        print(f"   监控 API 检查失败: {exc!r}")


if __name__ == "__main__":
    asyncio.run(main())
