"""add articles.p2_reasoning

LLM 精排时返回的"推荐理由" (评分 prompt 里的 reasoning 字段, ≤100 字)。
此前被解析后丢弃 —— 用户只能看到裸分数 ("较差 0.24"), 不知道为什么推荐。
落库后随接口下发, 在卡片上展示 (2026-11-25 评审: reasoning 上榜展示,
裸分数退居次要位置)。

Revision ID: c4d5e6f7a8b9
Revises: a7b8c9d0e1f2
Create Date: 2026-11-26
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "c4d5e6f7a8b9"
down_revision: Union[str, None] = "a7b8c9d0e1f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("articles", sa.Column("p2_reasoning", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("articles", "p2_reasoning")
