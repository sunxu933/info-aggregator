"""Drop the unused IVFFlat vector index on articles.embedding

Revision ID: f4a5b6c7d8e9
Revises: e3f4a5b6c7d8
Create Date: 2026-10-31 18:30:00+00:00

Why this is safe (no capability loss):

- The index was never in the ORM model -- it only ever existed as raw SQL in
  migration a1b2c3d4e5f6. Nothing in ``app/`` depends on it.
- ``pg_stat_user_indexes.idx_scan`` for ``ix_articles_embedding`` is 0:
  no query has ever used it.
- There is no SQL vector operator anywhere in ``app/``: a ripgrep for
  ``cosine_distance`` / ``<=>`` / ``ivfflat`` / ``hnsw`` / ``vector_cosine_ops``
  matches only the ``Vector(...)`` column *type* declarations in ``models/``.
  All similarity computation happens in Python (see
  ``app/tasks/scoring_tasks.py`` -- ``_calculate_relevance`` receives the
  article/domain vectors as Python lists).
- The ``articles.embedding`` COLUMN itself is untouched: stage-1 relevance
  scoring reads it directly (``scoring_tasks.py``) and keeps working.

Size reclaimed: ~70 MB of a 195 MB database (36% of the whole database),
plus the write amplification of maintaining a vector index on every
embedding update (8,083 rows currently indexed).

If SQL-side vector search is ever wanted, the right move is an HNSW index
(``USING hnsw (embedding vector_cosine_ops)``), not IVFFlat -- IVFFlat's
recall is poor at this table size and requires ANALYZE after bulk loads.
"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f4a5b6c7d8e9"
down_revision: Union[str, None] = "e3f4a5b6c7d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index("ix_articles_embedding", table_name="articles")


def downgrade() -> None:
    # Recreate exactly what a1b2c3d4e5f6 built, so downgrade restores the
    # pre-upgrade state faithfully. PG 12+ allows an IVFFlat index on an
    # empty table; on a populated table it needs an ANALYZE afterwards to
    # pick sensible centroids.
    op.execute(
        "CREATE INDEX ix_articles_embedding ON articles "
        "USING ivfflat (embedding vector_cosine_ops)"
    )
