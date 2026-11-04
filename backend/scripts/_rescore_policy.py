"""新城市政策源入库后，跑完整评分链路并打印最终榜单。

embedding -> 阶段一评分 -> 政策字段抽取 -> 快车道重排。
"""
import asyncio
import os
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.source import Source  # noqa: E402
from app.tasks.embedding_tasks import _generate_embeddings_async  # noqa: E402
from app.tasks.policy_tasks import _extract_policy_fields_async  # noqa: E402
from app.tasks.scoring_tasks import (  # noqa: E402
    _refresh_top20_for_domain,
    _score_stage1_async,
)

DOMAIN_ID = 23

Q = """
    SELECT a.daily_rank, a.title, a.published_at, a.doc_type, a.doc_region,
           a.doc_number, a.doc_issuing_authority, s.name
    FROM articles a JOIN sources s ON s.id = a.source_id
    WHERE a.domain_id = 23 AND a.is_top20 AND a.is_deleted = false
    ORDER BY a.daily_rank
"""

CITY_Q = """
    SELECT s.name, count(*), count(*) FILTER (WHERE a.published_at IS NOT NULL),
           max(a.published_at)
    FROM articles a JOIN sources s ON s.id = a.source_id
    WHERE a.domain_id = 23 AND a.is_deleted = false AND s.is_active
    GROUP BY s.name ORDER BY s.name
"""


async def main() -> None:
    emb = await _generate_embeddings_async(DOMAIN_ID, None, 50)
    print(f"embedding: {emb.get('articles_embedded')} 篇")

    st1 = await _score_stage1_async(DOMAIN_ID, None)
    print(f"阶段一: {st1.get('articles_scored')} 篇")

    ext = await _extract_policy_fields_async(DOMAIN_ID, 500, force=True)
    print(f"字段抽取: {ext}")

    top = await _refresh_top20_for_domain(DOMAIN_ID, None)
    print(f"快车道: 聚合 {top['aggregated']} 篇，入榜 {top['top20_count']} 篇\n")

    async with get_db_context() as db:
        rows = (await db.execute(sql_text := Q)).all()
        cities = (await db.execute(sql_text := CITY_Q)).all()

    print("=== 政策域 Top20 ===")
    for r in rows:
        pub = r[2].strftime("%m-%d") if r[2] else "无日期"
        print(f"{r[0]:>2}. [{pub}] {r[1][:52]}")
        bits = " | ".join(
            f"{k}={v}"
            for k, v in (
                ("文种", r[3]), ("地区", r[4]), ("文号", r[5]), ("机构", r[6])
            )
            if v
        )
        if bits:
            print(f"      {bits}")

    print("\n=== 各源产出 ===")
    for c in cities:
        last = c[3].strftime("%m-%d") if c[3] else "无"
        print(f"  {c[1]:>4} 篇（有日期 {c[2]:>3}）最新 {last}  {c[0][:38]}")


asyncio.run(main())
