"""重算政策域的阶段一分数（新权重/新语义组），然后聚合 + 重排 Top20。

阶段一只处理"还没评分"的文章，所以重算需要先把该域文章的状态打回
pending（并清掉 p1 分数），再跑一次阶段一。

用法::
    python -u scripts/_rescore_policy_domain.py
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import engine  # noqa: E402
from app.tasks.scoring_tasks import (  # noqa: E402
    _aggregate_scores_async,
    _generate_top20_async,
    _score_stage1_async,
)

RESET_SQL = """
UPDATE articles
SET processing_status = 'pending',
    p1_relevance_score = NULL, p1_relevance_confidence = NULL,
    p1_timeliness_score = NULL, p1_timeliness_confidence = NULL,
    p1_importance_score = NULL, p1_importance_confidence = NULL,
    p1_raw_score = NULL, p1_raw_confidence = NULL,
    score_date = NULL,
    updated_at = now()
WHERE domain_id = :d AND processing_status <> 'pending'
"""


async def main(reset: bool) -> None:
    async with engine.begin() as conn:
        dom = (
            await conn.execute(
                text("SELECT id FROM domains WHERE name = '房地产政策'")
            )
        ).scalar()
        if dom is None:
            print("域「房地产政策」不存在")
            return
        if reset:
            res = await conn.execute(text(RESET_SQL), {"d": dom})
            print(f"已重置 {res.rowcount} 篇文章的阶段一分数（等待重算）")

    s1 = await _score_stage1_async(dom, None)
    print(f"阶段一: {s1}")
    agg = await _aggregate_scores_async(dom, None, include_stage1_only=True)
    print(f"聚合: {agg}")
    top = await _generate_top20_async(dom, None)
    print(f"Top20: {top}")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--no-reset", action="store_true", help="不重置已有分数（只补新文章）"
    )
    args = parser.parse_args()
    asyncio.run(main(reset=not args.no_reset))
