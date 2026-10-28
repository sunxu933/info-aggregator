"""Add domains.semantic_config and seed the PropTech domains (S5)

Revision ID: e3f4a5b6c7d8
Revises: d2e3f4a5b6c7
Create Date: 2026-10-28

The stage-1 relevance scorer carried the PropTech vocabulary in code and
applied it to every domain. An AI-news domain was therefore scored against
"smart building" / "IoT" / "building robot" groups -- a domain that has
nothing to do with them.

The vocabulary moves into ``domains.semantic_config``:

    {
      "tech_groups":      {"group": ["keyword", ...]},   # positive signal
      "news_groups":      {"group": ["keyword", ...]},   # pure-news signal
      "off_topic_groups": {"category": ["keyword", ...]}  # penalty signal
    }

The two real-estate domains get exactly the vocabulary the code had, so
their scoring is unchanged; every other domain gets no configuration and
is no longer scored against PropTech vocabulary.
"""

import json

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "e3f4a5b6c7d8"
down_revision = "d2e3f4a5b6c7"
branch_labels = None
depends_on = None

PROPTECH_CONFIG = {
    "tech_groups": {
        "地产科技": ["PropTech", "proptech", "PropTech", "房产科技", "地产科技"],
        "智慧空间": [
            "智能家居", "智慧楼宇", "智慧社区", "智慧园区", "全屋智能",
            "智能门锁", "智能安防", "智能照明", "homekit", "米家", "鸿蒙",
            "smart home system", "building automation",
        ],
        "物联网AI": [
            "物联网", "IoT", "iot", "智能硬件", "传感器", "zigbee",
            "z-wave", "Matter协议", "edge computing",
        ],
        "BIM与数字化": [
            "BIM", "bim", "数字孪生", "智慧工地", "智慧消防", "能耗管理",
            "智能抄表", "digital twin",
        ],
        "机器人服务": [
            "建筑机器人", "巡检机器人", "清洁机器人", "配送机器人", "服务机器人",
            "construction robot", "inspection robot", "drone scanning",
        ],
        "AI房产应用": [
            "AI listing", "AI valuation", "AI mortgage", "algorithmic pricing",
            "machine learning real estate", "AI home search",
        ],
        "虚拟现实": [
            "virtual tour", "3D tour", "VR tour", "metaverse real estate",
            "augmented reality home",
        ],
        "智能建筑": [
            "smart building", "intelligent building", "building management system",
            "HVAC automation", "energy efficient building",
        ],
    },
    "news_groups": {
        "房产买卖": [
            "housing market", "home price", "mortgage rate", "real estate market",
            "home sales",
        ],
        "租金报告": [
            "rent report", "rental market", "affordable housing", "landlord", "tenant",
        ],
    },
    "off_topic_groups": {
        "通用AI": [
            "ChatGPT", "GPT-4", "OpenAI", "大语言模型", "LLM", "AI聊天",
            "AI写作", "AI绘画", "artificial general intelligence", "AGI",
        ],
        "电商消费": [
            "双十一", "618", "直播带货", "网红", "抖音带货", "shopping",
            "e-commerce", "Amazon Prime", "retail sale",
        ],
        "游戏娱乐": [
            "游戏", "电竞", "王者荣耀", "吃鸡", "原神", "gaming", "esports",
            "video game", "PlayStation", "Xbox",
        ],
        "汽车": [
            "汽车", "电动车", "新能源车", "自动驾驶", "特斯拉", "比亚迪",
            "electric vehicle", "EV", "Tesla", "self-driving",
        ],
        "医疗健康": [
            "医院", "医生", "药品", "医疗", "医保", "healthcare", "hospital",
            "medical", "drug", "pharma",
        ],
        "社交媒体": [
            "twitter", "instagram", "facebook", "tiktok", "社交媒体", "网红",
            "influencer",
        ],
    },
}

# The two real-estate domains. Matched by name so the migration does not
# depend on ids that could differ between environments.
REALESTATE_DOMAIN_NAMES = ("房产科技 PropTech", "地产科技化")


def upgrade() -> None:
    op.add_column(
        "domains",
        sa.Column("semantic_config", sa.dialects.postgresql.JSONB(), nullable=True),
    )
    payload = json.dumps(PROPTECH_CONFIG, ensure_ascii=False)
    for name in REALESTATE_DOMAIN_NAMES:
        op.execute(
            sa.text(
                "UPDATE domains SET semantic_config = CAST(:cfg AS jsonb) WHERE name = :name"
            ).bindparams(cfg=payload, name=name),
        )


def downgrade() -> None:
    op.drop_column("domains", "semantic_config")
