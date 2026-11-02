"""Add sources.fetch_interval_minutes

Revision ID: b7c8d9e0f1a2
Revises: a5b6c7d8e9f0
Create Date: 2026-11-01 20:10:00+00:00

Why this column exists
----------------------
The scheduler's cadence is per-strategy and hardcoded: RSS sources are
fetched hourly, web_scrape sources once per day (see
``app/tasks/fetch_tasks.py::_schedule_fetch_async``). That is fine for
blogs, but wrong for time-sensitive sources such as government policy
pages: a municipal housing bureau can publish a new notice any time of
day, and "check once per day" means the platform learns about it up to
24 hours late.

``fetch_interval_minutes`` is a per-source override:

- NULL (default) -> keep the strategy default (rss hourly / others
  daily), so the ~1,600 existing sources see no behavior change;
- N minutes      -> source is due when ``last_fetch_at < now - N min``.

Policy sources are seeded with 60.

Implementation note: the exact per-source comparison happens in Python
(``_source_fetch_due``) because interval arithmetic differs between
PostgreSQL and SQLite (the test backend). The SQL WHERE only applies a
coarse superset bound (the smallest override value present in the table,
one cheap MIN() aggregate per beat run), so no dialect-specific SQL is
needed.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7c8d9e0f1a2"
down_revision: Union[str, None] = "a5b6c7d8e9f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "sources",
        sa.Column("fetch_interval_minutes", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("sources", "fetch_interval_minutes")
