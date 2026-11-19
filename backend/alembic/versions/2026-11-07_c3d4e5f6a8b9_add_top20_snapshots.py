"""Add immutable daily Top20 snapshots

Revision ID: c3d4e5f6a8b9
Revises: b2c3d4e5f6a8
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c3d4e5f6a8b9"
down_revision: Union[str, None] = "b2c3d4e5f6a8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "top20_snapshots",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("domain_id", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.Column("score_date", sa.Date(), nullable=False),
        sa.Column("daily_rank", sa.Integer(), nullable=False),
        sa.Column("final_score", sa.Float(), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["article_id"], ["articles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["domain_id"], ["domains.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("domain_id", "score_date", "article_id", name="uq_top20_snapshot_domain_date_article"),
        sa.UniqueConstraint("domain_id", "score_date", "daily_rank", name="uq_top20_snapshot_domain_date_rank"),
    )
    op.create_index(
        "ix_top20_snapshots_domain_date",
        "top20_snapshots",
        ["domain_id", "score_date"],
    )


def downgrade() -> None:
    op.drop_index("ix_top20_snapshots_domain_date", table_name="top20_snapshots")
    op.drop_table("top20_snapshots")
