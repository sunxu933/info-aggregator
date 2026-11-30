"""add articles.is_low_quality — AI 收录质量门槛标记

2026-11-30: 用户要求"不只按相关性筛选, 文章质量也要 AI 评估, 只收录
高质量文章"。stage-2 LLM 评出的 depth 低于阈值 (settings.
quality_gate_depth_min, 默认 0.3) 的文章打上本标记 —— 栏目导航页/
词典页/纯转载类即使相关性高 (企业官网栏目页实测 p1 相关性 0.85)
也从内容流/Top20/搜索/小程序全部隐藏。分数保留可审计, 详情页按 id
仍可打开。

部署后回填: 对存量已评分文章按同一标准 UPDATE (见发布脚本)。

Revision ID: d5e6f7a8b9c0
Revises: c4d5e6f7a8b9
Create Date: 2026-11-30
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "d5e6f7a8b9c0"
down_revision: Union[str, None] = "c4d5e6f7a8b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "articles",
        sa.Column(
            "is_low_quality",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
            comment="True if the LLM quality gate rejected this article at scoring",
        ),
    )


def downgrade() -> None:
    op.drop_column("articles", "is_low_quality")
