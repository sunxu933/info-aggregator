"""Add articles.published_at_checked_at

Revision ID: e0f1a2b3c4d5
Revises: d9e0f1a2b3c4
Create Date: 2026-11-03 22:40:00+08:00

Why this column exists
----------------------
The published-date backfill task picks candidates with
``published_at IS NULL ... ORDER BY a.id LIMIT n``. Articles whose date cannot
be extracted (dead links, and — more importantly — pages that are not articles
at all: report listing pages, tag pages, product pages) stay ``NULL`` forever,
so they keep winning the head of that ordering and are re-fetched every single
run.

Measured on the live database (2026-11-03): the task reported ``0/100`` filled
for nine consecutive hourly runs while the same ~100 head articles were
re-fetched each time, and the 5,500 articles behind them never got a chance.

``published_at_checked_at`` records that the backfill has *looked at* an
article, whether or not a date was found:

- ``NULL``          -> never tried
- a timestamp      -> tried at that time (``published_at`` may or may not be set)

The candidate query then skips articles tried within
``published_date_backfill_retry_days`` days, so each article is retried on a
retry window instead of spinning forever at the head of the queue.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e0f1a2b3c4d5"
down_revision: Union[str, None] = "d9e0f1a2b3c4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "articles",
        sa.Column(
            "published_at_checked_at",
            sa.DateTime(),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_articles_published_at_checked_at",
        "articles",
        ["published_at_checked_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_articles_published_at_checked_at", table_name="articles")
    op.drop_column("articles", "published_at_checked_at")
