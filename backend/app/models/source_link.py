"""
SourceLink model for tracking relationships between sources.

Represents links/references found between information sources.
"""
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, IntegerIDMixin, TimestampMixin


class SourceLink(Base, IntegerIDMixin, TimestampMixin):
    """
    SourceLink model for tracking source-to-source relationships.

    Tracks when sources reference or link to each other, useful for
    building authority graphs and analyzing influence networks.

    Attributes:
        id: Serial primary key
        source_id: Foreign key to the source that contains the link
        target_url: URL that the source links to
        target_source_id: Foreign key to sources table if URL matches known source
        link_type: Type of link (sidebar, footer, content, citation)
        link_text: Text/anchor of the link
        context: Context around the link
        position: Position information (header, content, footer)
        is_internal: Whether this is an internal link within same domain
        confidence: Confidence that this is a meaningful source reference (0-1)
        metadata: Additional metadata as JSON

        created_at: Timestamp when link was discovered
        updated_at: Timestamp when link was last updated
    """

    __tablename__ = "source_links"

    # Foreign keys
    source_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("sources.id", ondelete="CASCADE"),
        nullable=False,
    )
    target_source_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("sources.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Link information
    target_url: Mapped[str] = mapped_column(
        String(1000),
        nullable=False,
    )
    link_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="content",
    )
    link_text: Mapped[str | None] = mapped_column(String(500), nullable=True)
    context: Mapped[str | None] = mapped_column(String(500), nullable=True)
    position: Mapped[str | None] = mapped_column(String(50), nullable=True)

    # Classification
    is_internal: Mapped[bool] = mapped_column(Boolean, default=False)
    confidence: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.5,
    )

    # Metadata (attribute renamed from `metadata` to avoid SQLAlchemy reserved name)
    extra_metadata: Mapped[dict[str, Any] | None] = mapped_column(
        "metadata",
        JSON,
        nullable=True,
    )

    # Relationships
    source = relationship(
        "Source",
        foreign_keys=[source_id],
        back_populates="links",
        lazy="selectin",
    )
    target_source = relationship(
        "Source",
        foreign_keys=[target_source_id],
        lazy="selectin",
    )

    # Indexes
    __table_args__ = (
        Index("ix_source_links_source_target", "source_id", "target_source_id"),
        Index("ix_source_links_link_type", "link_type"),
        Index("ix_source_links_confidence", "confidence"),
    )

    def __repr__(self) -> str:
        return f"<SourceLink(id={self.id}, source_id={self.source_id}, target_url='{self.target_url[:50]}...', type='{self.link_type}')>"

    def is_external_source_reference(self) -> bool:
        """Check if this is a reference to an external source."""
        return (
            not self.is_internal
            and self.target_source_id is not None
            and self.source_id != self.target_source_id
        )

    def is_self_reference(self) -> bool:
        """Check if this is a self-reference."""
        return self.source_id == self.target_source_id

    def is_high_confidence(self, threshold: float = 0.7) -> bool:
        """
        Check if link has high confidence score.

        Args:
            threshold: Confidence threshold

        Returns:
            True if confidence exceeds threshold
        """
        return self.confidence >= threshold
