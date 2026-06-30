"""Add embedding column to articles table

Revision ID: a1b2c3d4e5f6
Revises: d145e03acd25
Create Date: 2026-06-25 18:55:00+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import pgvector

# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, None] = "d145e03acd25"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add embedding column to articles table (768 dimensions, matching Domain VectorMixin)
    op.add_column(
        "articles",
        sa.Column("embedding", pgvector.sqlalchemy.Vector(dim=768), nullable=True),
    )
    # Create IVFFlat index for fast cosine similarity search on articles
    op.execute(
        "CREATE INDEX ix_articles_embedding ON articles "
        "USING ivfflat (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    op.drop_index("ix_articles_embedding", table_name="articles")
    op.drop_column("articles", "embedding")
