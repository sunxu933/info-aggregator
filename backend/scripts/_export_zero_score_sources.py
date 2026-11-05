"""导出 AI企业应用域 quality_score=0 的全部 active 源清单（只读）。

输出：
1. 统计：按站点域名分组 top、按 source_type、按入池月份、文章产出分布
2. 完整 CSV：logs/zero_score_sources_2026-11-05.csv
"""
import asyncio
import csv
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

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


def host_of(url: str) -> str:
    try:
        return urlparse(url).netloc.lower() or "(无)"
    except Exception:  # noqa: BLE001
        return "(解析失败)"


async def main() -> None:
    import asyncpg

    conn = await asyncpg.connect(database_dsn())

    rows = await conn.fetch(
        """
        select s.id, s.url, s.source_type, s.status, s.quality_score,
               s.consecutive_failures, s.created_at, s.last_fetch_at
        from sources s join domains d on d.id = s.domain_id
        where d.name = 'AI企业应用'
          and s.status = 'active'
          and s.quality_score = 0
        order by s.id
        """
    )
    print(f"0 分 active 源总数: {len(rows)}\n")

    # 文章产出（按源聚合）
    art_counts = {
        r["source_id"]: r["n"]
        for r in await conn.fetch(
            """
            select source_id, count(*) n from articles
            where source_id is not null group by source_id
            """
        )
    }

    by_host = Counter()
    by_type = Counter()
    by_month = Counter()
    produced = 0
    total_articles = 0
    for r in rows:
        by_host[host_of(r["url"])] += 1
        by_type[r["source_type"] or "(空)"] += 1
        by_month[r["created_at"].strftime("%Y-%m")] += 1
        n = art_counts.get(r["id"], 0)
        if n:
            produced += 1
            total_articles += n

    print("== 按站点域名 top 25 ==")
    for h, n in by_host.most_common(25):
        print(f"  {n:>4}  {h}")
    print(f"  ... 共 {len(by_host)} 个不同域名")

    print("\n== 按 source_type ==")
    for t, n in by_type.most_common():
        print(f"  {t}: {n}")

    print("\n== 按入池月份（created_at）==")
    for m, n in sorted(by_month.items()):
        print(f"  {m}: {n}")

    print(f"\n== 文章产出 ==")
    print(f"  产出过文章的源: {produced}/{len(rows)}")
    print(f"  累计文章数: {total_articles}")

    print("\n== 产出文章最多的 10 个 0 分源 ==")
    top = sorted(rows, key=lambda r: art_counts.get(r["id"], 0), reverse=True)[:10]
    for r in top:
        print(f"  {art_counts.get(r['id'], 0):>5} 篇  {r['url'][:75]}")

    out = BACKEND.parent / "logs" / "zero_score_sources_2026-11-05.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "id", "域名", "类型", "URL", "质量分", "连续失败",
                "累计文章数", "最后抓取", "入池时间",
            ]
        )
        for r in rows:
            w.writerow(
                [
                    r["id"],
                    host_of(r["url"]),
                    r["source_type"],
                    r["url"],
                    r["quality_score"],
                    r["consecutive_failures"],
                    art_counts.get(r["id"], 0),
                    r["last_fetch_at"].strftime("%Y-%m-%d %H:%M") if r["last_fetch_at"] else "",
                    r["created_at"].strftime("%Y-%m-%d"),
                ]
            )
    print(f"\n完整清单已导出: {out} ({len(rows)} 行)")

    await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
