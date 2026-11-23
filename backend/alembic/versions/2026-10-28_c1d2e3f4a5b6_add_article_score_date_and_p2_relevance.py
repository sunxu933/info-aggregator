"""Add score_date + p2_relevance_score to articles (S8 + S7)

Revision ID: c1d2e3f4a5b6
Revises: a6b7c8d9e0f1
Create Date: 2026-10-28

Why
---
S8: "daily Top20" had no date dimension. The only date on an article was
``fetched_at``, and the Top20 task cleared/re-queried by a ``fetched_at``
window, so every day added another 20 flagged articles without removing the
older ones (one domain reached 84 flagged articles whose ``daily_rank``
repeated 4-5 times over 7 different days).

S7: ``relevance_score`` from the LLM carries 25% of the stage-2 aggregate
but was never persisted, so a quarter of the stage-2 signal could not be
audited after the fact.

Data repair
-----------
1. ``score_date`` is backfilled from ``fetched_at::date`` (the only date the
   historical rows have).
2. Historical Top20 flags are cleaned up: within each (domain_id,
   score_date) only the newest row per ``daily_rank`` keeps the flag, and
   flags on days older than the domain's newest flagged day are dropped.
   What survives is a single, consistent Top20 set per domain.
"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "c1d2e3f4a5b6"
down_revision = "a6b7c8d9e0f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "articles",
        sa.Column("score_date", sa.Date(), nullable=True),
    )
    op.add_column(
        "articles",
        sa.Column("p2_relevance_score", sa.Float(), nullable=True),
    )

    # Backfill: the scoring day of an article is (for historical rows) the
    # day it was fetched. Rows without fetched_at stay NULL on purpose --
    # a wrong date is worse than no date.
    op.execute(
        """
        UPDATE articles
           SET score_date = fetched_at::date
         WHERE fetched_at IS NOT NULL
           AND score_date IS NULL
        """
    )

    # Historical Top20 cleanup, part 1: for each (domain, score_date,
    # daily_rank) keep only the newest row (highest id = latest insert).
    op.execute(
        """
        UPDATE articles a
           SET is_top20 = FALSE,
               daily_rank = NULL
         WHERE a.is_top20 IS TRUE
           AND a.daily_rank IS NOT NULL
           AND a.score_date IS NOT NULL
           AND a.id < (
                SELECT max(b.id)
                  FROM articles b
                 WHERE b.domain_id = a.domain_id
                   AND b.score_date = a.score_date
                   AND b.daily_rank = a.daily_rank
                   AND b.is_top20 IS TRUE
           )
        """
    )

    # Historical Top20 cleanup, part 2: drop flags that belong to an older
    # day than the domain's newest flagged day. Those are leftovers of the
    # cross-day accumulation bug, not a real "current Top20".
    op.execute(
        """
        UPDATE articles a
           SET is_top20 = FALSE,
               daily_rank = NULL
         WHERE a.is_top20 IS TRUE
           AND a.score_date IS NOT NULL
           AND a.score_date < (
                SELECT max(b.score_date)
                  FROM articles b
                 WHERE b.domain_id = a.domain_id
                   AND b.is_top20 IS TRUE
                   AND b.score_date IS NOT NULL
           )
        """
    )

    op.create_index("ix_articles_score_date", "articles", ["score_date"])
    op.create_index(
        "ix_articles_domain_score_date", "articles", ["domain_id", "score_date"]
    )


def downgrade() -> None:
    op.drop_index("ix_articles_domain_score_date", table_name="articles")
    op.drop_index("ix_articles_score_date", table_name="articles")
    op.drop_column("articles", "p2_relevance_score")
    op.drop_column("articles", "score_date")
