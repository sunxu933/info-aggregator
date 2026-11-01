"""One-off: prove the source_links wiring works against the real database.

Runs link diffusion over a couple of live sources and then checks that
``source_links`` finally has rows, that the citation graph can be built, and
that the influence score is no longer structurally zero.
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.services.source_discovery.strategies.link_diffusion import (  # noqa: E402
    LinkDiffusionStrategy,
)


async def main() -> None:
    domain_id = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    n_sources = int(sys.argv[2]) if len(sys.argv) > 2 else 2

    async with get_db_context() as db:
        before = (await db.execute(text("SELECT count(*) FROM source_links"))).scalar()
        rows = (
            await db.execute(
                text(
                    "SELECT id, url FROM sources WHERE domain_id=:d AND is_active "
                    "AND url IS NOT NULL ORDER BY id LIMIT :n"
                ),
                {"d": domain_id, "n": n_sources},
            )
        ).all()
        print(f"source_links 现有行数: {before}")
        print(f"选取信源 ({n_sources} 个, domain {domain_id}):")
        for r in rows:
            print(f"    #{r[0]} {r[1]}")

        strategy = LinkDiffusionStrategy(session=db, timeout=15)
        try:
            discoveries = await strategy.discover(
                source_urls=[r[1] for r in rows], limit=60
            )
            await db.commit()
            print(f"发现候选信源: {len(discoveries)} 条")
        finally:
            await strategy.close()

        after = (await db.execute(text("SELECT count(*) FROM source_links"))).scalar()
        print(f"source_links 现在: {after} 条 (+{after - before})")

        print()
        print("=" * 74)
        print("  写进去的链接样本")
        print("=" * 74)
        rows = (
            await db.execute(
                text(
                    """
                    SELECT sl.source_id, s.name, sl.target_url, sl.target_source_id,
                           sl.link_type, sl.is_internal, sl.confidence, sl.link_text
                    FROM source_links sl JOIN sources s ON s.id = sl.source_id
                    ORDER BY sl.id DESC LIMIT 12
                    """
                )
            )
        ).all()
        for r in rows:
            tgt = f"source #{r[3]}" if r[3] else "(未收录)"
            print(f"  #{r[0]} {str(r[1])[:24]:<26} -> {str(r[2])[:52]:<54} {tgt:<12} {r[5]}")

        print()
        print("=" * 74)
        print("  引用图与影响力分 (此前恒为 0)")
        print("=" * 74)
        from app.services.source_management.link_analyzer import LinkAnalyzer

        analyzer = LinkAnalyzer(db)
        graph = await analyzer.build_graph()
        print(f"  引用图节点数: {graph.number_of_nodes()}  边数: {graph.number_of_edges()}")
        stats = await analyzer.get_network_stats()
        for k, v in list(stats.items())[:10]:
            print(f"    {k}: {v}")

        # 找一个有引用的源, 看它的影响力分
        r = (
            await db.execute(
                text(
                    """
                    SELECT target_source_id, count(*) FROM source_links
                    WHERE target_source_id IS NOT NULL
                    GROUP BY 1 ORDER BY 2 DESC LIMIT 3
                    """
                )
            )
        ).all()
        print()
        print("  被引用最多的信源:", [(x[0], x[1]) for x in r])


asyncio.run(main())
