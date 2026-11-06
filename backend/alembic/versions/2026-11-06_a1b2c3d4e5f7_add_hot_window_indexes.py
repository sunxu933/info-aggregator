"""Add indexes for hot time-window filters

Revision ID: a1b2c3d4e5f7
Revises: f1a2b3c4d5e6
Create Date: 2026-11-06 10:05:00+08:00

Why these indexes exist
-----------------------
Diagnosis P2-12 (2026-11-05): several high-frequency time-window queries have
no supporting index, so every admin/monitoring/scoring window query degrades
to a sequential scan as the tables grow:

- ``fetch_tasks.created_at`` — the admin dashboards (1h/24h windows, stuck-task
  sweep) and the monitor probe filter on it constantly; the table is the
  fastest-growing in the system (16k+ rows in one week).
- ``scoring_feedback.created_at`` — quality/analytics 7-day windows.
- ``sources.last_fetch_at`` — the fetch scheduler's suspended-cooldown filter
  (``_crawlable_filter``) runs against every scheduled tick, and stale-source
  sweeps order/filter on it.
- ``articles.is_top20`` — every list endpoint filters ``is_top20``; a partial
  index over the (tiny) TRUE subset keeps those lookups cheap without adding
  a full-column index on a low-cardinality boolean.

The partial index uses ``postgresql_where``; on other dialects (SQLite tests
create tables from metadata) SQLAlchemy ignores that clause safely.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f7"
down_revision: Union[str, None] = "f1a2b3c4d5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_fetch_tasks_created_at", "fetch_tasks", ["created_at"]
    )
    op.create_index(
        "ix_scoring_feedback_created_at", "scoring_feedback", ["created_at"]
    )
    op.create_index("ix_sources_last_fetch_at", "sources", ["last_fetch_at"])
    op.create_index(
        "ix_articles_top20",
        "articles",
        ["is_top20"],
        postgresql_where=sa.text("is_top20 IS TRUE"),
    )


def downgrade() -> None:
    op.drop_index("ix_articles_top20", table_name="articles")
    op.drop_index("ix_sources_last_fetch_at", table_name="sources")
    op.drop_index("ix_scoring_feedback_created_at", table_name="scoring_feedback")
    op.drop_index("ix_fetch_tasks_created_at", table_name="fetch_tasks")
