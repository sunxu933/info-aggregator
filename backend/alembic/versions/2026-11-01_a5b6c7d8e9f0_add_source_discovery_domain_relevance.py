"""Add source_discoveries.domain_relevance

Revision ID: a5b6c7d8e9f0
Revises: f4a5b6c7d8e9
Create Date: 2026-11-01 17:10:00+00:00

Why this column exists
----------------------
Discovery candidates were gated for promotion on ``confidence`` alone.
Confidence answers "how sure are we that this page is a usable source",
but it says nothing about whether the source is *about the domain it was
discovered for*. The PropTech pool is the proof: generic news sites were
reachable, scored, and promoted, then produced zero on-topic articles.

``domain_relevance`` stores the weighted coverage of the domain's keyword
vocabulary in the candidate's text (see
``app/services/source_discovery/domain_relevance.py``):

    relevance = sum(weight of matched keywords) / sum(weight of all keywords)

It is nullable on purpose:

- NULL  -> "not assessed yet" (never validated, or validated before this
           column existed)
- 0.0  -> assessed, and the candidate is entirely off-topic
- >0   -> assessed, partial or full keyword coverage

The promotion gate requires a non-NULL value above the threshold, so rows
that were never quality-assessed cannot slip through.

The column is added without a backfill on purpose: the 6,832 legacy
candidates that were marked ``is_validated = True`` at creation time
without ever being quality-assessed are re-checked by
``validate_sources_task``, which fills the column in.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a5b6c7d8e9f0"
down_revision: Union[str, None] = "f4a5b6c7d8e9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "source_discoveries",
        sa.Column("domain_relevance", sa.Float(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("source_discoveries", "domain_relevance")
