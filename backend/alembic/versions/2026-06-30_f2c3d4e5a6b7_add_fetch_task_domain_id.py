"""add_fetch_task_domain_id

遗漏修复 (2026-06-30): FetchTask 模型缺 domain_id 列,
导致 api/routers/tasks.py:58 的 FetchTask.domain_id 查询 AttributeError.

Revision ID: f2c3d4e5a6b7
Revises: e0f1a2b3c4d6
Create Date: 2026-06-30 16:30:00.000000+08:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f2c3d4e5a6b7'
down_revision: Union[str, None] = 'e0f1a2b3c4d6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'fetch_tasks',
        sa.Column(
            'domain_id',
            sa.Integer(),
            nullable=True,
        ),
    )
    op.create_foreign_key(
        'fk_fetch_task_domain_id',
        'fetch_tasks',
        'domains',
        ['domain_id'],
        ['id'],
        ondelete='SET NULL',
    )


def downgrade() -> None:
    op.drop_constraint('fk_fetch_task_domain_id', 'fetch_tasks', type_='foreignkey')
    op.drop_column('fetch_tasks', 'domain_id')
