"""Add unique constraint on scoring_feedback (article_id, user_id)

Revision ID: a7b8c9d0e1f2
Revises: b1c2d3e4f5a6
Create Date: 2026-08-05
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a7b8c9d0e1f2"
down_revision = "b1c2d3e4f5a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Defensive dedupe: legacy rows were created without user_id, but if any
    # non-null duplicates slipped in, keep only the newest row per pair.
    op.execute(
        """
        DELETE FROM scoring_feedback a USING scoring_feedback b
        WHERE a.id < b.id
          AND a.article_id = b.article_id
          AND a.user_id IS NOT NULL
          AND a.user_id = b.user_id
        """
    )
    # Postgres treats NULLs as distinct, so legacy anonymous feedback rows
    # do not conflict with the new constraint.
    op.create_unique_constraint(
        "uq_scoring_feedback_article_user",
        "scoring_feedback",
        ["article_id", "user_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_scoring_feedback_article_user",
        "scoring_feedback",
        type_="unique",
    )
