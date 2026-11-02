"""驱动政策域的评分与榜单：阶段一 → 聚合 → Top20。

默认**不跑阶段二（LLM）**：Top20 的入选条件只要求 final_rank_score 有值，
而聚合阶段对缺失的 p2 用 0.5 兜底（常数偏移，不影响相对排序），
所以只跑确定性的阶段一也能出可用榜单，且不消耗 LLM 日配额。

加 --with-stage2 可一并跑 LLM 精排（会占用全局 scoring_daily_limit）。

用法::
    python -u scripts/_run_policy_scoring.py
    python -u scripts/_run_policy_scoring.py --date 2026-11-02 --with-stage2
"""
import argparse
import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import engine  # noqa: E402
from app.tasks.scoring_tasks import (  # noqa: E402
    _aggregate_scores_async,
    _generate_top20_async,
    _score_stage1_async,
    _score_stage2_async,
)


async def main(date_str: str | None, with_stage2: bool) -> None:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT id, embedding IS NOT NULL FROM domains WHERE name = '房地产政策'")
            )
        ).first()
        if row is None:
            print("域「房地产政策」不存在")
            return
        domain_id = int(row[0])
        has_embedding = bool(row[1])

    target = date_str or datetime.now(UTC).replace(tzinfo=None).strftime("%Y-%m-%d")
    print(f"政策域 id={domain_id}；目标日期 {target}；域向量: {'有' if has_embedding else '无'}")

    if not has_embedding:
        print("\n[1/4] 生成域中心向量 …")
        from app.tasks.embedding_tasks import generate_domain_center_embedding

        try:
            res = await generate_domain_center_embedding(domain_id)
            print(f"  {res}")
        except Exception as exc:
            print(f"  失败（阶段一将退化为纯启发式）: {type(exc).__name__}: {exc}"[:160])

    print("\n[2/4] 阶段一评分（确定性，不烧 LLM）…")
    s1 = await _score_stage1_async(domain_id, target)
    print(f"  {s1}")

    if with_stage2:
        print("\n[3/4] 阶段二 LLM 精排（消耗全局日配额）…")
        try:
            s2 = await _score_stage2_async(domain_id, target)
            print(f"  {s2}")
        except Exception as exc:
            print(f"  失败（不影响后续聚合）: {type(exc).__name__}: {exc}"[:160])
    else:
        print("\n[3/4] 阶段二 LLM 精排：跳过（--with-stage2 可启用）")

    print("\n[4/4] 分数聚合 → Top20（fast-track 口径：纳入只有阶段一的文章）…")
    agg = await _aggregate_scores_async(domain_id, target, include_stage1_only=True)
    print(f"  聚合: {agg}")
    top = await _generate_top20_async(domain_id, target)
    print(f"  Top20: {top}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=None)
    parser.add_argument("--with-stage2", action="store_true")
    args = parser.parse_args()
    asyncio.run(main(args.date, args.with_stage2))
