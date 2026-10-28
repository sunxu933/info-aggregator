"""
Domain model for information categorization.

Represents knowledge domains or topics for organizing information sources.
"""
from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, IntegerIDMixin, TimestampMixin, VectorMixin


class Domain(Base, IntegerIDMixin, TimestampMixin, VectorMixin):
    """
    Domain model for categorizing information sources and articles.

    Attributes:
        id: Serial primary key
        name: Unique domain name
        description: Detailed description of the domain
        keywords: JSONB field for domain keywords/tags
        embedding: Vector embedding for semantic search (768 dimensions)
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
        unique=True,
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
    sources = relationship(
        "Source",
        back_populates="domain",
        lazy="selectin",
    )
    articles = relationship(
        "Article",
        back_populates="domain",
        lazy="selectin",
    )

    # Indexes
    __table_args__ = (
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
