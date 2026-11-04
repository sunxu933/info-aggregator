"""配置政策域的语义组与阶段一权重，并移除噪音媒体源。

semantic_config 五部分
----------------------
1) ``tech_groups`` —— 政策主题组。命中越多组，相关性越高（乘性系数
   0.7 + 0.3 * 命中率）。用来把"真政策"从"同域但不对题"里拉出来。
2) ``required_groups`` —— **白名单**。命中任意一组才算该域要的东西。
   政策域的两组是"公文文种"和"新政信号" —— 白名单比负向词表可靠，
   负向词永远列不全，白名单只需说清"要什么"。
3) ``title_exclude_groups`` —— **标题层排除**。白名单放行、但明确不要的
   （征求意见稿、住建系统的非房产领域）。只看标题，不参与打分惩罚。
4) ``off_topic_groups`` —— 跑题组，命中就乘性扣分（每组 -0.25 系数）。
   政策频道里混着时政/股市内容，这组把它们压下去。
5) ``scoring_weights`` —— 阶段一三维权重（相关性 0.4 / 时效性 0.4 /
   重要性 0.2）。时效性权重给到 0.4：政策域要的是"**及时**了解新政"。

⚠️ 这个脚本会**整体覆盖** ``domains.semantic_config`` —— 它是政策域配置
的唯一真源。要改配置就改这里，别直接 UPDATE 库（否则下次跑脚本会丢）。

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
    # 白名单：命中任意一组才算该域要的东西
    "required_groups": {
        # 公文文种 —— 真新政的稳定外部特征
        "政策文种": [
            "通知", "办法", "意见", "规定", "条例", "细则", "公告", "通告",
            "指引", "决定", "批复", "方案", "措施", "公示", "规章", "规则",
            "解读", "政策", "发文",
        ],
        # 新政信号 —— 载体有两种：政策原文，以及报道新政的新闻
        "新政信号": ["新政", "新规", "出台", "印发", "修订", "废止"],
    },
    # 标题层排除：白名单放行、但明确不要的。只看标题，不参与打分惩罚。
    "title_exclude_groups": {
        # 还没生效的草案 —— 对"及时了解各地新政"没有价值
        "征求意见稿": [
            "征求意见", "公开征求", "意见征集", "公开征集", "草案",
        ],
        # 住建系统里与房地产政策无关的领域（确实是公文，但不是房产政策）
        "非房产领域": [
            "施工安全", "安全生产", "危大工程", "危险性较大",
            "工程质量安全", "工程质量检测", "电子文件", "电子证照",
            "工程量清单", "计价定额", "定额计价", "招标投标",
            "综合管廊", "供热", "燃气", "园林绿化", "环境卫生", "城市环卫",
            "垃圾处理", "建筑垃圾", "白蚁", "勘察设计", "竣工验收",
            "抗震设防", "防汛", "消防设计审查", "消防验收", "档案管理",
            "城市建设档案", "文明施工", "绿色施工", "扬尘", "渣土",
            "城市管理执法", "汇总表",
            # 建材产业与绿色建筑 —— 住建部发的，但不是房地产政策
            # （实测："北京市住建委…关于对本市新型墙体材料专项基金和散装水泥
            # 专项资金开展集中返退工作的通知""广州市住建局关于新建建筑执行
            # 《广东省可再生能源建筑应用系统设计技术导则》相关事宜的通知"）
            "墙体材料", "散装水泥", "可再生能源建筑", "建筑节能",
        ],
        # 评奖表彰 —— 不是政策
        "评奖表彰": ["科学技术奖", "优质工程奖", "奖项"],
    },
    # 跑题组：命中即扣分（政策频道里混的时政/股市内容）
    "off_topic_groups": {
        # "中共中央"也要挡：中央文件（如"中共中央 国务院关于发展新质生产力的
        # 意见"）确实是公文、也过得了文种白名单，但与房地产政策无关。
        # 只挡"中共中央"不挡"国务院" —— 国务院办公厅发的文件里有大量
        # 真政策（国办发〔2021〕22号 城镇老旧小区改造等）。
        "时政党建": [
            "党中央", "中共中央", "从严治党", "政治局", "全会", "党代会",
            "巡视", "干部任免",
        ],
        "证券行情": ["涨停", "跌停", "股价", "市值", "盘中", "龙虎榜", "大宗交易", "回购股份"],
        "军事外交": ["国防", "部队", "领事", "双边会谈", "外长", "制裁"],
        "人事资质": [
            "注册", "资质", "名单", "人员名单", "执业资格", "职称",
            "专家审查", "委员会组成", "特种作业人员", "安管人员",
        ],
        "会议活动": [
            "现场会", "新闻发布会", "论坛", "讲座", "大讲堂", "培训", "观摩",
            "出席", "走访", "调研", "考察", "慰问", "颁奖", "表彰", "博览会",
            "交流会", "联合检查", "采购", "接访", "大赛", "评审结果", "招聘",
            "吹风会",
        ],
        "民生服务": [
            "走进", "专场", "夜市", "普法", "宣传周", "志愿", "零工市场",
            "便民服务",
        ],
        "非房建标准": ["国家标准", "行业标准", "技术标准", "技术规程", "标准编制"],
    },
    # 阶段一权重：时效性与相关性并列 —— 政策域要的是"及时了解新政"
    "scoring_weights": {"relevance": 0.40, "timeliness": 0.40, "importance": 0.20},
    # 榜单时效闸门：只留最近 N 天发布的文章
    "top20_max_age_days": 90,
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
        print(f"  required_groups: {len(SEMANTIC_CONFIG['required_groups'])} 组")
        print(
            f"  title_exclude_groups: "
            f"{len(SEMANTIC_CONFIG['title_exclude_groups'])} 组"
        )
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
