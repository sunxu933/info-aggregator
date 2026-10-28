"""Drop five production-dead columns (S2)

Revision ID: d2e3f4a5b6c7
Revises: c1d2e3f4a5b6
Create Date: 2026-10-28

The columns were removed after a mechanical scan of every column of every
public table (``scripts/_split_dead_columns.py``): a column qualified for
deletion when its name appeared ONLY in the ORM mapping, the test fixtures
and the historical migrations -- never in a schema, router, service or task
-- and the production table held no value for it.

    fetch_tasks.backoff_seconds                    0 rows
    scoring_feedback.corrected_timeliness_score    0 rows
    scoring_feedback.corrected_importance_score     0 rows
    scoring_feedback.corrected_citation_score       0 rows
    scoring_feedback.is_incorporated                written only by
                                                    ``mark_incorporated()``,
                                                    which had no caller

Not dropped here (they need a product decision, not a schema change):

* ``source_links`` -- the whole table has 0 rows because ``link_analyzer``
  is never called. ``target_url`` is its NOT NULL core column, so dropping
  a few columns would leave the table inconsistent; the table itself is
  listed for the next round.
* the columns that are exposed through Pydantic response schemas
  (``articles.p2_reference_count`` etc.) -- removing them changes the wire
  format and needs a frontend/API pass.
"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "d2e3f4a5b6c7"
down_revision = "c1d2e3f4a5b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("ix_scoring_feedback_is_incorporated", table_name="scoring_feedback")
    op.drop_column("scoring_feedback", "is_incorporated")
    op.drop_column("scoring_feedback", "corrected_citation_score")
    op.drop_column("scoring_feedback", "corrected_importance_score")
    op.drop_column("scoring_feedback", "corrected_timeliness_score")
    op.drop_column("fetch_tasks", "backoff_seconds")


def downgrade() -> None:
    op.add_column(
        "fetch_tasks",
        sa.Column("backoff_seconds", sa.Integer(), nullable=True),
    )
    op.add_column(
        "scoring_feedback",
        sa.Column("corrected_timeliness_score", sa.Float(), nullable=True),
    )
    op.add_column(
        "scoring_feedback",
        sa.Column("corrected_importance_score", sa.Float(), nullable=True),
    )
    op.add_column(
        "scoring_feedback",
        sa.Column("corrected_citation_score", sa.Float(), nullable=True),
    )
    op.add_column(
        "scoring_feedback",
        sa.Column("is_incorporated", sa.Boolean(), nullable=True),
    )
    op.execute("UPDATE scoring_feedback SET is_incorporated = false "
               "WHERE is_incorporated IS NULL")
    op.create_index(
        "ix_scoring_feedback_is_incorporated",
        "scoring_feedback",
        ["is_incorporated"],
    )
