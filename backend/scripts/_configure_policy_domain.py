"""配置政策域的语义组与阶段一权重，并移除噪音媒体源。

semantic_config 三部分
----------------------
1) ``tech_groups`` —— 政策主题组。命中越多组，相关性越高（乘性系数
   0.7 + 0.3 * 命中率）。用来把"真政策"从"同域但不对题"里拉出来。
2) ``off_topic_groups`` —— 跑题组，命中就乘性扣分（每组 -0.25 系数）。
   政策频道里混着时政/股市内容，这组把它们压下去。
3) ``scoring_weights`` —— 阶段一三维权重覆盖（相关性 0.6 / 时效性 0.2 /
   重要性 0.2）。默认权重下"新 + 长"能压过"对题"。

用法::  python -u scripts/_configure_policy_domain.py
"""
import asyncio
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import engine  # noqa: E402

SEMANTIC_CONFIG = {
    # 政策主题组：命中越多，说明越是一份真正的房地产政策
    "tech_groups": {
        "调控工具": ["限购", "限售", "限贷", "首付", "房贷利率", "公积金", "契税", "增值税"],
        "供给侧": ["土地供应", "供地", "容积率", "保障性住房", "安置房", "公租房", "收储"],
        "改造更新": ["城市更新", "老旧小区", "城中村", "旧改", "棚改", "危房"],
        "交易与信贷": ["购房资格", "认筹", "摇号", "网签", "按揭", "二手房", "以旧换新"],
        "行业治理": ["预售", "现房销售", "物业服务", "租赁住房", "长租房", "网签备案"],
    },
    # 跑题组：命中即扣分（政策频道里混的时政/股市内容）
    "off_topic_groups": {
        "时政党建": ["党中央", "从严治党", "政治局", "全会", "党代会", "巡视", "干部任免"],
        "证券行情": ["涨停", "跌停", "股价", "市值", "盘中", "龙虎榜", "大宗交易", "回购股份"],
        "军事外交": ["国防", "部队", "领事", "双边会谈", "外长", "制裁"],
    },
    # 阶段一权重：相关性主导
    "scoring_weights": {"relevance": 0.60, "timeliness": 0.20, "importance": 0.20},
}

# 媒体首页源：噪音大于价值（91+14 篇全是股市/财经新闻）
NOISY_MEDIA_SOURCES = [
    ("证券时报", "https://www.stcn.com/"),
    ("每日经济新闻", "https://www.nbd.com.cn/"),
]


async def main() -> None:
    async with engine.begin() as conn:
        dom = (
            await conn.execute(
                text("SELECT id FROM domains WHERE name = '房地产政策'")
            )
        ).scalar()
        if dom is None:
            print("域「房地产政策」不存在")
            return

        await conn.execute(
            text(
                """
                UPDATE domains
                SET semantic_config = CAST(:c AS jsonb),
                    updated_at = now()
                WHERE id = :i
                """
            ),
            {"c": json.dumps(SEMANTIC_CONFIG, ensure_ascii=False), "i": dom},
        )
        print(f"域 {dom} semantic_config 已更新：")
        print(f"  tech_groups: {len(SEMANTIC_CONFIG['tech_groups'])} 组")
        print(f"  off_topic_groups: {len(SEMANTIC_CONFIG['off_topic_groups'])} 组")
        print(f"  scoring_weights: {SEMANTIC_CONFIG['scoring_weights']}")

        for name, url in NOISY_MEDIA_SOURCES:
            res = await conn.execute(
                text(
                    """
                    UPDATE sources
                    SET status = 'deleted',
                        is_active = false,
                        updated_at = now()
                    WHERE url = :url
                    """
                ),
                {"url": url},
            )
            print(f"  移除噪音媒体源 {name}: {res.rowcount} 行")

        rows = (
            await conn.execute(
                text(
                    """
                    SELECT id, name, status, is_active FROM sources
                    WHERE domain_id = :d ORDER BY id
                    """
                ),
                {"d": dom},
            )
        ).all()
        active = [r for r in rows if r[2] != "deleted" and r[3]]
        print(f"\n政策域信源：共 {len(rows)}，活跃 {len(active)}")
        for r in active:
            print(f"  [{r[0]}] {r[1]}")


if __name__ == "__main__":
    asyncio.run(main())
