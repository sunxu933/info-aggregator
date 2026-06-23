"""
Discovery Result data model for source discovery.

Represents a discovered source with all relevant metadata.
"""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class DiscoveryResult:
    """
    Immutable result from a source discovery operation.

    Attributes:
        url: The main URL of the discovered source
        title: Optional title or name of the source
        description: Optional description of the source
        rss_url: Optional RSS feed URL
        source_type: Type of source (rss, blog, news, social, academic)
        discovery_method: How the source was discovered
        discovery_source: Origin of the discovery (e.g., directory name)
        confidence: Confidence score that this is a valid source (0-1)
        quality_estimate: Estimated quality score (0-1)
        authority_estimate: Estimated authority/reliability score (0-100)
        keywords: Keywords or tags associated with the source
        language: Detected language code (ISO 639-1)
        metadata: Additional discovery metadata
    """

    url: str
    title: str | None = None
    description: str | None = None
    rss_url: str | None = None
    source_type: str = "rss"
    discovery_method: str = "unknown"
    discovery_source: str | None = None
    confidence: float = 0.5
    quality_estimate: float | None = None
    authority_estimate: float | None = None
    keywords: dict[str, Any] | None = None
    language: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "url": self.url,
            "title": self.title,
            "description": self.description,
            "rss_url": self.rss_url,
            "source_type": self.source_type,
            "discovery_method": self.discovery_method,
            "discovery_source": self.discovery_source,
            "confidence": self.confidence,
            "quality_estimate": self.quality_estimate,
            "authority_estimate": self.authority_estimate,
            "keywords": self.keywords,
            "language": self.language,
            "metadata": self.metadata,
        }

    def to_source_discovery_fields(self) -> dict[str, Any]:
        """Convert to SourceDiscovery ORM model fields."""
        return {
            "name": self.title or self.url,
            "url": self.url,
            "rss_url": self.rss_url,
            "source_type": self.source_type,
            "discovery_method": self.discovery_method,
            "discovery_source": self.discovery_source,
            "confidence": self.confidence,
            "quality_estimate": self.quality_estimate,
            "authority_estimate": self.authority_estimate,
            "keywords": self.keywords,
            "language": self.language,
            "discovery_metadata": self.metadata,
            "is_validated": bool(self.rss_url),
            "last_checked": datetime.utcnow(),
        }

    def is_ready_for_promotion(self, min_confidence: float = 0.6) -> bool:
        """
        Check if discovery is ready to be promoted to active source.

        Args:
            min_confidence: Minimum confidence threshold

        Returns:
            True if ready for promotion
        """
        return (
            self.confidence >= min_confidence
            and self.rss_url is not None
        )


__all__ = ["DiscoveryResult"]
