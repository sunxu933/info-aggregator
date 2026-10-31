"""One-off: prove the vector-based relevance scoring still works after the
IVFFlat index was dropped (the embedding path is exercised end to end).
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.tasks.scoring_tasks import _score_stage1_async  # noqa: E402


async def main() -> None:
    domain_id = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    print(f"=== 对 domain {domain_id} 跑阶段一打分 ===")
    result = await _score_stage1_async(domain_id, None)
    for k, v in result.items():
        print(f"  {k} = {v}")

    async with get_db_context() as db:
        q = text(
            """
            SELECT count(*) AS total,
                   count(*) FILTER (WHERE p1_raw_score IS NOT NULL) AS scored,
                   count(*) FILTER (WHERE p1_relevance_score IS NOT NULL) AS rel,
                   count(*) FILTER (WHERE embedding IS NOT NULL) AS with_vec
            FROM articles
            WHERE domain_id = :d AND score_date = (SELECT max(score_date) FROM articles)
            """
        )
        r = (await db.execute(q, {"d": domain_id})).one()
        print(f"\n  该域最新评分日: 总数={r[0]} 已出 p1={r[1]} 已出相关性={r[2]} 带向量={r[3]}")


asyncio.run(main())
