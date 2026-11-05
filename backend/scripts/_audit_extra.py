"""补充检查：AI企业应用域源质量 + redis 队列深度（只读）。"""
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
    print("== AI企业应用域源质量抽查（随机 15 个 active）==")
    rows = await conn.fetch(
        """
        select s.url, s.quality_score, s.consecutive_failures
        from sources s join domains d on d.id=s.domain_id
        where d.name='AI企业应用' and s.status='active'
        order by random() limit 15
        """
    )
    for r in rows:
        print(f"  q={r['quality_score']} fail={r['consecutive_failures']} {r['url'][:80]}")

    print("\n== 该域质量分覆盖 ==")
    row = await conn.fetchrow(
        """
        select count(*) total,
          count(*) filter (where quality_score is not null) scored,
          count(*) filter (where quality_score >= 0.7) good
        from sources s join domains d on d.id=s.domain_id
        where d.name='AI企业应用'
        """
    )
    print(f"  total={row['total']} scored={row['scored']} good(>=0.7)={row['good']}")

    row = await conn.fetchrow(
        """
        select count(*) n from articles a join domains d on d.id=a.domain_id
        where d.name='AI企业应用' and a.created_at > now() - interval '24 hours'
        """
    )
    print(f"\n== 该域 24h 新入库文章: {row['n']} ==")
    await conn.close()

    import redis as rm

    r = rm.Redis(host="127.0.0.1", port=6379, decode_responses=True)
    info = r.info()
    print(f"\n== redis: used={info['used_memory_human']} keys={r.dbsize()} ==")
    for q in ("default", "fetch", "discovery", "scoring", "celery"):
        d = r.llen(q)
        if d:
            print(f"  队列 {q}: {d} 条")
    print(f"  unacked(执行中): {r.zcard('unacked')}")


if __name__ == "__main__":
    asyncio.run(main())
