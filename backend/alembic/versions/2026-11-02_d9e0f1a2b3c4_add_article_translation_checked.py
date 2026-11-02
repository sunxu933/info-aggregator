"""Add articles.translation_checked

Revision ID: d9e0f1a2b3c4
Revises: c8d9e0f1a2b3
Create Date: 2026-11-02 18:20:00+08:00

Why this column exists
----------------------
The translation worker scans articles with ``title_zh IS NULL``. But a
Chinese article never gets a translation, so it stays ``NULL`` forever and
keeps being returned by that query. Scanning in id order, the thousands of
older Chinese articles blocked the English ones forever -- a real run
reported "Nothing to translate" while 1500+ untranslated English articles
were still waiting.

``translation_checked`` records that the worker has *decided* about an
article:

- ``True`` + ``title_zh`` set  -> translated
- ``True`` + ``title_zh`` null  -> confirmed Chinese, no translation needed
- ``False``                    -> not looked at yet

That turns the scan into a real work queue: every article is decided once,
and each run only looks at articles nobody has looked at yet.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d9e0f1a2b3c4"
down_revision: Union[str, None] = "c8d9e0f1a2b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "articles",
        sa.Column(
            "translation_checked",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("articles", "translation_checked")
