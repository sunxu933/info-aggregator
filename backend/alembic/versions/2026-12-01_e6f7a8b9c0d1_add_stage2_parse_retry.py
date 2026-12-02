"""add bounded retry counter for unparseable stage-2 responses

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
Create Date: 2026-12-01
"""
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "e6f7a8b9c0d1"
down_revision: Union[str, None] = "d5e6f7a8b9c0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "articles",
        sa.Column(
            "stage2_parse_retry_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
            comment="Number of unparseable stage-2 responses; capped to prevent repeat billing",
        ),
    )


def downgrade() -> None:
    op.drop_column("articles", "stage2_parse_retry_count")
