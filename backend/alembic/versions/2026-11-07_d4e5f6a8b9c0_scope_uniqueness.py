"""Scope content uniqueness to tenants/domains/sources

Revision ID: d4e5f6a8b9c0
Revises: c3d4e5f6a8b9
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d4e5f6a8b9c0"
down_revision: Union[str, None] = "c3d4e5f6a8b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("domains_name_key", "domains", type_="unique")
    op.create_unique_constraint("uq_domains_user_name", "domains", ["user_id", "name"])

    op.drop_constraint("articles_url_key", "articles", type_="unique")
    op.create_unique_constraint("uq_articles_source_url", "articles", ["source_id", "url"])

    op.drop_constraint("source_discoveries_url_key", "source_discoveries", type_="unique")
    op.create_unique_constraint(
        "uq_source_discoveries_domain_url", "source_discoveries", ["domain_id", "url"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_source_discoveries_domain_url", "source_discoveries", type_="unique")
    op.create_unique_constraint("source_discoveries_url_key", "source_discoveries", ["url"])
    op.drop_constraint("uq_articles_source_url", "articles", type_="unique")
    op.create_unique_constraint("articles_url_key", "articles", ["url"])
    op.drop_constraint("uq_domains_user_name", "domains", type_="unique")
    op.create_unique_constraint("domains_name_key", "domains", ["name"])
