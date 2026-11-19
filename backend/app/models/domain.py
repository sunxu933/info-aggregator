"""
Domain model for information categorization.

Represents knowledge domains or topics for organizing information sources.
"""
from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, IntegerIDMixin, TimestampMixin, VectorMixin


class Domain(Base, IntegerIDMixin, TimestampMixin, VectorMixin):
    """
    Domain model for categorizing information sources and articles.

    Attributes:
        id: Serial primary key
        name: Domain name, unique within its owner
        description: Detailed description of the domain
        keywords: JSONB field for domain keywords/tags
        embedding: Vector embedding used for relevance scoring (768 dimensions)
        status: Domain status (active, inactive, archived)
        created_at: Timestamp when domain was created
        updated_at: Timestamp when domain was last updated
    """

    __tablename__ = "domains"

    user_id: Mapped[str | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
        comment="Owner user ID; null for legacy/shared rows",
    )

    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    keywords: Mapped[dict | None] = mapped_column(
        JSONB,
        nullable=True,
        default=lambda: {},
    )
    # Per-domain semantic groups used by the stage-1 relevance scorer.
    #
    # Before this column existed the scorer carried the PropTech vocabulary
    # in code and applied it to EVERY domain, so an AI-news article was
    # scored against "smart building" / "IoT" groups it has nothing to do
    # with. The configuration shape is:
    #
    #   {
    #     "tech_groups":      {"group name": ["keyword", ...]},   # positive
    #     "news_groups":      {"group name": ["keyword", ...]},   # pure-news
    #     "off_topic_groups": {"category":   ["keyword", ...]}    # penalties
    #   }
    #
    # A domain without a configuration simply has no semantic groups: its
    # relevance score is then based on keywords and embeddings only.
    semantic_config: Mapped[dict | None] = mapped_column(
        JSONB,
        nullable=True,
        default=lambda: {},
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="active",
    )

    # Relationships (reverse side of Source.domain / Article.domain)
    #
    # 这两个反向集合必须是 dynamic（按需查询），**不能是 selectin**。
    #
    # 为什么: selectin 会在**每次** select(Domain) 时自动把整个域的数据拉进
    # 内存。articles 尤其致命 —— 每篇文章带着全文 content 和 768 维
    # embedding 向量。实测一次 `select(Domain).where(id=23)` 会触发一条
    # 宽度 200+ 列的 SELECT articles.*，跑 4 分半钟，并且在整段时间里
    # 持有 articles 的 ACCESS SHARE 锁 —— ALTER TABLE 要 ACCESS EXCLUSIVE,
    # 于是 alembic upgrade 被整整堵了 16 分钟（"DDL 被 idle-in-transaction
    # 饿死"这个老毛病的真正成因）。
    #
    # 连锁反应更糟: select(Article) → selectin 加载 Article.domain →
    # 再 selectin 加载 Domain.articles → 把整个语料库拉回来。
    #
    # 业务代码没有任何一处访问 domain.articles / domain.sources（文章和
    # 信源数量都用 count/聚合查），所以改成 dynamic 零行为变化。
    sources = relationship(
        "Source",
        back_populates="domain",
        lazy="dynamic",
    )
    articles = relationship(
        "Article",
        back_populates="domain",
        lazy="dynamic",
    )

    # Indexes
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_domains_user_name"),
        Index("ix_domains_status", "status"),
        Index("ix_domains_keywords", "keywords", postgresql_using="gin"),
    )

    def __repr__(self) -> str:
        return f"<Domain(id={self.id}, name='{self.name}', status='{self.status}')>"

    def is_active(self) -> bool:
        """Check if domain is active."""
        return self.status == "active"

    def add_keyword(self, keyword: str, weight: float = 1.0) -> None:
        """
        Add a keyword to the domain.

        Args:
            keyword: The keyword to add
            weight: Optional weight for the keyword
        """
        if self.keywords is None:
            self.keywords = {}
        self.keywords[keyword] = weight
