"""政策域 Phase 2 配置更新 + 停用信源的遗留文章清理（幂等）。

用法: python scripts/_policy_phase2.py [--dry-run]
"""
import asyncio
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text as sql_text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402

DOMAIN_ID = 23

# 必需语义组（白名单）：命中任意一组才算政策。
#
# "真新政"有稳定的外部特征：公文文种。评论稿/宣传稿没有。
REQUIRED_GROUPS = {
    "政策文种": [
        "通知",
        "办法",
        "意见",
        "规定",
        "条例",
        "细则",
        "公告",
        "通告",
        "指引",
        "决定",
        "批复",
        "方案",
        "措施",
        "公示",
        "规章",
        "规则",
        "解读",
        "政策",
        "发文",
    ],
    # 新政信号：报道"某地出了什么新政策"的稿子。
    #
    # 为什么这一组必要：政策跟踪的载体有两种 —— 政策原文（通知/办法）和
    # 报道新政的新闻（"南京市出台商品住房销售新政"）。只认公文文种会把
    # 后者全挡掉，但它们恰恰是"及时了解各地新政"最直接的来源。
    # 而纯宣传稿（"托起安居梦 筑就幸福家"、"津彩时光·'城'意满满"）和
    # 会议稿（"…大会在沪举行"）两组都不命中，会被正确排除。
    "新政信号": [
        "新政",
        "新规",
        "出台",
        "印发",
        "修订",
        "废止",
    ],
}

# 时效闸门：榜单只看最近多少天发布的文章
#
# 为什么是 90 天：政策域是 11 月初新建的，首次抓取把各站**归档页**里的
# 历史文件也拉了下来（存量横跨 2025-03 → 2026-11）。30 天窗口只剩 8 篇，
# 榜单太空；90 天窗口 63 篇，够填满 Top20，而一年的旧文被挡在外面。
# 真正的"新政优先"由时效性权重（0.4）和重算后的时效性分数保证。
MAX_AGE_DAYS = 90

# 阶段一权重（域级覆盖）：相关性 0.4 / 时效性 0.4 / 重要性 0.2。
#
# 之前是 0.6/0.2/0.2 —— 那是"一篇新但跑题的时政新闻压过相关性 0.8 的真
# 政策"时调的。现在跑题新闻已经被 off_topic 组和文种白名单挡在门外，
# 可以把权重还给时效性：政策跟踪要的是"最近有哪些新政"，不是"历史上最
# 相关的那几篇"。
SCORING_WEIGHTS = {"relevance": 0.4, "timeliness": 0.4, "importance": 0.2}


async def main() -> None:
    dry = "--dry-run" in sys.argv
    async with get_db_context() as db:
        row = (
            await db.execute(
                sql_text("SELECT semantic_config FROM domains WHERE id = :i"),
                {"i": DOMAIN_ID},
            )
        ).first()
        cfg = dict(row[0] or {})
        cfg["required_groups"] = REQUIRED_GROUPS
        cfg["top20_max_age_days"] = MAX_AGE_DAYS
        cfg["scoring_weights"] = SCORING_WEIGHTS

        # 停用信源的遗留文章
        leftovers = (
            await db.execute(
                sql_text(
                    "SELECT a.id, a.title, s.name FROM articles a "
                    "JOIN sources s ON s.id = a.source_id "
                    "WHERE a.domain_id = :i AND a.is_deleted = false "
                    "AND (s.is_active = false OR s.status = 'deleted')"
                ),
                {"i": DOMAIN_ID},
            )
        ).all()

        # 候选池规模（应用白名单 + 时效闸门后还剩多少）
        pool = (
            await db.execute(
                sql_text(
                    "SELECT a.id, a.title, a.published_at FROM articles a "
                    "WHERE a.domain_id = :i AND a.is_deleted = false "
                    "AND a.final_rank_score IS NOT NULL"
                ),
                {"i": DOMAIN_ID},
            )
        ).all()

        cutoff = datetime_cutoff()
        kept = []
        for r in pool:
            t = (r[1] or "").replace(" ", "")
            # 命中任意一组即通过（与 _hits_required_groups 同口径）
            if not any(
                kw in t for words in REQUIRED_GROUPS.values() for kw in words
            ):
                continue
            if r[2] is not None and r[2] < cutoff:
                continue
            kept.append(r)

        print(f"候选池(final_rank 非空): {len(pool)}")
        print(f"  文种白名单 + {MAX_AGE_DAYS} 天闸门后: {len(kept)}")
        print()
        print(f"=== 停用信源的遗留文章（{len(leftovers)}） ===")
        for r in leftovers:
            print(f"  [{r[0]:>5}] [{r[2][:14]:<14}] {r[1][:50]}")

        if dry:
            print("\n(dry-run, 未写库)")
            return

        await db.execute(
            sql_text(
                "UPDATE domains SET semantic_config = CAST(:cfg AS jsonb), "
                "updated_at = now() WHERE id = :i"
            ),
            {"cfg": json.dumps(cfg, ensure_ascii=False), "i": DOMAIN_ID},
        )
        for r in leftovers:
            await db.execute(
                sql_text(
                    "UPDATE articles SET is_deleted = true, updated_at = now() "
                    "WHERE id = :i"
                ),
                {"i": r[0]},
            )
        await db.commit()
        print(f"\n已写库: 配置 + 软删 {len(leftovers)} 篇遗留文章")


def datetime_cutoff():
    from datetime import UTC, datetime, timedelta

    today = datetime.now(UTC).replace(tzinfo=None, hour=0, minute=0, second=0)
    return today - timedelta(days=MAX_AGE_DAYS)


asyncio.run(main())
