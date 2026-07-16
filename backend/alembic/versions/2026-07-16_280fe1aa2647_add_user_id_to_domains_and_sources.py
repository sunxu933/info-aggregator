"""add user_id to domains and sources

Revision ID: 280fe1aa2647
Revises: a3b4c5d6e7f8
Create Date: 2026-07-16 05:31:24.397324+00:00

Adds a nullable ``user_id`` FK to ``domains`` and ``sources`` for per-user
data isolation. Existing rows are back-filled to the ``sunxu933`` user (the
first registered admin). New rows created via the API always carry the
authenticated user's id.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "280fe1aa2647"
down_revision: Union[str, None] = "a3b4c5d6e7f8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. add nullable user_id columns + indexes + FKs
    op.add_column(
        "domains",
        sa.Column(
            "user_id",
            sa.UUID(),
            nullable=True,
            comment="Owner user ID; null for legacy/shared rows",
        ),
    )
    op.create_index(op.f("ix_domains_user_id"), "domains", ["user_id"], unique=False)
    op.create_foreign_key(
        "fk_domains_user_id_users",
        "domains",
        "users",
        ["user_id"],
        ["id"],
        ondelete="CASCADE",
    )

    op.add_column(
        "sources",
        sa.Column(
            "user_id",
            sa.UUID(),
            nullable=True,
            comment="Owner user ID; null for legacy/shared rows",
        ),
    )
    op.create_index(op.f("ix_sources_user_id"), "sources", ["user_id"], unique=False)
    op.create_foreign_key(
        "fk_sources_user_id_users",
        "sources",
        "users",
        ["user_id"],
        ["id"],
        ondelete="CASCADE",
    )

    # 2. back-fill existing rows to the sunxu933 admin user
    op.execute(
        """
        UPDATE domains d
           SET user_id = (SELECT id FROM users WHERE username = 'sunxu933' LIMIT 1)
         WHERE d.user_id IS NULL;
        """
    )
    op.execute(
        """
        UPDATE sources s
           SET user_id = (SELECT id FROM users WHERE username = 'sunxu933' LIMIT 1)
         WHERE s.user_id IS NULL;
        """
    )


def downgrade() -> None:
    op.drop_constraint("fk_sources_user_id_users", "sources", type_="foreignkey")
    op.drop_index(op.f("ix_sources_user_id"), table_name="sources")
    op.drop_column("sources", "user_id")

    op.drop_constraint("fk_domains_user_id_users", "domains", type_="foreignkey")
    op.drop_index(op.f("ix_domains_user_id"), table_name="domains")
    op.drop_column("domains", "user_id")