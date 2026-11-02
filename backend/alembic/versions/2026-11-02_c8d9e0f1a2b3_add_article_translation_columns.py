"""Add Chinese translation columns to articles

Revision ID: c8d9e0f1a2b3
Revises: b7c8d9e0f1a2
Create Date: 2026-11-02 17:30:00+08:00

Why this migration exists
------------------------
The platform carries a large amount of English-source content: 1514 articles
with ``language='en'`` and 1574 whose title contains no Chinese character --
18.7% of all articles. Chinese readers see English titles and summaries.

``articles.title_zh`` / ``articles.excerpt_zh`` store the Chinese rendering
alongside the original. The original columns are **not** overwritten: the
source text stays available for auditing and for re-translating with a
better model later.

``translated_at`` records when the translation was produced, and
``translation_source_lang`` which language it was translated from (so a
future re-translation can tell "already Chinese" from "translated from
English").
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c8d9e0f1a2b3"
down_revision: Union[str, None] = "b7c8d9e0f1a2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "articles",
        sa.Column("title_zh", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "articles",
        sa.Column("excerpt_zh", sa.Text(), nullable=True),
    )
    op.add_column(
        "articles",
        sa.Column("translated_at", sa.DateTime(), nullable=True),
    )
    op.add_column(
        "articles",
        sa.Column("translation_source_lang", sa.String(length=10), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("articles", "translation_source_lang")
    op.drop_column("articles", "translated_at")
    op.drop_column("articles", "excerpt_zh")
    op.drop_column("articles", "title_zh")
