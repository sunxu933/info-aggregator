"""Add unique constraint on scoring_feedback (article_id, user_id)

Revision ID: a6b7c8d9e0f1
Revises: b1c2d3e4f5a6
Create Date: 2026-08-05

2026-11-23 revision id 重命名: 原来这里用的是 `a7b8c9d0e1f2`, 与 2026-11-17 的
`add_articles_content_zh` 撞号。同一 revision id 出现两次会让 alembic 的
版本图成环, `alembic upgrade head` 直接报 CycleDetected —— 自 11-17 起
所有环境都迁移不了。

改名时特意保留 11-17 那份的 id `a7b8c9d0e1f2`: 生产库(CVM)与本机库的
alembic_version 里记的就是这个值, 而两者的 schema 都已经到了 11-17。
所以让"库里的当前版本号"继续指向 11-17(链尾), 不需要动任何数据库。
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a6b7c8d9e0f1"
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
