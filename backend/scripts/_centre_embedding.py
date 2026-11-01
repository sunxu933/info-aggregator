"""One-off: which domains actually have a centre embedding?

The relevance score has two paths:
  * article.embedding AND domain.embedding present -> cosine similarity
  * otherwise -> keyword match + semantic groups (the fallback)

Domains without a centre embedding fall back to keyword matching, and a
domain whose keywords are English business phrases scores everything at
roughly the same baseline. This measures which path each domain takes.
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
        print("=" * 78)
        print("  各域的中心向量 (domains.embedding)")
        print("=" * 78)
        q = text(
            """
            SELECT id, name, embedding IS NOT NULL AS has,
                   coalesce(pg_column_size(embedding) / 4, 0) AS dim
            FROM domains ORDER BY id
            """
        )
        print(f"  {'域':<5}{'名称':<22}{'有中心向量':>11}{'维度':>7}")
        for r in (await db.execute(q)).all():
            print(f"  {r[0]:<5}{str(r[1])[:20]:<22}{str(r[2]):>11}{r[3]:>7}")

        print()
        print("=" * 78)
        print("  相关性走的是哪条路径, 以及区分度")
        print("=" * 78)
        q = text(
            """
            SELECT d.id, d.name,
                   (d.embedding IS NOT NULL) AS has_centre,
                   count(a.id) AS arts,
                   count(a.id) FILTER (WHERE a.embedding IS NOT NULL) AS with_emb,
                   round(avg(a.p1_relevance_score)::numeric, 3) AS avg_rel,
                   round(stddev_pop(a.p1_relevance_score)::numeric, 3) AS sd
            FROM domains d
            LEFT JOIN articles a ON a.domain_id = d.id
                AND a.fetched_at > now() - interval '30 days'
            GROUP BY d.id, d.name ORDER BY d.id
            """
        )
        print(f"  {'域':<5}{'名称':<18}{'中心向量':>9}{'文章':>7}{'有emb':>7}{'均相关':>8}{'标准差':>8}")
        for r in (await db.execute(q)).all():
            print(
                f"  {r[0]:<5}{str(r[1])[:16]:<18}{'有' if r[2] else '无':>9}"
                f"{r[3] or 0:>7}{r[4] or 0:>7}{str(r[5] or '-'):>8}{str(r[6] or '-'):>8}"
            )

        print()
        print("=" * 78)
        print("  domain 9 的文章: 有 embedding 但域无中心向量 -> 落回关键词路径")
        print("=" * 78)
        q = text(
            """
            SELECT count(*) AS total,
                   count(*) FILTER (WHERE embedding IS NOT NULL) AS with_emb,
                   count(DISTINCT source_id) AS srcs
            FROM articles
            WHERE domain_id = 9 AND fetched_at > now() - interval '30 days'
            """
        )
        r = (await db.execute(q)).one()
        print(f"  文章 {r[0]} 篇, 其中有 embedding {r[1]} 篇, 来自 {r[2]} 个信源")
        print("  => 文章有向量, 但域没中心向量 -> 全部落回关键词匹配 -> 分数几乎一样")

        print()
        print("  domain 9 的 domain keywords (关键词路径唯一可用的信号):")
        q = text("SELECT keywords FROM domains WHERE id=9")
        kw = (await db.execute(q)).scalar()
        if isinstance(kw, dict):
            for k, v in kw.items():
                print(f"     {k} = {v}")


asyncio.run(main())
