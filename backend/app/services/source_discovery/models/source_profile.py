"""
Source Profile data model for source discovery.

Represents a profile of a potential source with extracted metadata.
"""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class SourceProfile:
    """
    Immutable profile of a discovered source.

    Contains metadata extracted from the source for validation
    and quality assessment purposes.

    Attributes:
        url: The main URL of the source
        feed_url: The RSS/Atom feed URL
        title: Title of the source
        description: Description of the source
        language: Content language code
        author: Content author or publisher
        categories: List of categories/tags
        update_frequency: Estimated update frequency
        last_updated: Last known update timestamp
        item_count: Number of items in feed
        image_url: URL of source image/logo
        generator: Feed generator/software
        subscriber_count: Estimated subscriber count
        authority_score: Computed authority score
        quality_score: Computed quality score
        metadata: Additional profile metadata
    """

    url: str
    feed_url: str | None = None
    title: str | None = None
    description: str | None = None
    language: str | None = None
    author: str | None = None
    categories: list[str] = field(default_factory=list)
    update_frequency: str | None = None
    last_updated: datetime | None = None
    item_count: int = 0
    image_url: str | None = None
    generator: str | None = None
    subscriber_count: int | None = None
    authority_score: float | None = None
    quality_score: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "url": self.url,
            "feed_url": self.feed_url,
            "title": self.title,
            "description": self.description,
            "language": self.language,
            "author": self.author,
            "categories": self.categories,
            "update_frequency": self.update_frequency,
            "last_updated": self.last_updated.isoformat() if self.last_updated else None,
            "item_count": self.item_count,
            "image_url": self.image_url,
            "generator": self.generator,
            "subscriber_count": self.subscriber_count,
            "authority_score": self.authority_score,
            "quality_score": self.quality_score,
            "metadata": self.metadata,
        }

    def to_discovery_result(
        self,
        discovery_method: str = "unknown",
        discovery_source: str | None = None,
    ) -> "DiscoveryResult":
        """
        Convert to DiscoveryResult.

        Args:
            discovery_method: Method of discovery
            discovery_source: Source of discovery

        Returns:
            DiscoveryResult instance
        """
        from .discovery_result import DiscoveryResult

        return DiscoveryResult(
            url=self.url,
            rss_url=self.feed_url or self.url,
            title=self.title,
            description=self.description,
            discovery_method=discovery_method,
            discovery_source=discovery_source,
            keywords={"categories": self.categories} if self.categories else None,
            language=self.language,
            quality_estimate=self.quality_score,
            authority_estimate=self.authority_score,
            metadata={
                "author": self.author,
                "generator": self.generator,
                "item_count": self.item_count,
                "subscriber_count": self.subscriber_count,
                **self.metadata,
            },
        )

    def is_complete(self) -> bool:
        """Check if profile has essential information."""
        return bool(
            self.url
            and (self.feed_url or self.title)
        )

    def is_active_source(self) -> bool:
        """Check if source appears to be actively updated."""
        if not self.last_updated:
            return False

        # Consider active if updated within last 30 days
        from datetime import timedelta

        threshold = datetime.utcnow() - timedelta(days=30)
        return self.last_updated > threshold

    def get_update_tier(self) -> str:
        """
        Get update frequency tier.

        Returns:
            Tier label: high, medium, low, unknown
        """
        if not self.update_frequency:
            return "unknown"

        freq_lower = self.update_frequency.lower()

        if any(x in freq_lower for x in ["hourly", "hour", "real-time"]):
            return "high"
        if any(x in freq_lower for x in ["daily", "day"]):
            return "medium"
        if any(x in freq_lower for x in ["weekly", "week", "monthly", "month"]):
            return "low"

        return "unknown"


__all__ = ["SourceProfile"]
