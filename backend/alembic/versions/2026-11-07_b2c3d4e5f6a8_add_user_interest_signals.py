"""Add user_interest_signals for passive interest profiling

Revision ID: b2c3d4e5f6a8
Revises: a1b2c3d4e5f7
Create Date: 2026-11-07 10:20:00+08:00

无感偏好采集: 用户点击"阅读原文"、搜索、推荐域接受/忽略都落一行信号。
兴趣画像与"推荐新领域"功能 (app/services/interest_service.py +
app/api/routers/interests.py) 由这些行聚合推导, 无需用户填写偏好问卷。
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID as PG_UUID, JSON

# revision identifiers, used by Alembic.
revision: str = "b2c3d4e5f6a8"
down_revision: Union[str, None] = "a1b2c3d4e5f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "user_interest_signals",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", PG_UUID(as_uuid=True), nullable=False),
        sa.Column("signal_type", sa.String(length=32), nullable=False),
        sa.Column(
            "article_id",
            sa.Integer(),
            sa.ForeignKey("articles.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("detail", JSON(), nullable=True),
        sa.Column("weight", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
    )
    op.create_index("ix_uis_user_created", "user_interest_signals", ["user_id", "created_at"])
    op.create_index("ix_uis_type", "user_interest_signals", ["signal_type"])


def downgrade() -> None:
    op.drop_index("ix_uis_type", table_name="user_interest_signals")
    op.drop_index("ix_uis_user_created", table_name="user_interest_signals")
    op.drop_table("user_interest_signals")
