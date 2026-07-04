"""add_domain_feedback_aggregation

P0 #9b (2026-06-30): 新建领域级反馈聚合表 DomainFeedbackAggregation,
按 (domain_id, score_date) 唯一约束, 存储每日每个领域的人工反馈汇总指标.

当前 ScoringFeedback 是按 article_id 逐条存储, 无法直接支撑领域级看板.
本迁移新增 domain_feedback_aggregations 表, 由 Celery 定时任务维护.

Revision ID: e0f1a2b3c4d6
Revises: 8f1a2b3c4d5e
Create Date: 2026-06-30 15:40:00.000000+08:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e0f1a2b3c4d6'
down_revision: Union[str, None] = '8f1a2b3c4d5e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'domain_feedback_aggregations',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('domain_id', sa.Integer(), nullable=False),
        sa.Column('score_date', sa.Date(), nullable=False),
        sa.Column('total_feedback', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('avg_quality_score', sa.Float(), nullable=False, server_default='0.0'),
        sa.Column('avg_relevance_score', sa.Float(), nullable=False, server_default='0.0'),
        sa.Column('top20_quality_avg', sa.Float(), nullable=True),
        sa.Column('model_accuracy', sa.Float(), nullable=True),
        sa.Column('total_top20', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ['domain_id'],
            ['domains.id'],
            name='fk_domain_feedback_agg_domain_id',
            ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'domain_id',
            'score_date',
            name='uq_domain_score_date',
        ),
    )


def downgrade() -> None:
    op.drop_table('domain_feedback_aggregations')
