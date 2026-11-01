"""One-off: why does relevance scoring not separate on-topic from off-topic
sources in every domain?

Checks each domain's semantic config and keyword set, and compares the
relevance distribution of sources that clearly match the domain topic
against sources that clearly do not.
"""
import asyncio
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402

# Sources whose topic is unambiguous -- used as a yardstick.
OBVIOUS = {
    "domain 9 对题": ["nature.com", "tech.gmw.cn", "kimi.com", "fiddler.ai", "ibm.com"],
    "domain 9 跑题": ["sports.163.com", "life.gmw.cn", "legal.gmw.cn", "sports.sina.com.cn"],
}


async def main() -> None:
    async with get_db_context() as db:
        print("=" * 84)
        print("  1. 各域的语义配置 (S5 迁移进来的 domains.semantic_config)")
        print("=" * 84)
        q = text("SELECT id, name, keywords, semantic_config FROM domains ORDER BY id")
        for r in (await db.execute(q)).all():
            kw = r[2] or {}
            sc = r[3] or {}
            groups = {k: len(v or {}) for k, v in sc.items()} if isinstance(sc, dict) else {}
            print(f"  domain {r[0]:<3}{str(r[1])[:18]:<20}")
            print(f"      keywords        : {list(kw.keys())}  值数 {len(kw)}")
            print(f"      semantic_config : {groups if groups else '(空)'}")
            if isinstance(sc, dict) and sc.get("off_topic_groups"):
                og = sc["off_topic_groups"]
                print(f"      off_topic 组数   : {len(og)}")

        print()
        print("=" * 84)
        print("  2. 标尺: 明确对题 vs 明确跑题的源, 相关性差多少?")
        print("=" * 84)
        for label, doms in OBVIOUS.items():
            print(f"  --- {label} ---")
            for dom in doms:
                q = text(
                    """
                    SELECT count(*), round(avg(a.p1_relevance_score)::numeric, 3),
                           round(avg(a.p1_raw_score)::numeric, 3)
                    FROM articles a JOIN sources s ON s.id = a.source_id
                    WHERE a.fetched_at > now() - interval '30 days'
                      AND a.p1_relevance_score IS NOT NULL
                      AND s.url LIKE :pat
                    """
                )
                r = (await db.execute(q, {"pat": f"%{dom}%"})).first()
                if r and r[0]:
                    print(
                        f"     {dom:<24} {r[0]:>5} 篇   均相关 {str(r[1]):>6}   均p1 {str(r[2]):>6}"
                    )
                else:
                    print(f"     {dom:<24} (近30天无文章)")

        print()
        print("=" * 84)
        print("  3. 相关性分数的'双峰'来自哪里: 有 semantic_config 的域 vs 没有的域")
        print("=" * 84)
        q = text(
            """
            SELECT d.id, d.name,
                   (d.semantic_config IS NOT NULL AND d.semantic_config <> '{}') AS has_sem,
                   count(a.id) AS n,
                   round(avg(a.p1_relevance_score)::numeric, 3) AS avg_rel,
                   round(stddev_pop(a.p1_relevance_score)::numeric, 3) AS sd,
                   count(a.id) FILTER (WHERE a.p1_relevance_score >= 0.6) AS high
            FROM domains d
            LEFT JOIN articles a ON a.domain_id = d.id
                AND a.fetched_at > now() - interval '30 days'
                AND a.p1_relevance_score IS NOT NULL
            GROUP BY d.id, d.name ORDER BY d.id
            """
        )
        print(f"  {'域':<5}{'名称':<20}{'有词表':>7}{'文章':>7}{'均相关':>8}{'标准差':>8}{'>=0.6':>7}")
        for r in (await db.execute(q)).all():
            print(
                f"  {r[0]:<5}{str(r[1])[:18]:<20}{'是' if r[2] else '否':>7}{r[3] or 0:>7}"
                f"{str(r[4] or '-'):>8}{str(r[5] or '-'):>8}{r[6] or 0:>7}"
            )

        print()
        print("  语义配置样例 (domain 1):")
        r = (
            await db.execute(text("SELECT semantic_config FROM domains WHERE id=1"))
        ).first()
        if r and r[0]:
            try:
                print("   ", json.dumps(r[0], ensure_ascii=False)[:600])
            except Exception:
                print("   ", r[0])


asyncio.run(main())
