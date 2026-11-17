"""add articles.content_zh

按需正文翻译的缓存列: 详情页「翻译正文」按钮调用 LLM 翻译正文纯文本后写回,
再次打开直接读缓存, 不重复计费。

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-11-17
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "a7b8c9d0e1f2"
down_revision: Union[str, None] = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("articles", sa.Column("content_zh", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("articles", "content_zh")
