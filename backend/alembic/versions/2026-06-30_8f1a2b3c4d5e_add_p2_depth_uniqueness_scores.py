"""add_p2_depth_uniqueness_scores

Revision ID: 8f1a2b3c4d5e
Revises: 74314415cd79
Create Date: 2026-06-30 10:50:00.000000+08:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8f1a2b3c4d5e'
down_revision: Union[str, None] = '74314415cd79'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Stage 2 真语义列: 之前 p2_citation_score / p2_cross_link_score 是借用字段名,
    # 现在引入 p2_depth_score / p2_uniqueness_score 作为设计 6.3 的真语义列。
    # 旧列保留 (观察期 1 周不删), 防止既有评分数据失效。
    op.add_column(
        'articles',
        sa.Column('p2_depth_score', sa.Float(), nullable=True),
    )
    op.add_column(
        'articles',
        sa.Column('p2_uniqueness_score', sa.Float(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('articles', 'p2_uniqueness_score')
    op.drop_column('articles', 'p2_depth_score')