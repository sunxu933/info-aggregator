"""add_fetch_strategy_to_source_and_discovery

Revision ID: 74314415cd79
Revises: a1b2c3d4e5f6
Create Date: 2026-06-27 07:39:28.611585+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '74314415cd79'
down_revision: Union[str, None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add fetch_strategy column to sources table
    op.add_column(
        'sources',
        sa.Column('fetch_strategy', sa.String(length=50),
                  server_default='rss', nullable=False),
    )

    # Add fetch_strategy column to source_discoveries table
    op.add_column(
        'source_discoveries',
        sa.Column('fetch_strategy', sa.String(length=50),
                  server_default='rss', nullable=False),
    )


def downgrade() -> None:
    op.drop_column('source_discoveries', 'fetch_strategy')
    op.drop_column('sources', 'fetch_strategy')
