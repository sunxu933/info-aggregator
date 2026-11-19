"""Add translation retry metadata

Revision ID: e5f6a8b9c0d1
Revises: d4e5f6a8b9c0
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e5f6a8b9c0d1"
down_revision: Union[str, None] = "d4e5f6a8b9c0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("articles", sa.Column("translation_attempted_at", sa.DateTime(), nullable=True))
    op.add_column("articles", sa.Column("translation_retry_count", sa.Integer(), server_default="0", nullable=False))
    op.create_index(
        "ix_articles_translation_queue",
        "articles",
        ["translation_checked", "translation_attempted_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_articles_translation_queue", table_name="articles")
    op.drop_column("articles", "translation_retry_count")
    op.drop_column("articles", "translation_attempted_at")
