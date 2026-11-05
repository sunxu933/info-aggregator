"""P4 取证：僵尸 running 任务为何漏 reap（只读）。"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
BACKEND = Path(__file__).resolve().parent.parent


def database_dsn() -> str:
    env = (BACKEND / ".env").read_text(encoding="ascii")
    for line in env.splitlines():
        if line.startswith("DATABASE_URL="):
            return line.split("=", 1)[1].strip().replace(
                "postgresql+asyncpg://", "postgresql://"
            )
    raise SystemExit("DATABASE_URL not found")


async def main() -> None:
    import asyncpg

    conn = await asyncpg.connect(database_dsn())
    print("== 僵尸 running 任务的完整行 ==")
    rows = await conn.fetch(
        """
        select id, source_id, task_type, status, priority, scheduled_at,
               started_at, completed_at, retry_count, created_at, updated_at
        from fetch_tasks where id = 17064
        """
    )
    for r in rows:
        for k, v in dict(r).items():
            print(f"  {k}={v}")

    print("\n== 24h 内被 reap 的记录 ==")
    rows = await conn.fetch(
        """
        select id, source_id, status, error_message, created_at, updated_at
        from fetch_tasks
        where error_message like 'stale task reaped%'
          and updated_at > now() - interval '24 hours'
        order by id
        """
    )
    for r in rows:
        print(f"  id={r['id']} src={r['source_id']} {r['status']} "
              f"created={r['created_at']} updated={r['updated_at']}")

    print("\n== 该僵尸源的源状态 ==")
    rows = await conn.fetch(
        "select id, url, status, is_active, last_fetch_at from sources where id = 3586"
    )
    for r in rows:
        for k, v in dict(r).items():
            print(f"  {k}={v}")

    print("\n== 全库 running/pending 超 2h 的行（按 created_at） ==")
    rows = await conn.fetch(
        """
        select id, source_id, status, created_at, updated_at
        from fetch_tasks
        where status in ('running','pending')
          and created_at < now() - interval '2 hours'
        order by created_at limit 10
        """
    )
    for r in rows:
        print(f"  id={r['id']} src={r['source_id']} {r['status']} "
              f"created={r['created_at']} updated={r['updated_at']}")
    await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
