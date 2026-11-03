"""Add policy document fields to articles

Revision ID: f1a2b3c4d5e6
Revises: e0f1a2b3c4d5
Create Date: 2026-11-03 23:55:00+08:00

Why these columns exist
-----------------------
The policy domain answers "what are the new local property rules right now".
Its article titles are long and inconsistent ("建督撤字〔2026〕279号",
"市住房城乡建设委关于印发《天津市新建商品房预售资金监管办法》的通知"), but
what a reader actually needs is four structured facts:

- **issuing_authority** — who issued it
- **region** — where it applies
- **doc_number** — which document (e.g. 建督撤字〔2026〕279号)
- **doc_type** — what kind of document (通知 / 办法 / 意见 / 条例 …)
- **effective_date** — when it takes effect

Extraction is rule-based (``app/services/policy/fields.py``): official
documents have stable external forms, so this is free, instant and
reproducible, and it does not compete with scoring for the LLM daily quota.

``doc_fields_extracted_at`` marks that extraction has already run for an
article, so the task can skip it instead of re-scanning the same rows
forever — the same "already processed" marker pattern used by
``translation_checked``.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f1a2b3c4d5e6"
down_revision: Union[str, None] = "e0f1a2b3c4d5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "articles",
        sa.Column(
            "doc_issuing_authority",
            sa.String(length=200),
            nullable=True,
            comment="Issuing authority of the policy document",
        ),
    )
    op.add_column(
        "articles",
        sa.Column(
            "doc_region",
            sa.String(length=50),
            nullable=True,
            comment="Region/city the policy applies to",
        ),
    )
    op.add_column(
        "articles",
        sa.Column(
            "doc_number",
            sa.String(length=100),
            nullable=True,
            comment="Official document number, e.g. 建督撤字〔2026〕279号",
        ),
    )
    op.add_column(
        "articles",
        sa.Column(
            "doc_type",
            sa.String(length=50),
            nullable=True,
            comment="Document type by 文种: 通知/办法/意见/条例/公告…",
        ),
    )
    op.add_column(
        "articles",
        sa.Column(
            "doc_effective_date",
            sa.Date(),
            nullable=True,
            comment="Date the document takes effect",
        ),
    )
    op.add_column(
        "articles",
        sa.Column(
            "doc_fields_extracted_at",
            sa.DateTime(),
            nullable=True,
            comment="When the policy fields were extracted (null = not yet)",
        ),
    )
    op.create_index(
        "ix_articles_doc_fields_extracted_at",
        "articles",
        ["doc_fields_extracted_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_articles_doc_fields_extracted_at", table_name="articles")
    op.drop_column("articles", "doc_fields_extracted_at")
    op.drop_column("articles", "doc_effective_date")
    op.drop_column("articles", "doc_type")
    op.drop_column("articles", "doc_number")
    op.drop_column("articles", "doc_region")
    op.drop_column("articles", "doc_issuing_authority")
