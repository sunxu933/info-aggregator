"""诊断政策域 Top20 的成分：谁该在、谁该被挡。

只读，不改库。输出候选集的分数 + 白名单/排除命中情况。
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
from app.models.domain import Domain  # noqa: E402
from app.services.policy.fields import hits_required_groups  # noqa: E402

DOMAIN_ID = 23

# 拟新增：标题层排除组（只在标题里判，不看摘要，避免误杀）
DRAFT_WORDS = [
    "征求意见",
    "公开征求",
    "意见征集",
    "公开征集",
    "征求意见稿",
    "草案",
    "听证",
    "拟立",
]

# 拟新增：住建系统里与"房地产政策"无关的领域
NON_RE_WORDS = [
    "施工安全",
    "安全生产",
    "危大工程",
    "危险性较大",
    "电子文件",
    "电子证照",
    "工程量清单",
    "计价定额",
    "定额计价",
    "综合管廊",
    "供热",
    "城镇燃气",
    "管道燃气",
    "园林绿化",
    "环境卫生",
    "垃圾处理",
    "扬尘",
    "噪声",
    "渣土",
    "建筑垃圾",
    "防汛",
    "抗震",
    "消防",
    "人防",
    "应急",
    "工程质量安全",
    "勘察设计",
    "施工图审查",
    "竣工验收",
    "档案管理",
    "财务",
    "预算",
    "招标投标",
    "评标",
    "文明施工",
]


async def main() -> None:
    async with get_db_context() as db:
        dom = (
            await db.execute(select(Domain).where(Domain.id == DOMAIN_ID))
        ).scalar_one()
        cfg = dom.semantic_config or {}
        req = cfg.get("required_groups") or {}
        off = cfg.get("off_topic_groups") or {}

        rows = (
            await db.execute(
                select(
                    Article.id,
                    Article.title,
                    Article.published_at,
                    Article.doc_type,
                    Article.doc_region,
                    Article.doc_issuing_authority,
                    Article.p1_relevance_score,
                    Article.p1_timeliness_score,
                    Article.final_rank_score,
                    Article.is_top20,
                    Article.daily_rank,
                )
                .where(
                    Article.domain_id == DOMAIN_ID,
                    Article.is_deleted.is_(False),
                )
                .order_by(Article.final_rank_score.is_(None), Article.final_rank_score.desc())
            )
        ).all()

    print(f"候选集 {len(rows)} 篇 | 白名单组: {list(req)} | 排除组: {list(off)}\n")

    n_req = n_off = n_draft = n_nonre = 0
    for r in rows:
        title = r[1] or ""
        pub = r[2].strftime("%m-%d") if r[2] else "无日期"
        hit_req = hits_required_groups(title, req)
        hit_off = any(
            kw.lower() in title.lower()
            for kws in off.values()
            for kw in kws
        )
        hit_draft = any(w in title for w in DRAFT_WORDS)
        hit_nonre = any(w in title for w in NON_RE_WORDS)
        flags = []
        if not hit_req:
            flags.append("白名单挡")
        if hit_off:
            flags.append("已排除")
        if hit_draft:
            flags.append("征稿")
        if hit_nonre:
            flags.append("非房")
        if hit_req:
            n_req += 1
        if hit_off:
            n_off += 1
        if hit_draft:
            n_draft += 1
        if hit_nonre:
            n_nonre += 1

        mark = f"#{r[10]}" if r[9] else ("   " if r[8] is None else " + ")
        print(
            f"{mark} rel={r[6]:.3f} time={r[7]:.3f} rank={r[8] if r[8] is None else round(r[8], 4)} "
            f"[{pub}] {title[:56]}  {'|'.join(flags)}"
        )
        if r[9]:
            bits = " ".join(
                f"{k}={v}"
                for k, v in (
                    ("文种", r[3]),
                    ("地区", r[4]),
                    ("机构", r[5]),
                )
                if v
            )
            if bits:
                print(f"        {bits}")

    print(
        f"\n汇总: 过白名单 {n_req} | 命中已排除组 {n_off} | "
        f"命中征稿词 {n_draft} | 命中非房词 {n_nonre}"
    )
    survive = sum(
        1
        for r in rows
        if hits_required_groups(r[1] or "", req)
        and not any(kw.lower() in (r[1] or "").lower() for kws in off.values() for kw in kws)
        and not any(w in (r[1] or "") for w in DRAFT_WORDS)
        and not any(w in (r[1] or "") for w in NON_RE_WORDS)
    )
    print(f"叠加新排除后剩 {survive} 篇（榜单容量 20）")


asyncio.run(main())
