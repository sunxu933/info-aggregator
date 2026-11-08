"""Add users.openid for WeChat mini-program silent login

Revision ID: c3d4e5f6a7b9
Revises: b2c3d4e5f6a8
Create Date: 2026-11-08 14:30:00+08:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3d4e5f6a7b9"
down_revision: Union[str, None] = "f6a7b8c9d0e1"  # 变基: 与 fetch_dispatch_id 迁移保持线性
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("openid", sa.String(length=64), nullable=True),
    )
    op.create_index(
        "ix_users_openid", "users", ["openid"], unique=True
    )


def downgrade() -> None:
    op.drop_index("ix_users_openid", table_name="users")
    op.drop_column("users", "openid")
