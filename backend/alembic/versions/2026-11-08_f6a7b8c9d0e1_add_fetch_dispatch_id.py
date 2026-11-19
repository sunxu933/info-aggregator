"""Add unique dispatch identity to fetch tasks

Revision ID: f6a7b8c9d0e1
Revises: e5f6a8b9c0d1
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, None] = "e5f6a8b9c0d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("fetch_tasks", sa.Column("dispatch_id", sa.String(length=36), nullable=True))
    op.create_index(
        "ix_fetch_tasks_dispatch_id",
        "fetch_tasks",
        ["dispatch_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_fetch_tasks_dispatch_id", table_name="fetch_tasks")
    op.drop_column("fetch_tasks", "dispatch_id")
