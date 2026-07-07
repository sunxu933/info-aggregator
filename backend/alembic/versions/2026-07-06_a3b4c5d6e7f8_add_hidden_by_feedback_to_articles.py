"""add_hidden_by_feedback_to_articles

Revision ID: a3b4c5d6e7f8
Revises: f2c3d4e5a6b7
Create Date: 2026-07-06 11:00:00.000000+08:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a3b4c5d6e7f8'
down_revision: Union[str, None] = 'f2c3d4e5a6b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Negative user feedback (score<=2) hides the article from Top20.
    # server_default='false' backfills existing rows so NOT NULL succeeds on populated tables.
    op.add_column(
        'articles',
        sa.Column(
            'hidden_by_feedback',
            sa.Boolean(),
            nullable=False,
            server_default=sa.text('false'),
        ),
    )


def downgrade() -> None:
    op.drop_column('articles', 'hidden_by_feedback')
