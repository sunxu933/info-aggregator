"""
SourceDiscovery model for tracking discovered sources.

Records information about sources found through various discovery methods
before they are added as active sources.
"""
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, IntegerIDMixin, TimestampMixin

# Discovery status constants
DISCOVERY_STATUS = ("pending", "validated", "promoted", "rejected")

# Discovery method constants
DISCOVERY_METHODS = (
    "seed", "link_diffusion", "web_crawl", "rss_directory",
    "search_supplement", "manual",
)

# ---------------------------------------------------------------------------
# Promotion thresholds
#
# These live in the models layer on purpose: ``SourceDiscovery`` is the
# lowest layer (it imports nothing from ``app.services``), so the promotion
# gate can be expressed in one place and consumed by both the model helper
# ``is_ready_for_promotion()`` and the service that actually promotes
# (``SourceDiscoverer.batch_promote``). Putting them in the service layer
# would make the model depend on the service package, which imports the
# model -- a circular import.
#
# Three independent gates:
#   1. confidence    -- the assessment itself is trustworthy
#   2. quality       -- the site is actually good (authority/originality/impact)
#   3. relevance     -- the site is about the domain it was found for
# ---------------------------------------------------------------------------
PROMOTE_MIN_CONFIDENCE = 0.6
PROMOTE_MIN_QUALITY = 0.55
PROMOTE_MIN_RELEVANCE = 0.3


class SourceDiscovery(Base, IntegerIDMixin, TimestampMixin):
    """
    SourceDiscovery model for tracking discovered sources.

    Records candidate sources found through discovery strategies before
    they are promoted to active sources. Allows for review and validation.

    Attributes:
        id: Serial primary key
        domain_id: Foreign key to domains table
        name: Discovered source name
        url: Main URL of the discovered source
        rss_url: RSS feed URL if discovered
        source_type: Type of source discovered
        discovery_method: How the source was discovered
        discovery_source: Where the discovery originated (e.g., specific RSS directory)
        discovery_metadata: Additional discovery information as JSON
        confidence: Confidence score that this is a valid source (0-1)
        quality_estimate: Estimated quality score (0-1)
        authority_estimate: Estimated authority score (0-100)
        description: Source description if available
        keywords: Keywords/tags associated with source
        language: Detected language of content
        last_checked: When this source was last checked/validated
        is_validated: Whether source has been validated
        is_promoted: Whether source has been promoted to active source
        promoted_source_id: Foreign key to sources table if promoted
        rejection_reason: Reason for rejection if not promoted
        notes: Additional notes about the source

        created_at: Timestamp when discovery was recorded
        updated_at: Timestamp when discovery was last updated
    """

    __tablename__ = "source_discoveries"

    # Foreign keys
    domain_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("domains.id", ondelete="SET NULL"),
        nullable=True,
    )
    promoted_source_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("sources.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Discovered source information
    name: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
    )
    url: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
    )
    rss_url: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )
    fetch_strategy: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="rss",
    )
    source_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="rss",
    )

    # Discovery information
    discovery_method: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )
    discovery_source: Mapped[str | None] = mapped_column(
        String(200),
        nullable=True,
    )
    discovery_metadata: Mapped[dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True,
    )

    # Quality estimates
    confidence: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.5,
    )
    quality_estimate: Mapped[float | None] = mapped_column(Float, nullable=True)
    authority_estimate: Mapped[float | None] = mapped_column(Float, nullable=True)
    # How well the candidate matches the domain's keyword vocabulary (0-1).
    # NULL means "not assessed yet" -- which is why the promotion gate can
    # require a topical match instead of promoting every reachable URL.
    domain_relevance: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Additional information
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    keywords: Mapped[dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True,
    )
    language: Mapped[str | None] = mapped_column(String(10), nullable=True)

    # Validation status
    last_checked: Mapped[datetime | None] = mapped_column(nullable=True)
    is_validated: Mapped[bool] = mapped_column(Boolean, default=False)
    is_promoted: Mapped[bool] = mapped_column(Boolean, default=False)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Relationships
    domain = relationship(
        "Domain",
        lazy="selectin",
    )
    promoted_source = relationship(
        "Source",
        lazy="selectin",
    )

    # Indexes
    __table_args__ = (
        UniqueConstraint(
            "domain_id", "url", name="uq_source_discoveries_domain_url"
        ),
        Index("ix_source_discoveries_discovery_method", "discovery_method"),
        Index("ix_source_discoveries_is_promoted_confidence", "is_promoted", "confidence"),
        Index("ix_source_discoveries_url", "url"),
    )

    def __repr__(self) -> str:
        return f"<SourceDiscovery(id={self.id}, name='{self.name}', url='{self.url[:50]}...', method='{self.discovery_method}', promoted={self.is_promoted})>"

    def is_ready_for_promotion(self) -> bool:
        """Check if discovery is ready to be promoted to active source.

        Mirrors the gate in ``SourceDiscoverer.batch_promote``: confidence,
        quality estimate and topical relevance must all pass, and the
        candidate must actually have been quality-assessed (a NULL score
        means "unknown", which is never good enough).
        """
        return (
            not self.is_promoted
            and self.is_validated
            and (self.confidence or 0) >= PROMOTE_MIN_CONFIDENCE
            and self.quality_estimate is not None
            and self.quality_estimate >= PROMOTE_MIN_QUALITY
            and self.domain_relevance is not None
            and self.domain_relevance >= PROMOTE_MIN_RELEVANCE
        )

    def can_promote(self) -> bool:
        """Check if discovery can be promoted (has RSS URL or other fetch strategy)."""
        return (
            self.rss_url is not None and len(self.rss_url) > 0
        ) or (
            self.fetch_strategy in ("web_scrape", "search", "api")
        )

    def mark_promoted(self, source_id: int) -> None:
        """
        Mark discovery as promoted to active source.

        Args:
            source_id: ID of the created active source
        """
        self.is_promoted = True
        self.promoted_source_id = source_id

    def mark_rejected(self, reason: str) -> None:
        """
        Mark discovery as rejected.

        Args:
            reason: Reason for rejection
        """
        self.is_validated = True
        self.rejection_reason = reason

    def update_confidence(self, new_confidence: float) -> None:
        """
        Update confidence score.

        Args:
            new_confidence: New confidence value (0-1)
        """
        self.confidence = max(0.0, min(1.0, new_confidence))
