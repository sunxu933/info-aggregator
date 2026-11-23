"""add articles.content_zh

按需正文翻译的缓存列: 详情页「翻译正文」按钮调用 LLM 翻译正文纯文本后写回,
再次打开直接读缓存, 不重复计费。

Revision ID: a7b8c9d0e1f2
Revises: c3d4e5f6a7b9
Create Date: 2026-11-17

2026-11-23 修正: 本文件的 revision id 原本与 2026-08-05 的
`add_feedback_article_user_unique` 撞号 (都是 a7b8c9d0e1f2), down_revision
又和 2026-11-08 的 `add_users_openid` 一样指向 f6a7b8c9d0e1 —— 同一条链
上分叉 + 同号, alembic 版本图成环, `alembic upgrade head` 自 11-17 起
在所有环境都直接失败。

修法: 08-05 那份改成 a6b7c8d9e0f1, 本文件保留 id `a7b8c9d0e1f2`
(生产库与本机库的 alembic_version 记的就是它, 且 schema 已到 11-17),
down_revision 改为接在 `add_users_openid` 之后 —— 链恢复成单线。
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "a7b8c9d0e1f2"
down_revision: Union[str, None] = "c3d4e5f6a7b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("articles", sa.Column("content_zh", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("articles", "content_zh")
