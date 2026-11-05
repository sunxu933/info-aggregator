"""P6/P2 处置预审：只读出候选清单，不动任何数据。

P6: 发布时间回填失败的文章存量（多为混进来的非文章页）。
P2: AI企业应用域低质源存量（候选降级清单）。
"""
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

    print("========== P6: 发布时间回填失败的文章存量 ==========")
    rows = await conn.fetch(
        """
        select d.name as domain,
               count(*) as n,
               count(*) filter (where length(coalesce(a.content, '')) < 500) as short_body,
               count(*) filter (where a.created_at < now() - interval '7 days') as old_enough
        from articles a join domains d on d.id = a.domain_id
        where a.published_at is null
          and a.published_at_checked_at is not null
        group by d.name order by n desc
        """
    )
    print(f"{'域':<20} {'总数':>6} {'正文<500字':>10} {'入库>7天':>9}")
    for r in rows:
        print(f"{r['domain']:<20} {r['n']:>6} {r['short_body']:>10} {r['old_enough']:>9}")

    print("\n-- 回填失败 + 正文超短 + 已过重试窗口 的样例（候选归档）--")
    rows = await conn.fetch(
        """
        select a.id, d.name as domain, a.title, length(coalesce(a.content,'')) as body_len,
               a.published_at_checked_at
        from articles a join domains d on d.id = a.domain_id
        where a.published_at is null
          and a.published_at_checked_at is not null
          and a.published_at_checked_at < now() - interval '7 days'
          and length(coalesce(a.content, '')) < 500
        order by random() limit 12
        """
    )
    for r in rows:
        print(f"  id={r['id']} [{r['domain']}] 正文{r['body_len']}字 "
              f"{str(r['title'])[:50]!r}")

    total = await conn.fetchval(
        """
        select count(*) from articles a
        where a.published_at is null
          and a.published_at_checked_at is not null
          and a.published_at_checked_at < now() - interval '7 days'
          and length(coalesce(a.content, '')) < 500
        """
    )
    print(f"\n候选归档总量（回填失败+正文<500+过重试窗口）: {total}")

    print("\n========== P2: AI企业应用域低质源候选降级清单 ==========")
    rows = await conn.fetch(
        """
        select quality_score, count(*) n
        from sources s join domains d on d.id = s.domain_id
        where d.name='AI企业应用' and s.status='active'
        group by quality_score order by quality_score
        """
    )
    print("active 源质量分分布:")
    for r in rows:
        print(f"  q={r['quality_score']}: {r['n']} 个")

    rows = await conn.fetch(
        """
        select count(*) n from sources s join domains d on d.id=s.domain_id
        where d.name='AI企业应用' and s.status='active' and s.quality_score < 0.3
        """
    )
    print(f"\nquality_score < 0.3 的 active 源: {rows[0]['n']} 个")

    print("\n-- 这些低质源近期实际产出（是否值得继续抓）--")
    row = await conn.fetchrow(
        """
        select count(*) as n_24h
        from articles a
        join sources s on s.id = a.source_id
        join domains d on d.id = s.domain_id
        where d.name='AI企业应用' and s.status='active'
          and s.quality_score < 0.3
          and a.created_at > now() - interval '24 hours'
        """
    )
    print(f"  低质源 24h 新入库文章: {row['n_24h']}")

    print("\n-- 低质源样例（随机 12 个）--")
    rows = await conn.fetch(
        """
        select s.url, s.quality_score, s.consecutive_failures,
               s.last_fetch_at
        from sources s join domains d on d.id=s.domain_id
        where d.name='AI企业应用' and s.status='active' and s.quality_score < 0.3
        order by random() limit 12
        """
    )
    for r in rows:
        fetched = r["last_fetch_at"].strftime("%m-%d %H:%M") if r["last_fetch_at"] else "从未"
        print(f"  q={r['quality_score']} fail={r['consecutive_failures']} "
              f"last={fetched} {r['url'][:70]}")

    await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
