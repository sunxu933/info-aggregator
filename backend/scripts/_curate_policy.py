"""政策域(23) Phase 2 配置与策展（幂等，可重复执行）。

做三件事：
1. 扩充 off_topic_groups：人事资质 / 非房建标准 / 会议活动 / 民生服务
2. 软删除"新闻动态类"信源（要闻动态、图片新闻、政务动态、部门动态…）
3. 软删除存量噪音文章（标题命中跑题词，或明显是栏目页/纯文号）

用法: python scripts/_curate_policy.py [--dry-run]
"""
import asyncio
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text as sql_text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402

DOMAIN_ID = 23

OFF_TOPIC_GROUPS = {
    # 原有三组保持不变
    "军事外交": ["国防", "部队", "领事", "双边会谈", "外长", "制裁"],
    "时政党建": ["党中央", "从严治党", "政治局", "全会", "党代会", "巡视", "干部任免"],
    "证券行情": ["涨停", "跌停", "股价", "市值", "盘中", "龙虎榜", "大宗交易", "回购股份"],
    # 新增四组：命中即不参与 fast-track 聚合
    "人事资质": [
        "注册",
        "资质",
        "名单",
        "人员名单",
        "执业资格",
        "职称",
        "专家审查",
        "委员会组成",
    ],
    "非房建标准": [
        "国家标准",
        "行业标准",
        "技术标准",
        "技术规程",
        "标准编制",
    ],
    "会议活动": [
        "现场会",
        "新闻发布会",
        "论坛",
        "讲座",
        "大讲堂",
        "培训",
        "观摩",
        "出席",
        "走访",
        "调研",
        "考察",
        "慰问",
        "颁奖",
        "表彰",
        "博览会",
        "交流会",
        "联合检查",
        "采购",
        "接访",
        "大赛",
        "评审结果",
        "招聘",
    ],
    "民生服务": [
        "走进",
        "专场",
        "夜市",
        "普法",
        "宣传周",
        "志愿",
        "零工市场",
        "便民服务",
    ],
}

# 要软删除的信源关键词（新闻动态类渠道，不是政策发布渠道）
NEWS_CHANNEL_MARKERS = (
    "要闻动态",
    "图片新闻",
    "政务动态",
    "部门动态",
    "住房保障动态",
    "沟通交流",
)

# 明显是栏目页 / 纯文号 / FAQ 的标题
JUNK_TITLE_PATTERNS = (
    re.compile(r"^[一-龥]{2,20}(委员会|住房和城乡建设局|住房和建设局|住房保障和房产局|"
               r"房屋管理局|住房和城乡建设部|住房保障局|建设局|建委|住建局|房管局|"
               r"办公厅|办公室)[-—–－|][^—–－|]{1,10}$"),
    re.compile(r"^[一-龥]{1,10}[〔\[（(]\d{4}[〕\]）)]\s*\d{1,8}\s*号?$"),
    re.compile(r"^[一-龥]{2,14}(办公室|事务中心|服务中心|管理中心|办事处)$"),
    re.compile(r"^(问|答)[：:]"),
)


def _title_is_junk(title: str) -> bool:
    t = re.sub(r"\s+", "", title or "")
    if not t:
        return True
    if any(p.match(t) for p in JUNK_TITLE_PATTERNS):
        return True
    for words in OFF_TOPIC_GROUPS.values():
        for kw in words:
            if kw in t:
                return True
    return False


async def main() -> None:
    dry = "--dry-run" in sys.argv
    async with get_db_context() as db:
        # 1) off_topic_groups
        row = (
            await db.execute(
                sql_text("SELECT semantic_config FROM domains WHERE id = :i"),
                {"i": DOMAIN_ID},
            )
        ).first()
        cfg = dict(row[0] or {})
        cfg["off_topic_groups"] = OFF_TOPIC_GROUPS

        # 2) 要软删除的信源
        src_rows = (
            await db.execute(
                sql_text(
                    "SELECT id, name, is_active, status FROM sources "
                    "WHERE domain_id = :i ORDER BY id"
                ),
                {"i": DOMAIN_ID},
            )
        ).all()
        drop_sources = [
            s
            for s in src_rows
            if any(m in (s[1] or "") for m in NEWS_CHANNEL_MARKERS) and s[2]
        ]

        # 3) 要软删除的存量文章
        art_rows = (
            await db.execute(
                sql_text(
                    "SELECT a.id, a.title, s.name FROM articles a "
                    "JOIN sources s ON s.id = a.source_id "
                    "WHERE a.domain_id = :i AND a.is_deleted = false"
                ),
                {"i": DOMAIN_ID},
            )
        ).all()
        drop_articles = [a for a in art_rows if _title_is_junk(a[1])]

        print("=== off_topic_groups ===")
        print(f"  组数 {len(OFF_TOPIC_GROUPS)}（新增 4 组）")
        print()
        print(f"=== 软删除信源（{len(drop_sources)}） ===")
        for s in drop_sources:
            print(f"  [{s[0]}] {s[1]}")
        print()
        print(f"=== 软删除文章（{len(drop_articles)} / 共 {len(art_rows)}） ===")
        for a in drop_articles:
            print(f"  [{a[0]:>5}] [{a[2][:14]:<14}] {a[1][:56]}")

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
        for s in drop_sources:
            await db.execute(
                sql_text(
                    "UPDATE sources SET is_active = false, status = 'deleted', "
                    "updated_at = now() WHERE id = :i"
                ),
                {"i": s[0]},
            )
        for a in drop_articles:
            await db.execute(
                sql_text(
                    "UPDATE articles SET is_deleted = true, updated_at = now() "
                    "WHERE id = :i"
                ),
                {"i": a[0]},
            )
        await db.commit()
        print(f"\n已写库: 配置 + {len(drop_sources)} 源 + {len(drop_articles)} 文章")


asyncio.run(main())
